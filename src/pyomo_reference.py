"""
Independent Pyomo re-implementation of the epoch model, used as a cross-check.

The production engine assembles the epoch LP/MILP directly as sparse matrices
and solves it with HiGHS, because a rolling-horizon run solves the model about
2 900 times per strategy and the model-building time, not the solve time, is
what decides whether the month runs in two minutes or in an hour.  That speed
is bought by writing the matrix by hand, which is exactly the kind of code that
can harbour a silent indexing error.

This module therefore states the SAME formulation again in Pyomo - declaratively,
constraint by constraint, in the notation of the write-up - and solves it with
the same HiGHS build.  ``cross_check`` solves one epoch both ways and reports
the difference in the optimal objective.  Agreement to solver tolerance is
evidence that the fast assembler implements the formulation that is documented.

Pyomo is an optional dependency: if it is not installed the cross-check is
skipped rather than failing the run.
"""
from __future__ import annotations

import logging

import numpy as np

import config
from src import dsm
from src.optimisation import EpochInput, solve_epoch

log = logging.getLogger(__name__)


def available() -> bool:
    try:
        import pyomo.environ  # noqa: F401
        return True
    except Exception:
        return False


def build_pyomo_model(inp: EpochInput):
    """The epoch model written out in Pyomo."""
    import pyomo.environ as pyo

    T = inp.T
    dt = config.DT_HOURS
    C = config.FDRE_CONTRACT_MW
    tau = config.FDRE_TARIFF_RS_MWH
    eta = config.BESS_EFFICIENCY
    Q = config.BESS_CAPACITY_MWH
    wear = config.BESS_WEAR_COST_RS_PER_MWH
    surplus = np.maximum(0.0, inp.gen_central - C)
    surplus_sell = np.maximum(0.0, inp.gen_sell - C)

    m = pyo.ConcreteModel("epoch")
    m.H = pyo.RangeSet(0, T - 1)
    m.BAND = pyo.RangeSet(0, len(config.DSM_SLAB_PENALTY_PCT) - 1)

    # ---- decision variables -----------------------------------------
    m.fg = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.ch = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.ds = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.sd = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.sr = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.bd = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.br = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.fd = pyo.Var(m.H, bounds=(0.0, C))
    m.waste = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.over = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.soc = pyo.Var(m.H, bounds=(config.BESS_MIN_SOC, config.BESS_MAX_SOC))
    m.u = pyo.Var(m.H, domain=pyo.Binary)
    m.sf = pyo.Var(m.H, m.BAND, domain=pyo.NonNegativeReals)   # FDRE DSM bands
    m.sdam = pyo.Var(m.H, m.BAND, domain=pyo.NonNegativeReals)
    m.srtm = pyo.Var(m.H, m.BAND, domain=pyo.NonNegativeReals)
    m.pk = pyo.Var(m.H, bounds=(0.0, C))
    m.pksched = pyo.Var(m.H, domain=pyo.NonNegativeReals)
    m.eod = pyo.Var(m.H, bounds=(0.0, 1.0))
    m.res = pyo.Var(m.H, bounds=(0.0, 1.0))
    m.peak_short = pyo.Var(domain=pyo.NonNegativeReals)

    # ---- bounds that depend on the information set -------------------
    for i in m.H:
        m.fg[i].setub(max(0.0, min(inp.gen_commit[i], C)))
        m.ch[i].setub(min(config.BESS_MAX_CHARGE_MW, max(0.0, inp.gen_central[i])))
        m.ds[i].setub(config.BESS_MAX_DISCHARGE_MW)
        if inp.dam_locked[i]:
            m.sd[i].setub(max(0.0, inp.dam_sell_value[i]))
            m.bd[i].fix(max(0.0, inp.dam_buy_value[i]))
        else:
            m.sd[i].setub(max(0.0, surplus_sell[i]))
            m.bd[i].setub(C)
        if inp.rtm_locked[i]:
            m.sr[i].setub(max(0.0, inp.rtm_sell_value[i]))
            m.br[i].fix(max(0.0, inp.rtm_buy_value[i]))
        else:
            m.sr[i].setub(max(0.0, surplus_sell[i]))
            m.br[i].setub(C)
        if surplus[i] <= config.EPS:
            m.sd[i].setub(0.0)
            m.sr[i].setub(0.0)
            m.u[i].fix(0)
        for k in m.BAND:
            w_f, _ = dsm.piecewise_breakpoints(float(max(0.0, inp.fdre_value[i])))
            m.sf[i, k].setub(w_f[k] if inp.fdre_locked[i] else 0.0)
            w_d, _ = dsm.piecewise_breakpoints(float(max(0.0, inp.dam_sell_value[i])))
            m.sdam[i, k].setub(w_d[k] if inp.dam_locked[i] else 0.0)
            w_r, _ = dsm.piecewise_breakpoints(float(max(0.0, inp.rtm_sell_value[i])))
            m.srtm[i, k].setub(w_r[k] if inp.rtm_locked[i] else 0.0)
        if not (inp.peak_binding and inp.peak_flag[i]):
            m.pk[i].fix(0.0)
            m.pksched[i].fix(0.0)
        else:
            m.pksched[i].setub(config.PEAK_SCHEDULE_FLOOR_RATIO * C)
        if not inp.last_block_of_day[i]:
            m.eod[i].fix(0.0)
        if inp.soc_reserve_floor is None or inp.soc_reserve_floor[i] <= 0:
            m.res[i].fix(0.0)
        if inp.fdre_locked[i] and float(inp.fdre_value[i]) <= config.EPS:
            m.fd[i].setub(0.0)
        if inp.peak_target_mwh <= config.EPS:
            m.peak_short.fix(0.0)

    # ---- constraints -------------------------------------------------
    m.gen_balance = pyo.Constraint(m.H, rule=lambda m, i:
        m.fg[i] + m.ch[i] + m.sd[i] + m.sr[i] <= float(inp.gen_central[i]))
    m.fdre_def = pyo.Constraint(m.H, rule=lambda m, i:
        m.fd[i] + m.waste[i] == m.fg[i] + m.ds[i] + m.bd[i] + m.br[i])

    def fdre_lock(m, i):
        if inp.fdre_locked[i] and float(inp.fdre_value[i]) > config.EPS:
            return m.fd[i] + sum(m.sf[i, k] for k in m.BAND) == float(inp.fdre_value[i])
        return pyo.Constraint.Skip
    m.fdre_lock = pyo.Constraint(m.H, rule=fdre_lock)

    def dam_lock(m, i):
        if inp.dam_locked[i] and float(inp.dam_sell_value[i]) > config.EPS:
            return m.sd[i] + sum(m.sdam[i, k] for k in m.BAND) == float(inp.dam_sell_value[i])
        return pyo.Constraint.Skip
    m.dam_lock = pyo.Constraint(m.H, rule=dam_lock)

    def rtm_lock(m, i):
        if inp.rtm_locked[i] and float(inp.rtm_sell_value[i]) > config.EPS:
            return m.sr[i] + sum(m.srtm[i, k] for k in m.BAND) == float(inp.rtm_sell_value[i])
        return pyo.Constraint.Skip
    m.rtm_lock = pyo.Constraint(m.H, rule=rtm_lock)

    def sell_only_in_sell_block(m, i):
        cap = max(m.sd[i].ub or 0.0, 0.0) + max(m.sr[i].ub or 0.0, 0.0)
        if cap <= config.EPS or surplus[i] <= config.EPS:
            return pyo.Constraint.Skip
        return m.sd[i] + m.sr[i] <= max(cap, float(surplus[i])) * m.u[i]
    m.sell_block = pyo.Constraint(m.H, rule=sell_only_in_sell_block)

    def one_direction(m, i):
        if surplus[i] <= config.EPS:
            return pyo.Constraint.Skip
        return m.bd[i] + m.br[i] <= C * (1 - m.u[i])
    m.one_direction = pyo.Constraint(m.H, rule=one_direction)

    def netting(m, i):
        if not config.STRICT_SURPLUS_NETTING or surplus[i] <= config.EPS:
            return pyo.Constraint.Skip
        big = config.BESS_MAX_CHARGE_MW
        return m.sd[i] + m.sr[i] + m.ch[i] <= float(surplus[i]) + big * (1 - m.u[i])
    m.netting = pyo.Constraint(m.H, rule=netting)

    m.no_overbuy = pyo.Constraint(m.H, rule=lambda m, i:
        m.bd[i] + m.br[i] - m.ch[i] - m.over[i]
        <= max(0.0, C - min(float(inp.gen_headroom[i]), C)))

    def soc_rule(m, i):
        prev = float(inp.soc0) if i == 0 else m.soc[i - 1]
        return m.soc[i] == prev + (eta * m.ch[i] * dt - m.ds[i] * dt / eta) / Q
    m.soc_balance = pyo.Constraint(m.H, rule=soc_rule)

    def peak_safe_rule(m, i):
        if not (inp.peak_binding and inp.peak_flag[i]):
            return pyo.Constraint.Skip
        return m.pk[i] <= float(max(0.0, min(inp.gen_peak_safe[i], C))) \
            + m.bd[i] + m.br[i] + m.ds[i]
    m.peak_safe = pyo.Constraint(m.H, rule=peak_safe_rule)

    def peak_le_fd(m, i):
        if not (inp.peak_binding and inp.peak_flag[i]):
            return pyo.Constraint.Skip
        return m.pk[i] <= m.fd[i]
    m.peak_le_fd = pyo.Constraint(m.H, rule=peak_le_fd)

    def peak_floor(m, i):
        if not (inp.peak_binding and inp.peak_flag[i]
                and config.PEAK_SCHEDULE_FLOOR_RATIO > 0):
            return pyo.Constraint.Skip
        return m.fd[i] + m.pksched[i] >= config.PEAK_SCHEDULE_FLOOR_RATIO * C
    m.peak_floor = pyo.Constraint(m.H, rule=peak_floor)

    if inp.peak_target_mwh > config.EPS:
        m.peak_obligation = pyo.Constraint(expr=
            sum(m.pk[i] * dt for i in m.H if inp.peak_flag[i]) + m.peak_short
            >= float(inp.peak_target_mwh))

    def eod_rule(m, i):
        if not inp.last_block_of_day[i] or config.END_OF_DAY_SOC_TARGET <= 0:
            return pyo.Constraint.Skip
        return m.soc[i] + m.eod[i] >= config.END_OF_DAY_SOC_TARGET
    m.eod_target = pyo.Constraint(m.H, rule=eod_rule)

    def res_rule(m, i):
        if inp.soc_reserve_floor is None or inp.soc_reserve_floor[i] <= 0:
            return pyo.Constraint.Skip
        return m.soc[i] + m.res[i] >= float(inp.soc_reserve_floor[i])
    m.soc_reserve = pyo.Constraint(m.H, rule=res_rule)

    # ---- objective ---------------------------------------------------
    rates = [p / 100.0 for p in config.DSM_SLAB_PENALTY_PCT]

    def profit(m):
        revenue = sum(tau * m.fd[i] * dt
                      + float(inp.dam_price[i]) * m.sd[i] * dt
                      + float(inp.rtm_price[i]) * m.sr[i] * dt
                      - float(inp.dam_price[i]) * m.bd[i] * dt
                      - float(inp.rtm_price[i]) * m.br[i] * dt
                      for i in m.H)
        if config.WEAR_ON_CHARGE_LEG:
            cost_wear = sum(0.5 * wear * (m.ch[i] + m.ds[i]) * dt for i in m.H)
        else:
            cost_wear = sum(wear * m.ds[i] * dt for i in m.H)
        pen = sum(rates[k] * tau * m.sf[i, k] * dt
                  + rates[k] * float(inp.dam_price[i]) * m.sdam[i, k] * dt
                  + rates[k] * float(inp.rtm_price[i]) * m.srtm[i, k] * dt
                  for i in m.H for k in m.BAND)
        soft = (config.PEAK_SHORTFALL_PRICE_RS_MWH * m.peak_short
                + sum(config.PEAK_SCHEDULE_PRICE_RS_MWH * m.pksched[i] * dt for i in m.H)
                + sum(config.END_OF_DAY_SOC_PENALTY_RS_MWH * Q * m.eod[i] for i in m.H)
                + sum(config.RESERVE_SOC_PENALTY_RS_MWH * Q * m.res[i] for i in m.H)
                + sum(config.OVERBUY_PENALTY_RS_MWH * m.over[i] * dt for i in m.H))
        terminal = inp.terminal_soc_value_rs_mwh * Q * m.soc[T - 1]
        return revenue - cost_wear - pen - soft + terminal
    m.obj = pyo.Objective(rule=profit, sense=pyo.maximize)
    return m


def solve_pyomo(inp: EpochInput) -> float:
    """Solve the Pyomo version with HiGHS and return the optimal profit."""
    import pyomo.environ as pyo
    m = build_pyomo_model(inp)
    for name in ("appsi_highs", "highs"):
        try:
            solver = pyo.SolverFactory(name)
            if solver is not None and solver.available(exception_flag=False):
                res = solver.solve(m)
                ok = str(res.solver.termination_condition).lower() in ("optimal", "feasible")
                if not ok:
                    raise RuntimeError(f"pyomo/{name}: {res.solver.termination_condition}")
                return float(pyo.value(m.obj))
        except Exception as exc:                       # pragma: no cover
            log.debug("pyomo solver %s unavailable: %s", name, exc)
    raise RuntimeError("no HiGHS interface available to Pyomo")


def cross_check(inp: EpochInput) -> dict:
    """Solve one epoch with both engines and compare."""
    fast = solve_epoch(inp, want_water_value=False)
    slow = solve_pyomo(inp)
    gap = abs(fast.objective - slow)
    scale = max(1.0, abs(slow))
    return {"fast_objective": fast.objective, "pyomo_objective": slow,
            "absolute_gap": gap, "relative_gap": gap / scale,
            "fast_status": fast.status}
