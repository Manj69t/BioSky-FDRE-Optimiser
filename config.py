"""
Central configuration for the BioSky FDRE Dispatch Decision Optimiser.

ALL tunable constants live in this module.  No numeric assumption is
hard-coded anywhere else in the project (assignment section 5 /
"All constants sit in one block at the top of the code").

Units convention used throughout the project
--------------------------------------------
    power      : MW            (quantity fields of the output CSVs)
    energy     : MWh           (power * TIME_BLOCK_MIN / 60)
    price      : Rs/MWh
    money      : Rs
    SoC        : fraction of BESS_CAPACITY_MWH (0..1)
"""
from __future__ import annotations

from pathlib import Path

# --------------------------------------------------------------------------
# 0. Paths (all relative -> portable, Windows / Linux / macOS safe)
# --------------------------------------------------------------------------
PROJECT_ROOT: Path = Path(__file__).resolve().parent
DATA_DIR: Path = PROJECT_ROOT / "data"
OUTPUT_DIR: Path = PROJECT_ROOT / "outputs"
DAY_AHEAD_DIR: Path = OUTPUT_DIR / "day_ahead"
FIGURE_DIR: Path = PROJECT_ROOT / "figures"
DOCUMENT_DIR: Path = PROJECT_ROOT / "documents"

# Raw data files shipped in the company data pack
FILE_PRICES: str = "price_forecast.csv"      # date, from, dam/rtm forecast + actual
FILE_GEN_ACTUAL: str = "fdre_live.csv"       # ts, ttl_power          (actual generation)
FILE_GEN_FORECAST: str = "fdre_forecast.csv" # ts, forecast_power     (day-ahead forecast)

# --------------------------------------------------------------------------
# 1. Time structure (assignment section 5)
# --------------------------------------------------------------------------
TIME_BLOCK_MIN: int = 15
BLOCKS_PER_DAY: int = 96
DT_HOURS: float = TIME_BLOCK_MIN / 60.0          # 0.25 h -> MW to MWh

# --------------------------------------------------------------------------
# 2. Market gate closures (assignment section 4)
# --------------------------------------------------------------------------
# The quantity of block b is frozen from the start of block b-5, i.e. the last
# revision of block b happens at the start of block b-6.  Equivalently: at the
# start of block t, blocks t .. t+5 are locked and t+6 onwards are revisable.
RTM_LOCK_BLOCKS: int = 6
FDRE_LOCK_BLOCKS: int = 6

# Wall-clock position, on day D-1, at which the day-ahead plan for day D is
# built and the DAM is locked.  IEX DAM gate closure is 10:00 -> block 40 of
# the previous day (blocks are 1-indexed, block 40 covers 09:45-10:00).
# Documented assumption: the plan is built at the START of block 41 of day D-1,
# so actual generation / RTM prices up to and including block 40 of day D-1
# are known, and nothing later is.
DA_PLAN_BLOCK: int = 41
# Blocks of look-ahead beyond the end of the planned day, so that the SoC left
# at midnight is valued rather than dumped.
DA_LOOKAHEAD_TAIL_BLOCKS: int = 24

# --------------------------------------------------------------------------
# 3. Contract (assignment section 5)
# --------------------------------------------------------------------------
FDRE_CONTRACT_MW: float = 140.0
FDRE_TARIFF_RS_MWH: float = 4500.0
PEAK_SUPPLY_MIN_RATIO: float = 0.90
PEAK_HOURS: list[tuple[int, int]] = [(5, 7), (21, 23)]   # [start_hour, end_hour)

# --------------------------------------------------------------------------
# 4. BESS (assignment section 5)
# --------------------------------------------------------------------------
BESS_CAPACITY_MWH: float = 180.0
BESS_MAX_CHARGE_MW: float = 20.0
BESS_MAX_DISCHARGE_MW: float = 20.0
BESS_EFFICIENCY: float = 0.93        # applied once on charge and once on discharge
BESS_INITIAL_SOC: float = 1.00
BESS_MIN_SOC: float = 0.00           # usable capacity is already net of DoD limits
BESS_MAX_SOC: float = 1.00

# --------------------------------------------------------------------------
# 5. Deviation settlement - DSM slabs (assignment section 5)
# --------------------------------------------------------------------------
DSM_SLAB_LIMITS_PCT: list[float] = [5.0, 10.0]
DSM_SLAB_PENALTY_PCT: list[float] = [0.0, 10.0, 100.0]

# --------------------------------------------------------------------------
# 6. ASSUMED parameters - NOT supplied by the company
#    (declared separately so they are never mistaken for contract data)
# --------------------------------------------------------------------------
# Battery wear / degradation cost, Rs per MWh of DISCHARGED energy.
# Illustrative derivation (documented in documents/ASSUMPTIONS.md):
#   usable-capex ~ Rs 1.0 crore / MWh, 60% of capex attributable to cycling,
#   12 000 equivalent full cycles to end of life
#   -> 10,000,000 * 0.60 / 12,000 = 500 Rs per MWh discharged.
BESS_WEAR_COST_RS_PER_MWH: float = 500.0
WEAR_ON_CHARGE_LEG: bool = False     # True -> split the cost over both legs

# Rolling-horizon look-ahead, in blocks (24 h = 96).
ROLLING_HORIZON_BLOCKS: int = 96
# Re-optimisation cadence in blocks.  1 = re-solve at the start of every block
# (full MPC).  Any value k>1 still respects the 6-block lock, it only makes the
# optimiser less responsive, never non-compliant.
REOPT_EVERY_BLOCKS: int = 1
# Re-optimisation cadence used for the SENSITIVITY scenarios only.  A coarser
# cadence makes 29 extra month-long simulations affordable on a laptop; it never
# relaxes a rule, it only makes the optimiser less responsive, so the scenario
# comparison stays like for like.  The official submission case always runs at
# REOPT_EVERY_BLOCKS.
SENSITIVITY_REOPT_EVERY_BLOCKS: int = 4

# Terminal value of stored energy at the end of a rolling horizon.  Prevents
# the optimiser from dumping the battery at the horizon edge.  Energy left in
# the pack can only be realised by discharging it to FDRE later, so it is
# valued at TERMINAL_VALUE_PRICE_FRACTION of the FDRE tariff, net of the
# discharge efficiency and of the wear cost of that future discharge:
#     value per MWh of SoC = eta * (frac * tariff - wear)
# This is always strictly below the best realisable value, so the optimiser can
# never profit from simply hoarding energy at the horizon edge.
TERMINAL_VALUE_PRICE_FRACTION: float = 0.85
# Minimum SoC the plan aims to leave at the end of each day (fraction).
END_OF_DAY_SOC_TARGET: float = 0.35
END_OF_DAY_SOC_PENALTY_RS_MWH: float = 2000.0   # soft-constraint price, Rs/MWh
# Price, Rs/MWh, of breaching the Model C pre-peak SoC reserve (soft).
RESERVE_SOC_PENALTY_RS_MWH: float = 1500.0

# Peak-compliance safety margin.  The optimiser targets
# PEAK_SUPPLY_MIN_RATIO + PEAK_MARGIN so that forecast error and numerical
# tolerance cannot push the realised monthly ratio below the contractual 90%.
PEAK_MARGIN: float = 0.02
# Residual-quantile level of the generation estimate that the monthly
# peak-supply obligation is planned against (see
# information.InformationSet.peak_safe_generation).
PEAK_OBLIGATION_GEN_QUANTILE: float = 0.25
# Cold start.  On the first day of the dataset there is no trailing residual
# history, so an empirical quantile is simply zero and the peak obligation
# would be planned on the raw forecast - which misses it about half the time.
# Until a full window of observations exists, the conservative peak estimate is
# blended with a flat haircut on the forecast, weighted by how much history has
# actually accumulated.
PEAK_COLD_START_HAIRCUT: float = 0.30
PEAK_COLD_START_WARMUP_BLOCKS: int = 2 * BLOCKS_PER_DAY
# The quantile above is only the STARTING point.  During the run it is adapted
# by a proportional controller on the realised peak-supply ratio (see
# simulator.Simulator.update_peak_controller): if less of the scheduled peak
# energy is being delivered than the obligation needs, the quantile is lowered,
# which forces the optimiser to buy more of the peak gap instead of relying on
# forecast generation; if the obligation is comfortably ahead, the quantile
# rises again and the purchases stop.
PEAK_Q_MIN: float = 0.02
PEAK_Q_MAX: float = 0.45
PEAK_Q_GAIN: float = 2.0
PEAK_REALISATION_TARGET: float = 0.93
# While the monthly peak obligation is binding, the FDRE schedule of a peak
# block is pushed up to this share of the contracted quantity.  Delivery in a
# peak block is min(schedule, generation + purchases + discharge), so a
# schedule below the contract throws peak energy away even when the energy is
# physically there - and peak energy is exactly what the obligation measures.
# The floor is a soft constraint priced at PEAK_SCHEDULE_PRICE_RS_MWH, which is
# above the margin on any purchase but below the price of missing the monthly
# obligation, so it binds in normal blocks and yields in extreme ones.
PEAK_SCHEDULE_FLOOR_RATIO: float = 1.00
PEAK_SCHEDULE_PRICE_RS_MWH: float = 8000.0
# The peak-block generation cap is applied only while the obligation is
# actually binding, measured as the pro-rated target divided by the most the
# contract allows in those blocks.
PEAK_BINDING_THRESHOLD: float = 0.50
# Price, Rs/MWh, charged in the objective for falling short of the running peak
# target.  Must exceed the worst price the optimiser would ever pay to buy
# energy, otherwise the obligation is not binding.
PEAK_SHORTFALL_PRICE_RS_MWH: float = 20000.0

# Price, Rs/MWh, charged for committing purchases into headroom that the
# assumed generation may occupy.  The no-overbuy rule is a RISK constraint, not
# a contractual one, so it is softened with this price: that keeps the model
# feasible when generation forecasts move after a purchase was already locked,
# while still making over-commitment unattractive (buying above the tariff is
# never profitable, so in practice the constraint binds like a hard one).
# Priced far above any market price, so the no-overbuy bound behaves as a hard
# constraint on the quantities the epoch is still free to choose, and the slack
# exists only to keep the model feasible when a purchase that has ALREADY
# cleared sits above the headroom a later forecast implies.
OVERBUY_PENALTY_RS_MWH: float = 20000.0

# Model C (forecast-aware) settings -------------------------------------
BIAS_WINDOW_DAYS: int = 7            # trailing window for causal bias correction
# Residual-quantile level at which generation is committed to the FDRE
# schedule.  "auto" lets Model C pick the level that maximises the expected
# block value against the trailing residual distribution and the DSM slabs
# (see forecasting.GenerationForecaster.optimal_commit_levels); a float pins it.
GEN_QUANTILE_FOR_COMMITMENT: float | str = "auto"
GEN_QUANTILE_FOR_COMMITMENT_FALLBACK: float = 0.65
# Residual-quantile level at which SURPLUS is committed to a market sale.
# Surplus is a tail quantity (generation above the contracted quantity), so its
# relative forecast error is far larger than that of generation itself, and an
# undelivered sale is charged at 100% of the market price in the top DSM band.
# Sales are therefore committed against a deliberately low quantile.
GEN_QUANTILE_FOR_SELL: float = 0.10
# The sale-commitment quantile is a RISK control, not forecast intelligence, so
# it applies to every strategy, including the deterministic optimiser.  Measured
# over the month, committing sales on the point forecast costs several times
# what the sales earn, because surplus is a tail quantity and an undelivered
# sale is charged at 100% of the market price.
SELL_RISK_CONTROL_FOR_ALL_MODELS: bool = True
# Residual-quantile level used to size purchases in PEAK blocks.  The monthly
# peak-supply obligation gives delivered peak energy a shadow value well above
# the FDRE tariff, so the plain price/tariff newsvendor level is the wrong
# trade-off there: purchases are sized so that the scheduled peak delivery is
# near-certain instead.
# Shadow value, Rs/MWh, added to the FDRE tariff for energy delivered in a
# PEAK block when Model C sizes its commitments.  It represents the monthly
# peak-supply obligation: a peak MWh is worth the tariff plus the cost of
# having to find that MWh somewhere else later.  Swept in the sensitivity run.
PEAK_ENERGY_PREMIUM_RS_MWH: float = 2000.0
# How Model C sets the generation level that market purchases are sized
# against.  "newsvendor" uses the closed-form service level price/tariff derived
# in forecasting.newsvendor_level - the correct rule for this decision, because
# the locked schedule caps the generation contribution at the committed level,
# so a purchase only earns the tariff in the states where generation
# under-performs.  "ev_table" uses the grid-searched expected-value table, which
# also prices the DSM slabs; it was measured and is kept for the ablation.
PURCHASE_SIZING_RULE: str = "ev_table"
RESERVE_SOC_FOR_PEAK: float = 0.15   # SoC held back ahead of peak windows

# --------------------------------------------------------------------------
# 7. Rule interpretation switches (documented in ASSUMPTIONS.md)
# --------------------------------------------------------------------------
# Strict reading of "sell only surplus": market sales may use only the part of
# the surplus that is not simultaneously sent to the battery, i.e.
#       sell_total + bess_charge <= max(0, gen - C)      when gen > C
# The battery may still charge in any block (irrespective of surplus) when
# nothing is sold in that block.  False -> the literal rule sell <= gen - C.
STRICT_SURPLUS_NETTING: bool = True
# Actual energy delivered to FDRE may not exceed the locked FDRE schedule
# (assignment section 5: "energy above the locked quantity is curtailed or
# goes to the BESS").
FDRE_DELIVERY_CAPPED_BY_SCHEDULE: bool = True

# --------------------------------------------------------------------------
# 8. Solver / numerics
# --------------------------------------------------------------------------
SOLVER_NAME: str = "highs"
SOLVER_TIME_LIMIT_S: float = 30.0
SOLVER_MIP_REL_GAP: float = 1e-4
SOLVER_THREADS: int = 2
EPS: float = 1e-6                    # numerical tolerance for validation
# Probe size, in MWh, for the finite-difference water value of stored energy.
WATER_VALUE_PROBE_MWH: float = 1.0
# Lower bound on the peak-supply realisation factor used in the feedback loop.
PEAK_REALISATION_FLOOR: float = 0.60
RANDOM_SEED: int = 20231028          # reproducibility (enrolment-derived)

# --------------------------------------------------------------------------
# 9. Derived constants
# --------------------------------------------------------------------------
BESS_MAX_CHARGE_MWH: float = BESS_MAX_CHARGE_MW * DT_HOURS
BESS_MAX_DISCHARGE_MWH: float = BESS_MAX_DISCHARGE_MW * DT_HOURS
ROUND_TRIP_EFFICIENCY: float = BESS_EFFICIENCY ** 2      # 0.8649
TERMINAL_SOC_VALUE_RS_MWH: float = BESS_EFFICIENCY * (
    TERMINAL_VALUE_PRICE_FRACTION * FDRE_TARIFF_RS_MWH - BESS_WEAR_COST_RS_PER_MWH)
CONTRACT_ENERGY_PER_BLOCK_MWH: float = FDRE_CONTRACT_MW * DT_HOURS


def peak_blocks_of_day() -> list[int]:
    """1-indexed block numbers that fall inside PEAK_HOURS."""
    blocks: list[int] = []
    per_hour = 60 // TIME_BLOCK_MIN
    for h0, h1 in PEAK_HOURS:
        blocks.extend(range(h0 * per_hour + 1, h1 * per_hour + 1))
    return blocks


PEAK_BLOCKS: list[int] = peak_blocks_of_day()        # [21..28] + [85..92]
PEAK_BLOCKS_PER_DAY: int = len(PEAK_BLOCKS)          # 16


def as_dict() -> dict[str, object]:
    """Flat snapshot of every constant, used in reports and the dashboard."""
    skip = {"Path", "annotations"}
    return {
        k: v for k, v in globals().items()
        if k.isupper() and k not in skip and not k.startswith("_")
    }
