"""
Phase 1 - data audit.

Produces the data-quality report: dimensions, data dictionary, descriptive
statistics, distributions, forecast accuracy, peak/off-peak characteristics,
missing-data treatment and the inconsistencies between the brief and the data
pack that had to be resolved by an assumption.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import config
from src.forecasting import RtmPriceForecaster, forecast_accuracy

DATA_DICTIONARY = [
    ("g", "index", "global 0-based block index, 0 .. N-1", "derived"),
    ("ts", "timestamp", "block start, IST (+05:30)", "fdre_live / fdre_forecast"),
    ("date", "date", "calendar day", "derived"),
    ("block", "1..96", "block of day, 1-indexed as required by the outputs", "derived"),
    ("peak_flag", "0/1", "block inside 05:00-07:00 or 21:00-23:00", "derived from PEAK_HOURS"),
    ("gen_fc", "MW", "day-ahead generation forecast", "fdre_forecast.forecast_power"),
    ("gen_act", "MW", "actual generation, revealed block by block", "fdre_live.ttl_power"),
    ("dam_fc", "Rs/MWh", "day-ahead DAM price forecast", "price_forecast.dam_forecast"),
    ("rtm_fc", "Rs/MWh", "day-ahead RTM price forecast", "price_forecast.rtm_forecast"),
    ("dam_act", "Rs/MWh", "DAM actual price, known before the DAM lock", "price_forecast.dam_actual"),
    ("rtm_act", "Rs/MWh", "RTM actual price, revealed when the block runs", "price_forecast.rtm_actual"),
]


def data_dictionary() -> pd.DataFrame:
    return pd.DataFrame(DATA_DICTIONARY,
                        columns=["column", "unit", "meaning", "source"])


def quality_checks(df: pd.DataFrame) -> pd.DataFrame:
    n = len(df)
    dt = config.DT_HOURS
    C = config.FDRE_CONTRACT_MW
    peak = df["peak_flag"].to_numpy().astype(bool)
    gen = df["gen_act"].to_numpy()
    rows = [
        ("rows", n, f"{n // config.BLOCKS_PER_DAY} days x {config.BLOCKS_PER_DAY} blocks"),
        ("date range", f"{df['ts'].min()} .. {df['ts'].max()}", ""),
        ("timestamp grid uniform", bool((df["ts"].diff().dropna()
                                         == pd.Timedelta(minutes=config.TIME_BLOCK_MIN)).all()),
         f"{config.TIME_BLOCK_MIN}-minute blocks"),
        ("duplicate timestamps", int(df["ts"].duplicated().sum()), ""),
        ("missing gen_fc", int(df["gen_fc"].isna().sum()), ""),
        ("missing gen_act", int(df["gen_act"].isna().sum()), ""),
        ("missing dam_fc / dam_act", f"{int(df['dam_fc'].isna().sum())} / {int(df['dam_act'].isna().sum())}", ""),
        ("missing rtm_fc", int(df["rtm_fc"].isna().sum()),
         "2026-11-22 and 2026-11-23, all 96 blocks - filled causally, see ASSUMPTIONS"),
        ("missing rtm_act", int(df["rtm_act"].isna().sum()), ""),
        ("negative prices", int(((df[["dam_fc", "rtm_fc", "dam_act", "rtm_act"]] < 0).sum()).sum()),
         "none; IEX floor is 0"),
        ("zero RTM actual prices", int((df["rtm_act"] == 0).sum()), "treated as valid market outcomes"),
        ("prices at the 10000 Rs/MWh cap",
         int(((df[["dam_act", "rtm_act"]] >= 9999.0).sum()).sum()), "IEX price ceiling"),
        ("negative generation", int((gen < 0).sum()), ""),
        ("blocks with generation above the contract", int((gen > C).sum()),
         f"{100 * (gen > C).mean():.2f}% of blocks - surplus is rare"),
        ("total generation (MWh)", round(float(gen.sum() * dt), 1), ""),
        ("total contracted energy (MWh)", round(float(C * dt * n), 1), ""),
        ("generation as a share of contract", f"{100 * gen.sum() / (C * n):.2f}%",
         "the plant is structurally short of its own contract"),
        ("total surplus energy (MWh)", round(float(np.maximum(0, gen - C).sum() * dt), 1),
         "the only energy that may be sold"),
        ("peak generation as a share of peak contract",
         f"{100 * gen[peak].sum() / (C * peak.sum()):.2f}%",
         "the monthly peak obligation cannot be met from generation alone"),
        ("peak energy required at 90% (MWh)",
         round(float(config.PEAK_SUPPLY_MIN_RATIO * C * dt * peak.sum()), 1), ""),
        ("peak energy available from generation (MWh)",
         round(float(np.minimum(gen[peak], C).sum() * dt), 1), ""),
    ]
    return pd.DataFrame(rows, columns=["check", "value", "note"])


def descriptive_stats(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["gen_fc", "gen_act", "dam_fc", "dam_act", "rtm_fc", "rtm_act"]
    out = df[cols].describe(percentiles=[0.05, 0.25, 0.5, 0.75, 0.95]).T
    out.insert(0, "series", out.index)
    return out.reset_index(drop=True).round(3)


def pattern_tables(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    d = df.copy()
    d["hour"] = d["ts"].dt.hour
    hourly = d.groupby("hour").agg(
        gen_actual_mw=("gen_act", "mean"), gen_forecast_mw=("gen_fc", "mean"),
        forecast_bias_mw=("gen_act", "mean"),
        dam_actual_rs=("dam_act", "mean"), rtm_actual_rs=("rtm_act", "mean"),
    ).reset_index()
    hourly["forecast_bias_mw"] = (d.groupby("hour")["gen_act"].mean()
                                  - d.groupby("hour")["gen_fc"].mean()).to_numpy()
    hourly["gen_std_mw"] = d.groupby("hour")["gen_act"].std().to_numpy()
    daily = d.groupby("date").agg(
        gen_mwh=("gen_act", lambda s: s.sum() * config.DT_HOURS),
        gen_fc_mwh=("gen_fc", lambda s: s.sum() * config.DT_HOURS),
        dam_mean_rs=("dam_act", "mean"), rtm_mean_rs=("rtm_act", "mean"),
    ).reset_index()
    pk = d[d["peak_flag"] == 1]
    daily["peak_gen_mwh"] = (pk.groupby("date")["gen_act"].sum() * config.DT_HOURS).to_numpy()
    daily["peak_ratio_from_generation"] = daily["peak_gen_mwh"] / (
        config.FDRE_CONTRACT_MW * config.DT_HOURS * config.PEAK_BLOCKS_PER_DAY)
    peakoff = pd.DataFrame([
        {"segment": "peak", "blocks": int((d.peak_flag == 1).sum()),
         "gen_mean_mw": d.loc[d.peak_flag == 1, "gen_act"].mean(),
         "dam_mean_rs": d.loc[d.peak_flag == 1, "dam_act"].mean(),
         "rtm_mean_rs": d.loc[d.peak_flag == 1, "rtm_act"].mean(),
         "share_dam_below_tariff": float((d.loc[d.peak_flag == 1, "dam_act"]
                                          < config.FDRE_TARIFF_RS_MWH).mean()),
         "share_rtm_below_tariff": float((d.loc[d.peak_flag == 1, "rtm_act"]
                                          < config.FDRE_TARIFF_RS_MWH).mean())},
        {"segment": "off-peak", "blocks": int((d.peak_flag == 0).sum()),
         "gen_mean_mw": d.loc[d.peak_flag == 0, "gen_act"].mean(),
         "dam_mean_rs": d.loc[d.peak_flag == 0, "dam_act"].mean(),
         "rtm_mean_rs": d.loc[d.peak_flag == 0, "rtm_act"].mean(),
         "share_dam_below_tariff": float((d.loc[d.peak_flag == 0, "dam_act"]
                                          < config.FDRE_TARIFF_RS_MWH).mean()),
         "share_rtm_below_tariff": float((d.loc[d.peak_flag == 0, "rtm_act"]
                                          < config.FDRE_TARIFF_RS_MWH).mean())},
    ])
    return {"hourly_profile": hourly.round(3), "daily_profile": daily.round(3),
            "peak_vs_offpeak": peakoff.round(4)}


def residual_autocorrelation(df: pd.DataFrame, max_lag: int = 24) -> pd.DataFrame:
    r = (df["gen_act"] - df["gen_fc"]).to_numpy()
    r = r - r.mean()
    v = float(np.var(r))
    rows = [{"lag_blocks": k, "lag_minutes": k * config.TIME_BLOCK_MIN,
             "autocorrelation": float(np.mean(r[:-k] * r[k:]) / v)}
            for k in range(1, max_lag + 1)]
    return pd.DataFrame(rows).round(4)


def build_report(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    rtm = RtmPriceForecaster(df)
    filled = rtm.series(known_until=len(df))
    out = {
        "data_dictionary": data_dictionary(),
        "quality_checks": quality_checks(df),
        "descriptive_stats": descriptive_stats(df),
        "residual_autocorrelation": residual_autocorrelation(df),
    }
    out.update(pattern_tables(df))
    from src.reporting import forecast_evaluation
    out["forecast_accuracy"] = forecast_evaluation(df, filled)
    return out
