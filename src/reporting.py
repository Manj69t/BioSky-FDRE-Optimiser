"""Summaries, KPIs and the comparison tables written to outputs/."""
from __future__ import annotations

import numpy as np
import pandas as pd

import config
from src import battery
from src.forecasting import forecast_accuracy


def daily_summary(diag: pd.DataFrame, execution: pd.DataFrame) -> pd.DataFrame:
    dt = config.DT_HOURS
    d = diag.copy()
    e = execution.reset_index(drop=True)
    d["gen_mwh"] = d["gen_actual"] * dt
    d["fdre_mwh"] = e["fdre_actual"].to_numpy() * dt
    d["curtailed_mwh"] = e["curtailed"].to_numpy() * dt
    d["dam_buy_mwh"] = e["dam_buy_actual"].to_numpy() * dt
    d["rtm_buy_mwh"] = e["rtm_buy_actual"].to_numpy() * dt
    d["dam_sell_mwh"] = e["dam_sell_actual"].to_numpy() * dt
    d["rtm_sell_mwh"] = e["rtm_sell_actual"].to_numpy() * dt
    d["charge_mwh"] = e["bess_charge_actual"].to_numpy() * dt
    d["discharge_mwh"] = e["bess_discharge_actual"].to_numpy() * dt
    d["fdre_shortfall_mwh"] = e["fdre_shortfall"].to_numpy() * dt
    d["peak_fdre_mwh"] = d["fdre_mwh"] * d["peak_flag"]
    d["peak_contract_mwh"] = config.FDRE_CONTRACT_MW * dt * d["peak_flag"]
    d["dsm_rs"] = d["dsm_fdre_rs"] + d["dsm_dam_rs"] + d["dsm_rtm_rs"]
    agg = {
        "gen_mwh": "sum", "fdre_mwh": "sum", "curtailed_mwh": "sum",
        "dam_buy_mwh": "sum", "rtm_buy_mwh": "sum", "dam_sell_mwh": "sum",
        "rtm_sell_mwh": "sum", "charge_mwh": "sum", "discharge_mwh": "sum",
        "fdre_shortfall_mwh": "sum", "peak_fdre_mwh": "sum",
        "peak_contract_mwh": "sum", "fdre_revenue_rs": "sum",
        "dam_sell_rs": "sum", "rtm_sell_rs": "sum", "dam_buy_rs": "sum",
        "rtm_buy_rs": "sum", "dsm_fdre_rs": "sum", "dsm_dam_rs": "sum",
        "dsm_rtm_rs": "sum", "dsm_rs": "sum", "wear_rs": "sum",
        "net_revenue_rs": "sum",
    }
    out = d.groupby("date", as_index=False).agg(agg)
    out["peak_ratio"] = out["peak_fdre_mwh"] / out["peak_contract_mwh"]
    out["soc_end"] = e.groupby(d["date"].to_numpy())["bess_soc_actual"].last().to_numpy()
    cols = ["date"] + [c for c in out.columns if c != "date"]
    return out[cols].round(4)


def battery_report(execution: pd.DataFrame, diag: pd.DataFrame) -> dict:
    e = execution.reset_index(drop=True)
    m = battery.summarise(e["bess_charge_actual"].to_numpy(),
                          e["bess_discharge_actual"].to_numpy(),
                          e["bess_soc_actual"].to_numpy(),
                          diag["peak_flag"].to_numpy())
    dt = config.DT_HOURS
    disch = e["bess_discharge_actual"].to_numpy() * dt
    price = np.minimum(diag["dam_price"].to_numpy(), diag["rtm_price"].to_numpy())
    chg = e["bess_charge_actual"].to_numpy() * dt
    m.extras.update({
        "round_trip_efficiency": config.ROUND_TRIP_EFFICIENCY,
        "wear_rate_rs_per_mwh": config.BESS_WEAR_COST_RS_PER_MWH,
        "avg_price_when_charging_rs_mwh":
            float(np.average(price, weights=chg)) if chg.sum() > 0 else 0.0,
        "avg_price_when_discharging_rs_mwh":
            float(np.average(price, weights=disch)) if disch.sum() > 0 else 0.0,
        "water_value_mean_rs_mwh": float(diag["water_value_rs_mwh"].mean()),
        "water_value_p10_rs_mwh": float(np.percentile(diag["water_value_rs_mwh"], 10)),
        "water_value_p90_rs_mwh": float(np.percentile(diag["water_value_rs_mwh"], 90)),
    })
    return m.as_dict()


def monthly_summary(result, validation_violations: int | None = None) -> dict:
    """One flat dictionary of every headline KPI for a strategy."""
    e = result.execution.reset_index(drop=True)
    d = result.diagnostics
    dt = config.DT_HOURS
    gen_mwh = float((e["gen_actual"] * dt).sum())
    fdre_mwh = float((e["fdre_actual"] * dt).sum())
    peak_mwh = result.extras["peak_delivered_mwh"]
    peak_contract = result.extras["peak_contract_mwh"]
    bat = battery_report(result.execution, d)
    dam_sell = float(d["dam_sell_rs"].sum())
    rtm_sell = float(d["rtm_sell_rs"].sum())
    dam_buy = float(d["dam_buy_rs"].sum())
    rtm_buy = float(d["rtm_buy_rs"].sum())
    out = {
        "strategy": result.strategy.key,
        "strategy_name": result.strategy.name,
        "net_revenue_rs": float(e["net_revenue_rs"].sum()),
        "fdre_revenue_rs": float(d["fdre_revenue_rs"].sum()),
        "dam_sell_revenue_rs": dam_sell,
        "rtm_sell_revenue_rs": rtm_sell,
        "dam_purchase_cost_rs": dam_buy,
        "rtm_purchase_cost_rs": rtm_buy,
        "dam_net_revenue_rs": dam_sell - dam_buy,
        "rtm_net_revenue_rs": rtm_sell - rtm_buy,
        "market_net_revenue_rs": dam_sell + rtm_sell - dam_buy - rtm_buy,
        "dsm_penalty_rs": float(e["dsm_penalty_rs"].sum()),
        "dsm_fdre_rs": float(d["dsm_fdre_rs"].sum()),
        "dsm_dam_rs": float(d["dsm_dam_rs"].sum()),
        "dsm_rtm_rs": float(d["dsm_rtm_rs"].sum()),
        "bess_wear_cost_rs": float(d["wear_rs"].sum()),
        "generation_mwh": gen_mwh,
        "fdre_delivered_mwh": fdre_mwh,
        "contracted_mwh": float(config.FDRE_CONTRACT_MW * dt * len(e)),
        "fdre_delivery_ratio": fdre_mwh / (config.FDRE_CONTRACT_MW * dt * len(e)),
        "curtailed_mwh": float((e["curtailed"] * dt).sum()),
        "curtailed_share_of_generation": float((e["curtailed"] * dt).sum() / gen_mwh) if gen_mwh else 0.0,
        "dam_purchase_mwh": float((e["dam_buy_actual"] * dt).sum()),
        "rtm_purchase_mwh": float((e["rtm_buy_actual"] * dt).sum()),
        "dam_sell_mwh": float((e["dam_sell_actual"] * dt).sum()),
        "rtm_sell_mwh": float((e["rtm_sell_actual"] * dt).sum()),
        "fdre_shortfall_mwh": float((e["fdre_shortfall"] * dt).sum()),
        "market_deviation_mwh": float((e["market_deviation"] * dt).sum()),
        "peak_delivered_mwh": peak_mwh,
        "peak_contract_mwh": peak_contract,
        "peak_supply_ratio": peak_mwh / peak_contract if peak_contract else 0.0,
        "peak_obligation_met": bool(peak_mwh / peak_contract > config.PEAK_SUPPLY_MIN_RATIO),
        "n_revisions": int(len(result.revisions)),
        "runtime_s": result.runtime_s,
        "constraint_violations": validation_violations,
    }
    out.update({f"bess_{k}": v for k, v in bat.items()})
    out.update({f"solver_{k}": v for k, v in result.solver_stats.items()})
    return out


def settlement_breakdown(diag: pd.DataFrame) -> pd.DataFrame:
    """Waterfall-ready decomposition of monthly net revenue."""
    rows = [
        ("FDRE energy revenue", float(diag["fdre_revenue_rs"].sum())),
        ("DAM sale revenue", float(diag["dam_sell_rs"].sum())),
        ("RTM sale revenue", float(diag["rtm_sell_rs"].sum())),
        ("DAM purchase cost", -float(diag["dam_buy_rs"].sum())),
        ("RTM purchase cost", -float(diag["rtm_buy_rs"].sum())),
        ("DSM penalty - FDRE", -float(diag["dsm_fdre_rs"].sum())),
        ("DSM penalty - DAM sell", -float(diag["dsm_dam_rs"].sum())),
        ("DSM penalty - RTM sell", -float(diag["dsm_rtm_rs"].sum())),
        ("BESS wear cost", -float(diag["wear_rs"].sum())),
    ]
    out = pd.DataFrame(rows, columns=["component", "amount_rs"])
    out.loc[len(out)] = ["Net revenue", out["amount_rs"].sum()]
    return out.round(2)


def forecast_evaluation(df: pd.DataFrame, rtm_fc_filled: np.ndarray | None = None) -> pd.DataFrame:
    rows = []
    rows.append({"series": "generation (MW)", **forecast_accuracy(df["gen_act"], df["gen_fc"])})
    rows.append({"series": "DAM price (Rs/MWh)", **forecast_accuracy(df["dam_act"], df["dam_fc"])})
    rows.append({"series": "RTM price (Rs/MWh), as supplied",
                 **forecast_accuracy(df["rtm_act"], df["rtm_fc"])})
    if rtm_fc_filled is not None:
        rows.append({"series": "RTM price (Rs/MWh), gaps filled causally",
                     **forecast_accuracy(df["rtm_act"], rtm_fc_filled)})
    peak = df["peak_flag"].to_numpy().astype(bool)
    rows.append({"series": "generation, peak blocks only",
                 **forecast_accuracy(df["gen_act"][peak], df["gen_fc"][peak])})
    rows.append({"series": "generation, off-peak blocks only",
                 **forecast_accuracy(df["gen_act"][~peak], df["gen_fc"][~peak])})
    return pd.DataFrame(rows).round(4)


def model_comparison(summaries: list[dict], baseline_key: str = "A") -> pd.DataFrame:
    out = pd.DataFrame(summaries)
    base = out.loc[out["strategy"] == baseline_key, "net_revenue_rs"]
    if len(base):
        b = float(base.iloc[0])
        out["uplift_vs_baseline_rs"] = out["net_revenue_rs"] - b
        out["uplift_vs_baseline_pct"] = 100.0 * (out["net_revenue_rs"] - b) / abs(b)
    return out


def revision_analysis(revisions: pd.DataFrame) -> pd.DataFrame:
    if not len(revisions):
        return pd.DataFrame(columns=["item", "n_revisions", "mean_abs_change_mw",
                                     "max_abs_change_mw", "mean_lead_blocks"])
    r = revisions.copy()
    r["abs_change"] = (r["new_quantity"] - r["old_quantity"]).abs()
    r["lead"] = r["target_block"] - r["decision_block"]
    out = r.groupby("item").agg(
        n_revisions=("item", "size"),
        mean_abs_change_mw=("abs_change", "mean"),
        max_abs_change_mw=("abs_change", "max"),
        mean_lead_blocks=("lead", "mean"),
        min_lead_blocks=("lead", "min"),
    ).reset_index()
    return out.round(4)
