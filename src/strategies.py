"""Strategy definitions - the three comparable models."""
from __future__ import annotations

from dataclasses import dataclass

import config


@dataclass(frozen=True)
class Strategy:
    key: str
    name: str
    kind: str                      # "rule" | "milp"
    description: str
    use_bias_correction: bool = False
    use_persistence: bool = False
    use_ev_commitment: bool = False
    use_peak_soc_reserve: bool = False


MODEL_A = Strategy(
    key="A", name="Model A - rule-based baseline", kind="rule",
    description=("Greedy dispatch: FDRE first, charge at the first surplus, discharge at "
                 "the first shortfall, buy the remaining gap when the cheaper market is "
                 "below the tariff or the block is a peak block, sell the rest of the "
                 "surplus in the DAM.  No look-ahead and no valuation of stored energy."),
)

MODEL_B = Strategy(
    key="B", name="Model B - deterministic MILP optimiser", kind="milp",
    description=("Rolling-horizon MILP on the raw day-ahead forecasts: economic battery "
                 "dispatch against the water value of stored energy, price-based market "
                 "allocation, exact slab DSM in the objective, pro-rated monthly peak "
                 "obligation and a terminal value for end-of-horizon energy."),
)

MODEL_C = Strategy(
    key="C", name="Model C - forecast-aware MILP optimiser", kind="milp",
    description=("Model B plus the one piece of causal forecast intelligence that was "
                 "measured to pay: the generation forecast residual is strongly "
                 "autocorrelated (about 0.5 at the six-block gate), so the most recently "
                 "observed residuals are carried forward into the near horizon with the "
                 "measured autocorrelation as the decay profile.  The other candidates - "
                 "an hour-of-day bias correction, an expected-value commitment level and "
                 "a pre-peak SoC reserve - were implemented, measured over the full month "
                 "and REJECTED: see outputs/ablation_comparison.csv."),
    use_persistence=True,
)

# Ablation variants, used to MEASURE the contribution of each piece of forecast
# intelligence rather than assuming it helps.  Reported in
# outputs/ablation_comparison.csv.
ABLATION = {
    "C1 persistence only": Strategy(
        key="C1", name="persistence only", kind="milp",
        description="Model B plus the AR-style persistence correction.",
        use_persistence=True),
    "C2 EV commitment only": Strategy(
        key="C2", name="expected-value commitment only", kind="milp",
        description="Model B plus the expected-value commitment level.",
        use_ev_commitment=True),
    "C3 persistence + EV": Strategy(
        key="C3", name="persistence + EV commitment", kind="milp",
        description="Both together.",
        use_persistence=True, use_ev_commitment=True),
    "C4 + hour-of-day bias": Strategy(
        key="C4", name="persistence + EV + bias correction", kind="milp",
        description="Adds the trailing hour-of-day bias correction.",
        use_bias_correction=True, use_persistence=True, use_ev_commitment=True),
    "C5 + pre-peak SoC reserve": Strategy(
        key="C5", name="persistence + EV + pre-peak SoC reserve", kind="milp",
        description="Adds a soft SoC floor in the hour before each peak window.",
        use_persistence=True, use_ev_commitment=True, use_peak_soc_reserve=True),
}

ALL_STRATEGIES = {s.key: s for s in (MODEL_A, MODEL_B, MODEL_C)}
