"""
Data loading and canonicalisation.

Builds ONE tidy frame with a global, strictly increasing block index so that
the rolling-horizon loop never has to reason about day boundaries:

    g          0 .. N-1           global block index (0-based, loop index)
    date       datetime.date      calendar day
    block      1 .. 96            block of day (1-indexed, as required in the
                                   output CSVs)
    peak_flag  0/1                block falls inside PEAK_HOURS
    gen_fc     MW                 day-ahead generation forecast
    gen_act    MW                 actual generation (revealed block by block)
    dam_fc     Rs/MWh             day-ahead DAM price forecast
    rtm_fc     Rs/MWh             day-ahead RTM price forecast
    dam_act    Rs/MWh             DAM actual (known before the DAM lock)
    rtm_act    Rs/MWh             RTM actual (revealed when the block runs)
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

import config

log = logging.getLogger(__name__)


def _read_generation(path: Path, value_col: str, out_col: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "ts" not in df.columns or value_col not in df.columns:
        raise ValueError(f"{path.name}: expected columns ['ts', '{value_col}'], got {list(df.columns)}")
    # "2026-11-01 00:00:00.000 +0530" -> tz-aware, then drop tz (all data is IST)
    ts = pd.to_datetime(df["ts"], format="mixed", utc=False)
    try:
        ts = ts.dt.tz_localize(None)
    except TypeError:          # already tz-naive
        pass
    out = pd.DataFrame({"ts": ts, out_col: pd.to_numeric(df[value_col], errors="coerce")})
    return out.sort_values("ts").reset_index(drop=True)


def _read_prices(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    needed = {"date", "from", "dam_forecast", "rtm_forecast", "dam_actual", "rtm_actual"}
    missing = needed - set(df.columns)
    if missing:
        raise ValueError(f"{path.name}: missing columns {sorted(missing)}")
    ts = pd.to_datetime(df["date"].astype(str) + " " + df["from"].astype(str))
    out = pd.DataFrame({
        "ts": ts,
        "dam_fc": pd.to_numeric(df["dam_forecast"], errors="coerce"),
        "rtm_fc": pd.to_numeric(df["rtm_forecast"], errors="coerce"),
        "dam_act": pd.to_numeric(df["dam_actual"], errors="coerce"),
        "rtm_act": pd.to_numeric(df["rtm_actual"], errors="coerce"),
    })
    return out.sort_values("ts").reset_index(drop=True)


def load_dataset(data_dir: Path | None = None) -> pd.DataFrame:
    """Load, merge and canonicalise the company data pack."""
    data_dir = Path(data_dir or config.DATA_DIR)
    gen_act = _read_generation(data_dir / config.FILE_GEN_ACTUAL, "ttl_power", "gen_act")
    gen_fc = _read_generation(data_dir / config.FILE_GEN_FORECAST, "forecast_power", "gen_fc")
    prices = _read_prices(data_dir / config.FILE_PRICES)

    df = gen_fc.merge(gen_act, on="ts", how="outer").merge(prices, on="ts", how="outer")
    df = df.sort_values("ts").reset_index(drop=True)

    # --- structural checks -------------------------------------------------
    expected_step = pd.Timedelta(minutes=config.TIME_BLOCK_MIN)
    gaps = df["ts"].diff().dropna()
    if not (gaps == expected_step).all():
        bad = df.loc[gaps[gaps != expected_step].index, "ts"]
        raise ValueError(f"timestamp grid is not uniform {config.TIME_BLOCK_MIN}-min; first break at {bad.iloc[0]}")
    if df["ts"].duplicated().any():
        raise ValueError("duplicate timestamps in the merged dataset")

    df["date"] = df["ts"].dt.date
    minutes_of_day = df["ts"].dt.hour * 60 + df["ts"].dt.minute
    df["block"] = (minutes_of_day // config.TIME_BLOCK_MIN + 1).astype(int)
    df["g"] = np.arange(len(df), dtype=int)
    df["day_index"] = (df["g"] // config.BLOCKS_PER_DAY).astype(int)
    df["peak_flag"] = df["block"].isin(config.PEAK_BLOCKS).astype(int)

    if len(df) % config.BLOCKS_PER_DAY != 0:
        raise ValueError(f"dataset length {len(df)} is not a whole number of {config.BLOCKS_PER_DAY}-block days")
    n_days = len(df) // config.BLOCKS_PER_DAY
    log.info("loaded %d blocks = %d days (%s .. %s)", len(df), n_days, df['ts'].iloc[0], df['ts'].iloc[-1])

    cols = ["g", "ts", "date", "day_index", "block", "peak_flag",
            "gen_fc", "gen_act", "dam_fc", "rtm_fc", "dam_act", "rtm_act"]
    return df[cols]


def n_days(df: pd.DataFrame) -> int:
    return len(df) // config.BLOCKS_PER_DAY
