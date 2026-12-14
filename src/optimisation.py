"""
Core optimisation engine: one rolling-horizon MILP builder, used by every
strategy and by every decision epoch (day-ahead planning, DAM finalisation and
in-day revisions).  There is exactly ONE formulation in the project; the
strategies differ only in the INFORMATION they feed into it.

Why MILP + rolling horizon
--------------------------
*   The objective and every obligation in section 3 are linear in the block
    quantities, except two logical conditions - "one market direction per
    block" and "no simultaneous charge and discharge" - which need binaries.
*   The DSM penalty is a *convex* increasing piecewise-linear function of the
    shortfall (0% -> 10% -> 100% of the reference rate), so it is represented
    exactly with three continuous band variables per settlement stream and
    needs no binaries at all.
*   The BESS couples all 2 880 blocks of the month through one state (SoC), and
    information arrives block by block.  Rolling horizon / MPC is the standard
    way to make a deterministic optimiser consume information causally: at each
    decision epoch we solve the remaining-horizon problem with the information
    set available at that instant, implement only what that epoch is allowed to
    change, and discard the rest of the plan.
*   The linear relaxation is tight, so HiGHS solves each epoch in milliseconds,
    which makes 2 880 epochs per strategy affordable on a laptop.

Variable block (9 continuous variables per block of the horizon)
----------------------------------------------------------------
    fg   generation delivered to FDRE                       MW
    ch   generation sent to BESS charging                    MW
    ds   BESS discharge delivered to FDRE                    MW
    sd   DAM sell, as DELIVERED                              MW
    sr   RTM sell, as DELIVERED                              MW
    bd   DAM buy (always clears in full)                     MW
    br   RTM buy (always clears in full)                     MW
    soc  state of charge after the block                     fraction
    fd   FDRE energy actually delivered                      MW

Extra variables
    FDRE / DAM-sell / RTM-sell DSM shortfall bands (3 each, locked blocks only)
    one peak-obligation shortfall variable per epoch
    end-of-day SoC deficit variables
    binary u  : 1 = this is a selling block  (only where surplus can exist)
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
from scipy import sparse
from scipy.optimize import linprog, milp, Bounds, LinearConstraint

import config
from src import dsm

log = logging.getLogger(__name__)

# ---- per-block variable offsets -----------------------------------------
V_FG, V_CH, V_DS, V_SD, V_SR, V_BD, V_BR, V_SOC, V_FD = range(9)
N_BLOCK_VARS = 9
VAR_NAMES = ["fg", "ch", "ds", "sd", "sr", "bd", "br", "soc", "fd"]


@dataclass
class EpochInput:
    """Everything the optimiser is allowed to know at one decision epoch."""
    t0: int                              # first block of the horizon (global index)
    gen_central: np.ndarray              # MW, generation available for the energy balance
    gen_commit: np.ndarray               # MW, cap on generation COMMITTED to the FDRE schedule
    gen_headroom: np.ndarray             # MW, generation assumed when sizing purchases
    gen_sell: np.ndarray                 # MW, generation assumed when committing a sale
    gen_peak_safe: np.ndarray            # MW, conservative generation for the peak obligation
    dam_price: np.ndarray                # Rs/MWh used for DAM (actual once known, else forecast)
    rtm_price: np.ndarray                # Rs/MWh used for RTM (forecast only - never the actual)
    peak_flag: np.ndarray                # 0/1
    soc0: float                          # SoC at the start of the horizon
    last_block_of_day: np.ndarray        # 0/1, flags the 96th block of each day in the horizon
    # lock masks and locked values (MW)
    fdre_locked: np.ndarray
    fdre_value: np.ndarray
    dam_locked: np.ndarray
    dam_sell_value: np.ndarray
    dam_buy_value: np.ndarray
    rtm_locked: np.ndarray
    rtm_sell_value: np.ndarray
    rtm_buy_value: np.ndarray
    # monthly peak obligation, pro-rated onto this horizon
    peak_target_mwh: float = 0.0
    # Model C extras
    soc_reserve_floor: np.ndarray | None = None   # soft SoC floor per block (fraction)
    peak_binding: bool = True                     # monthly peak obligation is binding
    terminal_soc_value_rs_mwh: float = config.TERMINAL_SOC_VALUE_RS_MWH
    enforce_bess_binaries: bool = False

    @property
    def T(self) -> int:
        return len(self.gen_central)


@dataclass
class EpochSolution:
    status: str
    objective: float
    x: dict[str, np.ndarray] = field(default_factory=dict)
    fdre_schedule: np.ndarray | None = None      # planned/locked FDRE quantity, MW
    soc: np.ndarray | None = None
    water_value_rs_mwh: float = 0.0              # marginal value of stored energy at t0
    peak_shortfall_mwh: float = 0.0
    solve_time_s: float = 0.0
    n_binaries: int = 0


class _Model:
    """Sparse LP/MILP assembler with named columns."""

    def __init__(self, n_block_vars: int, T: int):
        self.T = T
        self.n = n_block_vars * T
        self.lb = np.zeros(self.n)
        self.ub = np.full(self.n, np.inf)
        self.c = np.zeros(self.n)                 # minimisation vector
        self.integrality = np.zeros(self.n, dtype=int)
        self._rows_ub: list[tuple[dict[int, float], float]] = []
        self._rows_eq: list[tuple[dict[int, float], float]] = []
        self.extra_names: list[str] = []

    # -- columns ---------------------------------------------------------
    def idx(self, i: int, which: int) -> int:
        return i * N_BLOCK_VARS + which

    def add_col(self, name: str, lb: float = 0.0, ub: float = np.inf,
                cost: float = 0.0, integer: bool = False) -> int:
        j = self.n
        self.n += 1
        self.lb = np.append(self.lb, lb)
        self.ub = np.append(self.ub, ub)
        self.c = np.append(self.c, cost)
        self.integrality = np.append(self.integrality, 1 if integer else 0)
        self.extra_names.append(name)
        return j

    # -- rows ------------------------------------------------------------
    def add_ub(self, coeffs: dict[int, float], rhs: float) -> int:
        self._rows_ub.append((coeffs, rhs))
        return len(self._rows_ub) - 1

    def add_eq(self, coeffs: dict[int, float], rhs: float) -> int:
        self._rows_eq.append((coeffs, rhs))
        return len(self._rows_eq) - 1

    def matrices(self):
        def build(rows):
            if not rows:
                return sparse.csr_matrix((0, self.n)), np.zeros(0)
            data, ri, ci = [], [], []
            rhs = np.zeros(len(rows))
            for r, (coeffs, b) in enumerate(rows):
                rhs[r] = b
                for j, v in coeffs.items():
                    if v != 0.0:
                        ri.append(r); ci.append(j); data.append(v)
            return sparse.csr_matrix((data, (ri, ci)), shape=(len(rows), self.n)), rhs
        A_ub, b_ub = build(self._rows_ub)
        A_eq, b_eq = build(self._rows_eq)
        return A_ub, b_ub, A_eq, b_eq


def build_model(inp: EpochInput) -> tuple[_Model, dict]:
    """Assemble the epoch MILP.  Returns the model and a bookkeeping dict."""
    T = inp.T
    dt = config.DT_HOURS
    C = config.FDRE_CONTRACT_MW
    tau = config.FDRE_TARIFF_RS_MWH
    eta = config.BESS_EFFICIENCY
    Q = config.BESS_CAPACITY_MWH
    m = _Model(N_BLOCK_VARS, T)
    book: dict = {"soc_rows": [], "band_cols": {"fdre": {}, "dam": {}, "rtm": {}},
                  "binary_cols": {}, "peak_col": None, "eod_cols": []}

    surplus = np.maximum(0.0, inp.gen_central - C)
    # Market sales are a COMMITMENT: they are settled against the locked
    # quantity, and an undelivered sale is charged at 100% of the market price
    # in the top DSM band.  They are therefore sized against the committed
    # generation level, not against the central forecast.  For Model B the two
    # are identical; Model C commits only the surplus it expects to have.
    surplus_commit = np.maximum(0.0, inp.gen_sell - C)

    for i in range(T):
        fg, ch, ds = m.idx(i, V_FG), m.idx(i, V_CH), m.idx(i, V_DS)
        sd, sr = m.idx(i, V_SD), m.idx(i, V_SR)
        bd, br = m.idx(i, V_BD), m.idx(i, V_BR)
        soc, fd = m.idx(i, V_SOC), m.idx(i, V_FD)

        # ---------------- bounds -------------------------------------
        m.ub[fg] = max(0.0, min(inp.gen_commit[i], C))
        m.ub[ch] = min(config.BESS_MAX_CHARGE_MW, max(0.0, inp.gen_central[i]))
        m.ub[ds] = config.BESS_MAX_DISCHARGE_MW
        m.lb[soc], m.ub[soc] = config.BESS_MIN_SOC, config.BESS_MAX_SOC
        m.ub[fd] = C

        # DAM / RTM lock handling
        if inp.dam_locked[i]:
            m.ub[sd] = max(0.0, inp.dam_sell_value[i])        # delivered <= locked
            m.lb[bd] = m.ub[bd] = max(0.0, inp.dam_buy_value[i])   # buys always clear
        else:
            m.ub[sd] = max(0.0, surplus_commit[i])
            m.ub[bd] = C
        if inp.rtm_locked[i]:
            m.ub[sr] = max(0.0, inp.rtm_sell_value[i])
            m.lb[br] = m.ub[br] = max(0.0, inp.rtm_buy_value[i])
        else:
            m.ub[sr] = max(0.0, surplus_commit[i])
            m.ub[br] = C

        # ---------------- objective (minimise -profit) ----------------
        m.c[fd] = -tau * dt
        m.c[sd] = -inp.dam_price[i] * dt
        m.c[sr] = -inp.rtm_price[i] * dt
        m.c[bd] = +inp.dam_price[i] * dt
        m.c[br] = +inp.rtm_price[i] * dt
        wear = config.BESS_WEAR_COST_RS_PER_MWH
        if config.WEAR_ON_CHARGE_LEG:
            m.c[ch] += 0.5 * wear * dt
            m.c[ds] += 0.5 * wear * dt
        else:
            m.c[ds] += wear * dt

        # ---------------- constraints ---------------------------------
        # (a) generation balance (curtailment implicit in the slack)
        m.add_ub({fg: 1.0, ch: 1.0, sd: 1.0, sr: 1.0}, float(inp.gen_central[i]))

        # (b) FDRE delivery definition.  ``waste`` is purchased or discharged
        #     energy that cannot be delivered because the locked FDRE schedule
        #     caps delivery; it is paid for but earns nothing, exactly as in the
        #     execution simulator.
        waste = m.add_col(f"fdre_waste_{i}", 0.0, np.inf, cost=0.0)
        m.add_eq({fd: 1.0, waste: 1.0, fg: -1.0, ds: -1.0, bd: -1.0, br: -1.0}, 0.0)

        # (c) FDRE lock: delivered + shortfall bands = locked quantity
        if inp.fdre_locked[i]:
            sched = float(max(0.0, inp.fdre_value[i]))
            if sched > config.EPS:
                widths, rates = dsm.piecewise_breakpoints(sched)
                cols = []
                for k, (w, r) in enumerate(zip(widths, rates)):
                    col = m.add_col(f"fdre_band{k}_{i}", 0.0, w, cost=r * tau * dt)
                    cols.append(col)
                book["band_cols"]["fdre"][i] = cols
                coeffs = {fd: 1.0}
                for col in cols:
                    coeffs[col] = 1.0
                m.add_eq(coeffs, sched)
            else:
                m.ub[fd] = 0.0
        # (c') revisable block: delivery is the plan, capped by the contract
        #      (already imposed by ub[fd] = C)

        # (d) locked market sells: delivered + shortfall bands = locked quantity
        for stream, locked, value, col_q, price in (
            ("dam", inp.dam_locked[i], inp.dam_sell_value[i], sd, inp.dam_price[i]),
            ("rtm", inp.rtm_locked[i], inp.rtm_sell_value[i], sr, inp.rtm_price[i]),
        ):
            if locked and float(value) > config.EPS:
                sched = float(value)
                widths, rates = dsm.piecewise_breakpoints(sched)
                cols = []
                for k, (w, r) in enumerate(zip(widths, rates)):
                    col = m.add_col(f"{stream}sell_band{k}_{i}", 0.0, w, cost=r * price * dt)
                    cols.append(col)
                book["band_cols"][stream][i] = cols
                coeffs = {col_q: 1.0}
                for col in cols:
                    coeffs[col] = 1.0
                m.add_eq(coeffs, sched)

        # (e)/(f)/(g) one direction per block + surplus-only selling
        can_sell = (m.ub[sd] > config.EPS) or (m.ub[sr] > config.EPS)
        if can_sell and surplus[i] > config.EPS:
            u = m.add_col(f"u_{i}", 0.0, 1.0, integer=True)
            book["binary_cols"][i] = u
            # sells only in a selling block, and only out of surplus
            m.add_ub({sd: 1.0, sr: 1.0, u: -float(max(m.ub[sd] + m.ub[sr], surplus[i]))}, 0.0)
            # no buying in a selling block
            m.add_ub({bd: 1.0, br: 1.0, u: float(C)}, float(C))
            if config.STRICT_SURPLUS_NETTING:
                # charging competes with sales for the same surplus energy
                big = config.BESS_MAX_CHARGE_MW
                m.add_ub({sd: 1.0, sr: 1.0, ch: 1.0, u: big},
                         float(surplus[i]) + big)
        else:
            # no surplus -> nothing can be sold in this block
            m.ub[sd] = 0.0
            m.ub[sr] = 0.0
            if inp.dam_locked[i] and inp.dam_sell_value[i] > config.EPS:
                m.ub[sd] = 0.0      # locked sale cannot be delivered -> full DSM shortfall
            if inp.rtm_locked[i] and inp.rtm_sell_value[i] > config.EPS:
                m.ub[sr] = 0.0

        # (h) no-overbuy headroom (a RISK constraint, not a physical one):
        #     purchases plus discharge must fit under the contract once the
        #     generation that is ASSUMED to arrive has been delivered.  Energy
        #     diverted to the battery frees the same amount of headroom, hence
        #     the -ch term.  With gen_headroom = gen_central this reduces to the
        #     deterministic headroom; Model C raises the assumed generation to a
        #     price-dependent newsvendor quantile so that purchases are not
        #     wasted when generation over-performs.
        gen_hr = min(float(inp.gen_headroom[i]), C)
        over = m.add_col(f"overbuy_{i}", 0.0, np.inf,
                         cost=config.OVERBUY_PENALTY_RS_MWH * dt)
        # NOTE: discharge is deliberately NOT in this row.  The row is a risk
        # bound on what the epoch COMMITS to buy; discharge is a physical
        # decision taken at execution and is already limited by fd <= C, which
        # is what actually makes discharge and purchases compete for the
        # contract headroom.  Including it here would price stored energy
        # against the over-commitment penalty and make the marginal value of
        # the battery meaningless.
        m.add_ub({bd: 1.0, br: 1.0, ch: -1.0, over: -1.0},
                 max(0.0, C - gen_hr))

        # (i) SoC recursion
        coeffs = {soc: 1.0, ch: -eta * dt / Q, ds: dt / (eta * Q)}
        if i == 0:
            row = m.add_eq(coeffs, float(inp.soc0))
        else:
            coeffs[m.idx(i - 1, V_SOC)] = -1.0
            row = m.add_eq(coeffs, 0.0)
        book["soc_rows"].append(row)

        # (j) optional simultaneous charge/discharge exclusivity
        if inp.enforce_bess_binaries:
            v = m.add_col(f"v_{i}", 0.0, 1.0, integer=True)
            m.add_ub({ch: 1.0, v: -config.BESS_MAX_CHARGE_MW}, 0.0)
            m.add_ub({ds: 1.0, v: config.BESS_MAX_DISCHARGE_MW}, config.BESS_MAX_DISCHARGE_MW)

        # (j2) peak-block schedule floor while the monthly obligation binds
        if (inp.peak_binding and inp.peak_flag[i]
                and config.PEAK_SCHEDULE_FLOOR_RATIO > 0):
            floor = config.PEAK_SCHEDULE_FLOOR_RATIO * C
            scol = m.add_col(f"peak_sched_short_{i}", 0.0, floor,
                             cost=config.PEAK_SCHEDULE_PRICE_RS_MWH * dt)
            m.add_ub({fd: -1.0, scol: -1.0}, -floor)

        # (k) Model C soft SoC reserve floor
        if inp.soc_reserve_floor is not None and inp.soc_reserve_floor[i] > 0:
            dcol = m.add_col(f"soc_def_{i}", 0.0, 1.0,
                             cost=config.RESERVE_SOC_PENALTY_RS_MWH * Q)
            m.add_ub({soc: -1.0, dcol: -1.0}, -float(inp.soc_reserve_floor[i]))

        # (l) end-of-day SoC target (soft)
        if inp.last_block_of_day[i] and config.END_OF_DAY_SOC_TARGET > 0:
            dcol = m.add_col(f"eod_def_{i}", 0.0, 1.0,
                             cost=config.END_OF_DAY_SOC_PENALTY_RS_MWH * Q)
            book["eod_cols"].append(dcol)
            m.add_ub({soc: -1.0, dcol: -1.0}, -float(config.END_OF_DAY_SOC_TARGET))

    # (m) monthly peak-supply obligation, pro-rated onto this horizon.
    #     The obligation is counted on the CONSERVATIVE delivery of each peak
    #     block - purchases and discharge in full, but generation only up to the
    #     low quantile of gen_peak_safe - so that meeting the obligation in the
    #     plan means meeting it in realisation.  Whatever the conservative
    #     generation cannot cover has to be bought, and purchases clear in full.
    if inp.peak_target_mwh > config.EPS:
        pcol = m.add_col("peak_short", 0.0, np.inf,
                         cost=config.PEAK_SHORTFALL_PRICE_RS_MWH)
        book["peak_col"] = pcol
        coeffs = {pcol: -1.0}
        for i in range(T):
            if not inp.peak_flag[i]:
                continue
            # pk is the peak energy the block can be RELIED ON to deliver.
            # Delivery is min(schedule, generation + purchases + discharge),
            # so the reliable part replaces generation with its conservative
            # estimate while purchases (which clear in full) and discharge
            # count fully:
            #     pk <= gen_peak_safe + dam_buy + rtm_buy + discharge
            #     pk <= fdre delivery planned for the block
            # The obligation is then met by buying, not by hoping that the
            # forecast generation turns up.  Note that pk is NOT tied to the
            # generation commitment: capping the committed generation would
            # lower the schedule and therefore lower delivery, which is the
            # opposite of what the obligation needs.
            safe = float(max(0.0, min(inp.gen_peak_safe[i], C)))
            pk = m.add_col(f"peak_safe_{i}", 0.0, C)
            m.add_ub({pk: 1.0, m.idx(i, V_BD): -1.0, m.idx(i, V_BR): -1.0,
                      m.idx(i, V_DS): -1.0}, safe)
            m.add_ub({pk: 1.0, m.idx(i, V_FD): -1.0}, 0.0)
            coeffs[pk] = -dt
        m.add_ub(coeffs, -float(inp.peak_target_mwh))

    # (n) terminal value of stored energy
    terminal_rs_per_soc = inp.terminal_soc_value_rs_mwh * Q
    m.c[m.idx(T - 1, V_SOC)] += -terminal_rs_per_soc

    return m, book


def solve_epoch(inp: EpochInput, want_water_value: bool = True) -> EpochSolution:
    """Solve one decision epoch with HiGHS and return the planned trajectory."""
    import time
    t_start = time.perf_counter()
    m, book = build_model(inp)
    A_ub, b_ub, A_eq, b_eq = m.matrices()
    n_bin = int(m.integrality.sum())

    if n_bin:
        cons = []
        if A_ub.shape[0]:
            cons.append(LinearConstraint(A_ub, -np.inf, b_ub))
        if A_eq.shape[0]:
            cons.append(LinearConstraint(A_eq, b_eq, b_eq))
        res = milp(c=m.c, constraints=cons, integrality=m.integrality,
                   bounds=Bounds(m.lb, m.ub),
                   options={"time_limit": config.SOLVER_TIME_LIMIT_S,
                            "mip_rel_gap": config.SOLVER_MIP_REL_GAP,
                            "presolve": True})
        ok = res.status == 0 and res.x is not None
        x = res.x if ok else None
        status = {0: "optimal", 1: "iteration/time limit", 2: "infeasible",
                  3: "unbounded"}.get(res.status, f"status {res.status}")
        obj = float(res.fun) if ok else np.nan
    else:
        res = linprog(c=m.c, A_ub=A_ub if A_ub.shape[0] else None,
                      b_ub=b_ub if A_ub.shape[0] else None,
                      A_eq=A_eq if A_eq.shape[0] else None,
                      b_eq=b_eq if A_eq.shape[0] else None,
                      bounds=np.column_stack([m.lb, m.ub]), method="highs")
        ok = res.status == 0
        x = res.x if ok else None
        status = res.message.split(".")[0].lower() if not ok else "optimal"
        obj = float(res.fun) if ok else np.nan

    if not ok:
        log.error("epoch t0=%d did not solve: %s", inp.t0, status)
        return EpochSolution(status=status, objective=np.nan,
                             solve_time_s=time.perf_counter() - t_start, n_binaries=n_bin)

    T = inp.T
    xb = x[: N_BLOCK_VARS * T].reshape(T, N_BLOCK_VARS)
    sol = {name: xb[:, k].copy() for k, name in enumerate(VAR_NAMES)}
    sol["curtailed"] = np.maximum(
        0.0, inp.gen_central - sol["fg"] - sol["ch"] - sol["sd"] - sol["sr"])

    # planned FDRE schedule: the locked value where locked, else the plan
    sched = np.where(inp.fdre_locked, inp.fdre_value, sol["fd"])

    peak_short = float(x[book["peak_col"]]) if book["peak_col"] is not None else 0.0

    # ---- marginal value of stored energy at t0 (water value) ----------
    water = 0.0
    if want_water_value:
        water = _water_value(m, book, x, inp, n_bin)

    return EpochSolution(status="optimal", objective=-obj, x=sol,
                         fdre_schedule=sched, soc=sol["soc"],
                         water_value_rs_mwh=water, peak_shortfall_mwh=peak_short,
                         solve_time_s=time.perf_counter() - t_start, n_binaries=n_bin)


def _water_value(m: _Model, book: dict, x: np.ndarray, inp: EpochInput, n_bin: int) -> float:
    """
    Marginal value of stored energy at the start of the horizon, in Rs per MWh
    of SoC.  Computed by finite difference: the epoch is re-solved with the
    opening SoC moved by WATER_VALUE_PROBE_MWH, with any binaries pinned at the
    values the MILP chose, and the change in optimal profit is divided by the
    probe size.

    A finite difference is preferred to the LP dual here because the epoch
    problem is highly degenerate (many blocks have identical prices and the
    soft constraints can be active at several bases), and a degenerate dual can
    return any value inside a wide subdifferential, while the finite difference
    always returns a usable average slope.  The two agree to within numerical
    tolerance on non-degenerate epochs - tests/test_water_value.py checks this.
    """
    probe = config.WATER_VALUE_PROBE_MWH / config.BESS_CAPACITY_MWH
    soc0 = float(inp.soc0)
    # Probe DOWNWARD by default: "what is the last stored MWh worth" is exactly
    # the question the execution stage has to answer, and a downward probe can
    # never run into the SoC ceiling.  An upward probe is unreliable near a full
    # pack: adding energy to a battery that is already at its limit forces a
    # discharge the plan did not want, so the measured slope turns negative for
    # a reason that has nothing to do with the value of stored energy.  Only
    # when the pack is too empty to give a MWh back is the probe reversed.
    down = soc0 - probe >= config.BESS_MIN_SOC - 1e-12
    delta = -probe if down else probe
    if soc0 + delta > config.BESS_MAX_SOC + 1e-12:
        return 0.0

    lb, ub = m.lb.copy(), m.ub.copy()
    if n_bin:
        for j in np.flatnonzero(m.integrality):
            lb[j] = ub[j] = float(np.round(x[j]))
    A_ub, b_ub, A_eq, b_eq = m.matrices()
    base = float(m.c @ x)
    if n_bin:
        # re-solve the base with the binaries pinned, so the MIP optimality gap
        # cannot show up as a spurious slope
        res0 = linprog(c=m.c, A_ub=A_ub if A_ub.shape[0] else None,
                       b_ub=b_ub if A_ub.shape[0] else None,
                       A_eq=A_eq if A_eq.shape[0] else None,
                       b_eq=b_eq if A_eq.shape[0] else None,
                       bounds=np.column_stack([lb, ub]), method="highs")
        if res0.status == 0:
            base = float(res0.fun)

    row = book["soc_rows"][0]
    b_eq = b_eq.copy()
    b_eq[row] += delta
    res = linprog(c=m.c, A_ub=A_ub if A_ub.shape[0] else None,
                  b_ub=b_ub if A_ub.shape[0] else None,
                  A_eq=A_eq if A_eq.shape[0] else None,
                  b_eq=b_eq if A_eq.shape[0] else None,
                  bounds=np.column_stack([lb, ub]), method="highs")
    if res.status != 0:
        return 0.0
    # objective is -profit, so d(profit) = -(res.fun - base)
    d_profit = -(float(res.fun) - base)
    return float(d_profit / (delta * config.BESS_CAPACITY_MWH))
