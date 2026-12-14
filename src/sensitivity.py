"""
Sensitivity analysis.

The official submission case is never touched: every scenario below is run as a
separate simulation with a temporarily patched configuration constant, and the
results are written to a clearly separated file.  The parameters swept are the
ones the assignment and the data pack leave open, plus the ASSUMED battery wear
cost, which is not a company-provided value.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager

import pandas as pd

import config

log = logging.getLogger(__name__)


@contextmanager
def patched(**overrides):
    """Temporarily override module-level constants in config."""
    old = {}
    for k, v in overrides.items():
        if not hasattr(config, k):
            raise AttributeError(f"config has no constant {k}")
        old[k] = getattr(config, k)
        setattr(config, k, v)
    # keep derived constants consistent
    _refresh_derived()
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(config, k, v)
        _refresh_derived()


def _refresh_derived() -> None:
    config.DT_HOURS = config.TIME_BLOCK_MIN / 60.0
    config.BESS_MAX_CHARGE_MWH = config.BESS_MAX_CHARGE_MW * config.DT_HOURS
    config.BESS_MAX_DISCHARGE_MWH = config.BESS_MAX_DISCHARGE_MW * config.DT_HOURS
    config.ROUND_TRIP_EFFICIENCY = config.BESS_EFFICIENCY ** 2
    config.TERMINAL_SOC_VALUE_RS_MWH = config.BESS_EFFICIENCY * (
        config.TERMINAL_VALUE_PRICE_FRACTION * config.FDRE_TARIFF_RS_MWH
        - config.BESS_WEAR_COST_RS_PER_MWH)
    config.CONTRACT_ENERGY_PER_BLOCK_MWH = config.FDRE_CONTRACT_MW * config.DT_HOURS


SCENARIOS: list[tuple[str, str, dict]] = [
    ("battery wear cost", "0 Rs/MWh", {"BESS_WEAR_COST_RS_PER_MWH": 0.0}),
    ("battery wear cost", "250 Rs/MWh", {"BESS_WEAR_COST_RS_PER_MWH": 250.0}),
    ("battery wear cost", "500 Rs/MWh (base case)", {}),
    ("battery wear cost", "1000 Rs/MWh", {"BESS_WEAR_COST_RS_PER_MWH": 1000.0}),
    ("battery wear cost", "2000 Rs/MWh", {"BESS_WEAR_COST_RS_PER_MWH": 2000.0}),
    ("battery energy capacity", "90 MWh", {"BESS_CAPACITY_MWH": 90.0}),
    ("battery energy capacity", "180 MWh (base case)", {}),
    ("battery energy capacity", "360 MWh", {"BESS_CAPACITY_MWH": 360.0}),
    ("battery power limit", "10 MW", {"BESS_MAX_CHARGE_MW": 10.0, "BESS_MAX_DISCHARGE_MW": 10.0}),
    ("battery power limit", "20 MW (base case)", {}),
    ("battery power limit", "40 MW", {"BESS_MAX_CHARGE_MW": 40.0, "BESS_MAX_DISCHARGE_MW": 40.0}),
    ("battery efficiency", "0.90 per leg", {"BESS_EFFICIENCY": 0.90}),
    ("battery efficiency", "0.93 per leg (base case)", {}),
    ("battery efficiency", "0.96 per leg", {"BESS_EFFICIENCY": 0.96}),
    ("optimisation horizon", "48 blocks", {"ROLLING_HORIZON_BLOCKS": 48}),
    ("optimisation horizon", "96 blocks (base case)", {}),
    ("optimisation horizon", "144 blocks", {"ROLLING_HORIZON_BLOCKS": 144}),
    ("peak safety margin", "0.5% above 90%", {"PEAK_MARGIN": 0.005}),
    ("peak safety margin", "2% above 90% (base case)", {}),
    ("peak safety margin", "5% above 90%", {"PEAK_MARGIN": 0.05}),
    ("peak obligation quantile", "0.10", {"PEAK_OBLIGATION_GEN_QUANTILE": 0.10}),
    ("peak obligation quantile", "0.25 (base case)", {}),
    ("peak obligation quantile", "0.40", {"PEAK_OBLIGATION_GEN_QUANTILE": 0.40}),
    ("end-of-day SoC target", "0% (no target)", {"END_OF_DAY_SOC_TARGET": 0.0}),
    ("end-of-day SoC target", "35% (base case)", {}),
    ("end-of-day SoC target", "60%", {"END_OF_DAY_SOC_TARGET": 0.60}),
    ("sale commitment quantile", "0.02", {"GEN_QUANTILE_FOR_SELL": 0.02}),
    ("sale commitment quantile", "0.10 (base case)", {}),
    ("sale commitment quantile", "0.35", {"GEN_QUANTILE_FOR_SELL": 0.35}),
]


def run(df: pd.DataFrame, strategy, scenarios=None) -> pd.DataFrame:
    """Run every scenario for one strategy and return a tidy comparison frame."""
    from src.simulator import Simulator
    from src.reporting import monthly_summary

    rows = []
    for parameter, label, overrides in (scenarios or SCENARIOS):
        overrides = dict(overrides)
        overrides.setdefault("REOPT_EVERY_BLOCKS", config.SENSITIVITY_REOPT_EVERY_BLOCKS)
        with patched(**overrides):
            res = Simulator(df, strategy).run()
            s = monthly_summary(res)
        rows.append({
            "parameter": parameter, "scenario": label,
            "net_revenue_rs": s["net_revenue_rs"],
            "fdre_revenue_rs": s["fdre_revenue_rs"],
            "market_net_revenue_rs": s["market_net_revenue_rs"],
            "dsm_penalty_rs": s["dsm_penalty_rs"],
            "bess_wear_cost_rs": s["bess_wear_cost_rs"],
            "peak_supply_ratio": s["peak_supply_ratio"],
            "bess_equivalent_full_cycles": s["bess_equivalent_full_cycles"],
            "bess_throughput_mwh": s["bess_throughput_mwh"],
            "curtailed_mwh": s["curtailed_mwh"],
            "runtime_s": s["runtime_s"],
        })
        log.info("sensitivity %s = %s -> net Rs %.0f", parameter, label, rows[-1]["net_revenue_rs"])
    out = pd.DataFrame(rows)
    base = out.loc[out["scenario"].str.contains("base case"), "net_revenue_rs"]
    if len(base):
        b = float(base.iloc[0])
        out["delta_vs_base_rs"] = out["net_revenue_rs"] - b
        out["delta_vs_base_pct"] = 100.0 * (out["net_revenue_rs"] - b) / abs(b)
    return out.round(4)
