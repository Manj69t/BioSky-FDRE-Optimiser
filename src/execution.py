"""
Stage D - physical execution of one block.

At execution time the actual generation of the block and the actual RTM price
of the block are revealed.  The locked quantities cannot change:

*   DAM and RTM purchases clear in full and are a sunk cost;
*   the FDRE schedule and the locked market sell quantities are what the plant
    is settled against - under-delivery is a DSM deviation, never a silent
    rewrite of the schedule;
*   the battery and curtailment are NOT market commitments, so they are decided
    here, with the actual generation known.

The dispatch decision is a small linear programme.  Its objective is the
realised block margin plus the value of the change in stored energy, priced at
the water value ``lambda`` (Rs per MWh of SoC) that the rolling optimiser
produced at the start of the block from information available then:

    max  tariff * fdre  +  p_dam * dam_sell + p_rtm * rtm_sell
         - DSM(FDRE) - DSM(DAM sell) - DSM(RTM sell)
         - wear * discharge
         + lambda * ( eta * charge * dt - discharge * dt / eta )

Charge/discharge exclusivity is handled exactly by solving the charge-only and
the discharge-only problem and keeping the better one, so no binary is needed.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linprog

import config
from src import battery, dsm


@dataclass
class BlockResult:
    fg: float = 0.0            # generation -> FDRE
    ch: float = 0.0            # generation -> BESS
    ds: float = 0.0            # BESS -> FDRE
    sd: float = 0.0            # DAM sell delivered
    sr: float = 0.0            # RTM sell delivered
    bd: float = 0.0            # DAM buy (cleared in full)
    br: float = 0.0            # RTM buy (cleared in full)
    curtailed: float = 0.0
    fdre_delivered: float = 0.0
    soc: float = 0.0
    fdre_shortfall: float = 0.0
    market_deviation: float = 0.0
    dsm_fdre_rs: float = 0.0
    dsm_dam_rs: float = 0.0
    dsm_rtm_rs: float = 0.0
    wear_rs: float = 0.0
    fdre_revenue_rs: float = 0.0
    dam_sell_rs: float = 0.0
    rtm_sell_rs: float = 0.0
    dam_buy_rs: float = 0.0
    rtm_buy_rs: float = 0.0
    net_revenue_rs: float = 0.0


@dataclass
class LockedBlock:
    """The quantities that were locked before this block ran."""
    fdre: float
    dam_sell: float
    dam_buy: float
    rtm_sell: float
    rtm_buy: float


def _settle(res: BlockResult, locked: LockedBlock, p_dam: float, p_rtm: float) -> BlockResult:
    """Fill in the money columns of an executed block."""
    dt = config.DT_HOURS
    res.fdre_shortfall = max(0.0, locked.fdre - res.fdre_delivered)
    res.market_deviation = max(0.0, locked.dam_sell - res.sd) + max(0.0, locked.rtm_sell - res.sr)
    res.dsm_fdre_rs = dsm.penalty_rs(locked.fdre * dt, res.fdre_delivered * dt,
                                     config.FDRE_TARIFF_RS_MWH)
    res.dsm_dam_rs = dsm.penalty_rs(locked.dam_sell * dt, res.sd * dt, p_dam)
    res.dsm_rtm_rs = dsm.penalty_rs(locked.rtm_sell * dt, res.sr * dt, p_rtm)
    res.wear_rs = float(battery.wear_cost_rs(res.ch * dt, res.ds * dt))
    res.fdre_revenue_rs = config.FDRE_TARIFF_RS_MWH * res.fdre_delivered * dt
    res.dam_sell_rs = p_dam * res.sd * dt
    res.rtm_sell_rs = p_rtm * res.sr * dt
    res.dam_buy_rs = p_dam * res.bd * dt
    res.rtm_buy_rs = p_rtm * res.br * dt
    res.net_revenue_rs = (res.fdre_revenue_rs + res.dam_sell_rs + res.rtm_sell_rs
                          - res.dam_buy_rs - res.rtm_buy_rs
                          - res.dsm_fdre_rs - res.dsm_dam_rs - res.dsm_rtm_rs
                          - res.wear_rs)
    return res


def _dispatch_lp(gen: float, soc_prev: float, locked: LockedBlock,
                 p_dam: float, p_rtm: float, water_rs_mwh: float,
                 allow_charge: bool, allow_discharge: bool,
                 allow_sell: bool) -> tuple[float, np.ndarray] | None:
    """
    One branch of the execution LP.  Variables:
        0 fg, 1 ch, 2 ds, 3 sd, 4 sr, then the DSM shortfall bands
        (FDRE, DAM sell, RTM sell - three each, only where a schedule exists).

    ``allow_sell`` separates the two mutually exclusive uses of surplus energy
    under STRICT_SURPLUS_NETTING: either the block sells (and charging competes
    with the sale for the same surplus band) or it does not sell (and charging
    may draw on the whole of generation).  Solving both branches and keeping the
    better one enforces the rule exactly without a binary variable.

    Returns (profit, solution vector) or None when the branch is infeasible.
    """
    dt = config.DT_HOURS
    C = config.FDRE_CONTRACT_MW
    tau = config.FDRE_TARIFF_RS_MWH
    eta = config.BESS_EFFICIENCY
    Q = config.BESS_CAPACITY_MWH
    surplus = max(0.0, gen - C)
    fdre_cap = min(C, max(0.0, locked.fdre)) if config.FDRE_DELIVERY_CAPPED_BY_SCHEDULE else C
    buys = max(0.0, locked.dam_buy) + max(0.0, locked.rtm_buy)
    buys_used = min(buys, fdre_cap)          # energy bought beyond the cap is wasted
    room = max(0.0, fdre_cap - buys_used)    # room left for generation and discharge

    sell_allowed = allow_sell and buys <= config.EPS and surplus > config.EPS
    ub = [min(gen, C),
          battery.max_charge_mw(soc_prev) if allow_charge else 0.0,
          battery.max_discharge_mw(soc_prev) if allow_discharge else 0.0,
          min(max(0.0, locked.dam_sell), surplus) if sell_allowed else 0.0,
          min(max(0.0, locked.rtm_sell), surplus) if sell_allowed else 0.0]
    c = [-tau * dt, 0.0, 0.0, -p_dam * dt, -p_rtm * dt]
    wear = config.BESS_WEAR_COST_RS_PER_MWH
    if config.WEAR_ON_CHARGE_LEG:
        c[1] += 0.5 * wear * dt
        c[2] += 0.5 * wear * dt
    else:
        c[2] += wear * dt
    # value of the change in stored energy, at the water value of the epoch
    c[1] += -water_rs_mwh * eta * dt
    c[2] += +water_rs_mwh * dt / eta

    n_fixed = 5
    extra_ub: list[float] = []
    extra_c: list[float] = []
    rows_eq: list[tuple[dict[int, float], float]] = []

    def add_bands(sched: float, ref_price: float, delivered_cols: dict[int, float],
                  already_delivered: float) -> None:
        if sched <= config.EPS:
            return
        widths, rates = dsm.piecewise_breakpoints(sched)
        row = dict(delivered_cols)
        for w, r in zip(widths, rates):
            col = n_fixed + len(extra_ub)
            extra_ub.append(w)
            extra_c.append(r * ref_price * dt)
            row[col] = 1.0
        rows_eq.append((row, max(0.0, sched - already_delivered)))

    add_bands(max(0.0, locked.fdre), tau, {0: 1.0, 2: 1.0}, buys_used)
    add_bands(max(0.0, locked.dam_sell), p_dam, {3: 1.0}, 0.0)
    add_bands(max(0.0, locked.rtm_sell), p_rtm, {4: 1.0}, 0.0)

    n = n_fixed + len(extra_ub)
    ub = ub + extra_ub
    c = np.array(c + extra_c, dtype=float)
    lb = np.zeros(n)

    rows_ub: list[tuple[dict[int, float], float]] = []
    rows_ub.append(({0: 1.0, 1: 1.0, 3: 1.0, 4: 1.0}, gen))          # generation balance
    rows_ub.append(({0: 1.0, 2: 1.0}, room))                          # FDRE cap
    rows_ub.append(({3: 1.0, 4: 1.0}, surplus))                       # sell only surplus
    if config.STRICT_SURPLUS_NETTING and sell_allowed:
        rows_ub.append(({1: 1.0, 3: 1.0, 4: 1.0}, surplus))           # no double use
    rows_ub.append(({1: eta * dt / Q, 2: -dt / (eta * Q)}, config.BESS_MAX_SOC - soc_prev))
    rows_ub.append(({1: -eta * dt / Q, 2: dt / (eta * Q)}, soc_prev - config.BESS_MIN_SOC))

    def mat(rows):
        if not rows:
            return None, None
        A = np.zeros((len(rows), n))
        b = np.zeros(len(rows))
        for r, (coeffs, rhs) in enumerate(rows):
            b[r] = rhs
            for j, v in coeffs.items():
                A[r, j] = v
        return A, b

    Au, bu = mat(rows_ub)
    Ae, be = mat(rows_eq)
    res = linprog(c=c, A_ub=Au, b_ub=bu, A_eq=Ae, b_eq=be,
                  bounds=np.column_stack([lb, np.array(ub)]), method="highs")
    if res.status != 0:
        return None
    return -float(res.fun), res.x


def execute_block(gen: float, soc_prev: float, locked: LockedBlock,
                  p_dam: float, p_rtm: float, water_rs_mwh: float) -> BlockResult:
    """Optimised physical execution of one block (used by Models B and C)."""
    best = None
    surplus = max(0.0, gen - config.FDRE_CONTRACT_MW)
    sell_modes = (True, False) if (config.STRICT_SURPLUS_NETTING and surplus > config.EPS) else (True,)
    for allow_ch, allow_dis in ((True, False), (False, True)):
        for allow_sell in sell_modes:
            out = _dispatch_lp(gen, soc_prev, locked, p_dam, p_rtm, water_rs_mwh,
                               allow_ch, allow_dis, allow_sell)
            if out is None:
                continue
            if best is None or out[0] > best[0]:
                best = out
    if best is None:
        raise RuntimeError("execution LP infeasible - this should never happen")
    x = best[1]
    res = BlockResult(fg=float(x[0]), ch=float(x[1]), ds=float(x[2]),
                      sd=float(x[3]), sr=float(x[4]),
                      bd=max(0.0, locked.dam_buy), br=max(0.0, locked.rtm_buy))
    return _finish(res, gen, soc_prev, locked, p_dam, p_rtm)


def execute_block_greedy(gen: float, soc_prev: float, locked: LockedBlock,
                         p_dam: float, p_rtm: float) -> BlockResult:
    """
    Rule-based execution (Model A baseline): the battery discharges at the
    first shortfall and charges at the first surplus, with no valuation of
    stored energy.  Deliberately myopic - this is the benchmark the optimisers
    have to beat.
    """
    C = config.FDRE_CONTRACT_MW
    surplus = max(0.0, gen - C)
    buys = max(0.0, locked.dam_buy) + max(0.0, locked.rtm_buy)
    fdre_cap = min(C, max(0.0, locked.fdre)) if config.FDRE_DELIVERY_CAPPED_BY_SCHEDULE else C

    # 1. deliver locked market sales out of surplus first (they carry a penalty)
    sell_cap = surplus if buys <= config.EPS else 0.0
    sd = min(max(0.0, locked.dam_sell), sell_cap)
    sr = min(max(0.0, locked.rtm_sell), max(0.0, sell_cap - sd))
    # 2. generation to FDRE, up to the locked schedule
    fg = min(max(0.0, gen - sd - sr), max(0.0, fdre_cap - buys), C)
    # 3. shortfall -> discharge immediately
    shortfall = max(0.0, fdre_cap - buys - fg)
    ds = min(shortfall, battery.max_discharge_mw(soc_prev))
    # 4. anything still spare -> charge immediately
    spare = max(0.0, gen - sd - sr - fg)
    ch = min(spare, battery.max_charge_mw(soc_prev)) if ds <= config.EPS else 0.0
    if config.STRICT_SURPLUS_NETTING and (sd + sr) > config.EPS:
        ch = min(ch, max(0.0, surplus - sd - sr))
    res = BlockResult(fg=fg, ch=ch, ds=ds, sd=sd, sr=sr,
                      bd=max(0.0, locked.dam_buy), br=max(0.0, locked.rtm_buy))
    return _finish(res, gen, soc_prev, locked, p_dam, p_rtm)


def _finish(res: BlockResult, gen: float, soc_prev: float, locked: LockedBlock,
            p_dam: float, p_rtm: float) -> BlockResult:
    """Common tail: clip numerical dust, close the energy balance, settle."""
    for attr in ("fg", "ch", "ds", "sd", "sr", "bd", "br"):
        v = getattr(res, attr)
        setattr(res, attr, 0.0 if abs(v) < config.EPS else float(v))
    res.curtailed = max(0.0, gen - res.fg - res.ch - res.sd - res.sr)
    cap = (min(config.FDRE_CONTRACT_MW, max(0.0, locked.fdre))
           if config.FDRE_DELIVERY_CAPPED_BY_SCHEDULE else config.FDRE_CONTRACT_MW)
    res.fdre_delivered = min(res.fg + res.ds + res.bd + res.br, cap)
    res.soc = battery.soc_step(soc_prev, res.ch, res.ds)
    res.soc = float(np.clip(res.soc, config.BESS_MIN_SOC, config.BESS_MAX_SOC))
    return _settle(res, locked, p_dam, p_rtm)
