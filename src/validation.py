"""
Independent output validation.

Nothing in this module imports the optimiser.  It reads the CSV files that were
written out - the day-ahead schedules, the revision log and the actual
execution file - rebuilds the locked schedules from the day-ahead files plus the
revision log, and re-derives every obligation, the DSM penalty and the revenue
from first principles.  A bug in the optimiser's own constraints therefore
cannot hide a violation: the two implementations would have to be wrong in the
same way.

Each check reports the number of blocks examined, the number of violations and
the worst absolute error, so a check that passes with a 1e-9 residual is
visibly different from one that passes because it examined nothing.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

import config
from src import dsm

log = logging.getLogger(__name__)

TOL = 1e-3          # MW / MWh; the written CSVs are rounded to 4 decimals, so a
                    # block identity can carry up to ~2.5e-4 MW of rounding dust
MONEY_TOL = 1.0     # Rs


@dataclass
class Check:
    rule: str
    blocks_checked: int
    violations: int
    max_error: float
    detail: str = ""

    @property
    def status(self) -> str:
        return "PASS" if self.violations == 0 else "FAIL"


@dataclass
class ValidationReport:
    checks: list[Check] = field(default_factory=list)

    def add(self, *args, **kwargs) -> None:
        self.checks.append(Check(*args, **kwargs))

    @property
    def total_violations(self) -> int:
        return int(sum(c.violations for c in self.checks))

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame([{
            "rule": c.rule, "blocks_checked": c.blocks_checked,
            "violations": c.violations, "max_error": c.max_error,
            "status": c.status, "detail": c.detail} for c in self.checks])


# ----------------------------------------------------------------------
# schedule reconstruction
# ----------------------------------------------------------------------
def reconstruct_locked_schedule(day_ahead: dict[int, pd.DataFrame],
                                revisions: pd.DataFrame, n_blocks: int) -> pd.DataFrame:
    """
    Replay the day-ahead files and then the revision log, in decision order, to
    recover the schedule each block was finally settled against.  If this does
    not match the schedule the execution simulator used, either the revision log
    is incomplete or a locked quantity was changed without being logged.
    """
    cols = ["fdre", "dam_sell", "dam_buy", "rtm_sell", "rtm_buy"]
    out = pd.DataFrame(0.0, index=np.arange(n_blocks), columns=cols)
    for day in sorted(day_ahead):
        frame = day_ahead[day]
        lo = day * config.BLOCKS_PER_DAY
        idx = lo + frame["block"].to_numpy() - 1
        out.loc[idx, "fdre"] = frame["fdre_schedule"].to_numpy()
        out.loc[idx, "dam_sell"] = frame["dam_sell"].to_numpy()
        out.loc[idx, "dam_buy"] = frame["dam_buy"].to_numpy()
        out.loc[idx, "rtm_sell"] = frame["rtm_sell"].to_numpy()
        out.loc[idx, "rtm_buy"] = frame["rtm_buy"].to_numpy()
    item_to_col = {"FDRE": "fdre", "RTM sell": "rtm_sell", "RTM buy": "rtm_buy",
                   "DAM sell": "dam_sell", "DAM buy": "dam_buy"}
    if len(revisions):
        rev = revisions.sort_values(["decision_block", "target_block"], kind="stable")
        for r in rev.itertuples(index=False):
            col = item_to_col.get(r.item)
            if col is None:
                continue
            out.at[int(r.target_block), col] = float(r.new_quantity)
    return out


# ----------------------------------------------------------------------
def validate(execution: pd.DataFrame, day_ahead: dict[int, pd.DataFrame],
             revisions: pd.DataFrame, market: pd.DataFrame,
             final_schedule: pd.DataFrame | None = None) -> ValidationReport:
    """
    Run every rule check.  ``market`` must carry the columns
    g, date, block, peak_flag, gen_act, dam_act, rtm_act.
    """
    rep = ValidationReport()
    C = config.FDRE_CONTRACT_MW
    dt = config.DT_HOURS
    eta = config.BESS_EFFICIENCY
    Q = config.BESS_CAPACITY_MWH
    n = len(execution)

    e = execution.reset_index(drop=True)
    mk = market.reset_index(drop=True)

    # ---- 0. schema and index integrity -------------------------------
    from src.simulator import DA_COLUMNS, EXEC_COLUMNS
    rep.add("Output 3 schema (exact columns, exact order)", 1,
            0 if list(e.columns) == EXEC_COLUMNS else 1, 0.0,
            "" if list(e.columns) == EXEC_COLUMNS else f"got {list(e.columns)}")
    bad_da = [d for d, f in day_ahead.items() if list(f.columns) != DA_COLUMNS]
    rep.add("Output 1 schema (exact columns, exact order)", len(day_ahead),
            len(bad_da), 0.0, f"days {bad_da}" if bad_da else "")
    rep.add("Output 2 schema (exact columns, exact order)", 1,
            0 if list(revisions.columns) == ["decision_block", "target_block", "item",
                                             "old_quantity", "new_quantity", "reason"] else 1,
            0.0)
    dupes = int(e.duplicated(["date", "block"]).sum())
    expected_days = n // config.BLOCKS_PER_DAY
    per_day = e.groupby("date")["block"].nunique()
    missing = int((per_day != config.BLOCKS_PER_DAY).sum())
    rep.add("No missing or duplicate blocks", n, dupes + missing, 0.0,
            f"{expected_days} days x {config.BLOCKS_PER_DAY} blocks")
    rep.add("Day-ahead file present for every day", expected_days,
            abs(len(day_ahead) - expected_days), 0.0)

    # ---- 1. reconstruct the locked schedule --------------------------
    locked = reconstruct_locked_schedule(day_ahead, revisions, n)
    if final_schedule is not None:
        fs = final_schedule.reset_index(drop=True)
        diffs = []
        for col, fcol in (("fdre", "fdre_locked"), ("dam_sell", "dam_sell_locked"),
                          ("dam_buy", "dam_buy_locked"), ("rtm_sell", "rtm_sell_locked"),
                          ("rtm_buy", "rtm_buy_locked")):
            diffs.append(np.abs(locked[col].to_numpy() - fs[fcol].to_numpy()))
        err = np.max(np.vstack(diffs), axis=0)
        rep.add("Revision log replays to the schedule used in execution", n,
                int((err > TOL).sum()), float(err.max()),
                "day-ahead files + revision log == final locked schedule")

    sched_fdre = locked["fdre"].to_numpy()
    sched_ds = locked["dam_sell"].to_numpy()
    sched_rs = locked["rtm_sell"].to_numpy()
    sched_db = locked["dam_buy"].to_numpy()
    sched_rb = locked["rtm_buy"].to_numpy()

    gen = e["gen_actual"].to_numpy()
    fdre = e["fdre_actual"].to_numpy()
    sd = e["dam_sell_actual"].to_numpy()
    sr = e["rtm_sell_actual"].to_numpy()
    bd = e["dam_buy_actual"].to_numpy()
    br = e["rtm_buy_actual"].to_numpy()
    ch = e["bess_charge_actual"].to_numpy()
    ds = e["bess_discharge_actual"].to_numpy()
    soc = e["bess_soc_actual"].to_numpy()
    curt = e["curtailed"].to_numpy()
    peak = mk["peak_flag"].to_numpy().astype(bool)
    p_dam = mk["dam_act"].to_numpy()
    p_rtm = mk["rtm_act"].to_numpy()

    sells = sd + sr
    buys = bd + br
    gen_to_fdre = fdre - ds - buys

    # ---- 2. the five contractual obligations -------------------------
    mask = gen <= C + TOL
    v = sells[mask] > TOL
    rep.add("Obligation 1 - FDRE first: no market sale when generation <= contract",
            int(mask.sum()), int(v.sum()), float(sells[mask].max() if mask.any() else 0.0))

    # Energy conservation is checked without reconstructing the generation
    # split, so the check cannot inherit an assumption from the simulator.
    #   (i)  every non-FDRE use of generation fits inside generation;
    #   (ii) FDRE delivery is backed by the generation left over plus discharge
    #        plus the purchases that cleared.
    left = gen - ch - sells - curt            # generation available for FDRE
    rep.add("Obligation 2 - BESS charged only from plant generation", n,
            int((ch + sells + curt > gen + TOL).sum()),
            float(np.max(ch + sells + curt - gen)),
            "charge + sells + curtailed <= generation, so no bought energy can charge")
    rep.add("Energy conservation - FDRE delivery is backed by physical sources", n,
            int((fdre > left + ds + buys + TOL).sum()),
            float(np.max(fdre - (left + ds + buys))),
            "fdre <= (gen - charge - sells - curtailed) + discharge + purchases")
    rep.add("Energy conservation - generation allocation is non-negative", n,
            int((left < -TOL).sum()), float(max(0.0, -left.min())))

    both = (sells > TOL) & (buys > TOL)
    rep.add("Obligation 3 - one market direction per block (DAM and RTM combined)",
            n, int(both.sum()), float(np.minimum(sells, buys).max()))

    surplus = np.maximum(0.0, gen - C)
    rep.add("Obligation 4 - only surplus generation is sold", n,
            int((sells > surplus + TOL).sum()), float(np.max(sells - surplus)))
    if config.STRICT_SURPLUS_NETTING:
        over = (sells + ch) - surplus
        sel = sells > TOL
        rep.add("Obligation 4b - surplus is not sold and charged at the same time",
                int(sel.sum()), int((over[sel] > TOL).sum()),
                float(over[sel].max() if sel.any() else 0.0))

    peak_delivered = float((fdre[peak] * dt).sum())
    peak_contract = float(C * dt * peak.sum())
    ratio = peak_delivered / peak_contract if peak_contract else 0.0
    rep.add("Obligation 5 - monthly peak supply strictly above 90% of contract",
            int(peak.sum()), 0 if ratio > config.PEAK_SUPPLY_MIN_RATIO else 1,
            float(max(0.0, config.PEAK_SUPPLY_MIN_RATIO - ratio)),
            f"realised {ratio * 100:.3f}% of {peak_contract:,.1f} MWh")

    # ---- 3. contract and schedule caps -------------------------------
    rep.add("FDRE delivery never exceeds the contracted quantity", n,
            int((fdre > C + TOL).sum()), float(np.max(fdre - C)))
    rep.add("FDRE schedule never exceeds the contracted quantity", n,
            int((sched_fdre > C + TOL).sum()), float(np.max(sched_fdre - C)))
    rep.add("FDRE delivery never exceeds the locked schedule", n,
            int((fdre > sched_fdre + TOL).sum()), float(np.max(fdre - sched_fdre)))
    rep.add("Market sale delivery never exceeds the locked sell quantity", n,
            int(((sd > sched_ds + TOL) | (sr > sched_rs + TOL)).sum()),
            float(max(np.max(sd - sched_ds), np.max(sr - sched_rs))))
    rep.add("Market purchases clear in full at the locked quantity", n,
            int(((np.abs(bd - sched_db) > TOL) | (np.abs(br - sched_rb) > TOL)).sum()),
            float(max(np.abs(bd - sched_db).max(), np.abs(br - sched_rb).max())))

    # ---- 4. BESS -----------------------------------------------------
    rep.add("No simultaneous BESS charge and discharge", n,
            int(((ch > TOL) & (ds > TOL)).sum()), float(np.minimum(ch, ds).max()))
    rep.add("BESS charge power limit", n, int((ch > config.BESS_MAX_CHARGE_MW + TOL).sum()),
            float(np.max(ch - config.BESS_MAX_CHARGE_MW)))
    rep.add("BESS discharge power limit", n,
            int((ds > config.BESS_MAX_DISCHARGE_MW + TOL).sum()),
            float(np.max(ds - config.BESS_MAX_DISCHARGE_MW)))
    lo_v = (soc < config.BESS_MIN_SOC - TOL).sum()
    hi_v = (soc > config.BESS_MAX_SOC + TOL).sum()
    rep.add("BESS SoC within physical limits", n, int(lo_v + hi_v),
            float(max(config.BESS_MIN_SOC - soc.min(), soc.max() - config.BESS_MAX_SOC, 0.0)))
    soc_prev = np.concatenate([[config.BESS_INITIAL_SOC], soc[:-1]])
    expected = soc_prev + (eta * ch * dt - ds * dt / eta) / Q
    rep.add("BESS energy balance matches the SoC recursion", n,
            int((np.abs(expected - soc) > 1e-5).sum()), float(np.abs(expected - soc).max()),
            "SoC(t) = SoC(t-1) + (eta*E_ch - E_dis/eta)/Q")
    day_starts = np.flatnonzero(mk["block"].to_numpy() == 1)[1:]
    cont_err = np.abs(soc[day_starts - 1] - soc_prev[day_starts])
    rep.add("Inter-day SoC continuity (no daily reset)", len(day_starts),
            int((cont_err > 1e-9).sum()), float(cont_err.max() if len(cont_err) else 0.0))
    rep.add("Initial SoC equals BESS_INITIAL_SOC", 1,
            0 if abs(soc_prev[0] - config.BESS_INITIAL_SOC) < 1e-9 else 1,
            float(abs(soc_prev[0] - config.BESS_INITIAL_SOC)))

    # ---- 5. gate closures from the revision log ----------------------
    if len(revisions):
        gap = revisions["target_block"].to_numpy() - revisions["decision_block"].to_numpy()
        items = revisions["item"].to_numpy()
        for item, lock in (("FDRE", config.FDRE_LOCK_BLOCKS),
                           ("RTM sell", config.RTM_LOCK_BLOCKS),
                           ("RTM buy", config.RTM_LOCK_BLOCKS)):
            sel = items == item
            bad = int((gap[sel] < lock).sum()) if sel.any() else 0
            rep.add(f"{item} revision respects the {lock}-block lock",
                    int(sel.sum()), bad,
                    float(max(0, lock - gap[sel].min())) if sel.any() else 0.0)
        dam_rev = int(np.isin(items, ["DAM sell", "DAM buy"]).sum())
        rep.add("No DAM quantity revised after the DAM lock", len(revisions), dam_rev, 0.0)
        unchanged = int((np.abs(revisions["old_quantity"].to_numpy()
                                - revisions["new_quantity"].to_numpy()) <= 1e-9).sum())
        rep.add("Revision log contains no no-op rows", len(revisions), unchanged, 0.0)
    else:
        rep.add("Revision log gate closures", 0, 0, 0.0, "no revisions recorded")

    # ---- 6. settlement -----------------------------------------------
    pen_f = dsm.penalty_rs_vector(sched_fdre * dt, fdre * dt,
                                  np.full(n, config.FDRE_TARIFF_RS_MWH))
    pen_d = dsm.penalty_rs_vector(sched_ds * dt, sd * dt, p_dam)
    pen_r = dsm.penalty_rs_vector(sched_rs * dt, sr * dt, p_rtm)
    pen = pen_f + pen_d + pen_r
    err = np.abs(pen - e["dsm_penalty_rs"].to_numpy())
    rep.add("DSM penalty recomputed independently", n, int((err > MONEY_TOL).sum()),
            float(err.max()), f"total Rs {pen.sum():,.0f}")

    wear = config.BESS_WEAR_COST_RS_PER_MWH * (
        0.5 * (ch + ds) * dt if config.WEAR_ON_CHARGE_LEG else ds * dt)
    net = (config.FDRE_TARIFF_RS_MWH * fdre * dt + p_dam * sd * dt + p_rtm * sr * dt
           - p_dam * bd * dt - p_rtm * br * dt - pen - wear)
    err = np.abs(net - e["net_revenue_rs"].to_numpy())
    rep.add("Net revenue recomputed independently", n, int((err > MONEY_TOL).sum()),
            float(err.max()), f"total Rs {net.sum():,.0f}")

    short = np.maximum(0.0, sched_fdre - fdre)
    err = np.abs(short - e["fdre_shortfall"].to_numpy())
    rep.add("Reported FDRE shortfall equals schedule minus delivery", n,
            int((err > TOL).sum()), float(err.max()))
    mdev = np.maximum(0.0, sched_ds - sd) + np.maximum(0.0, sched_rs - sr)
    err = np.abs(mdev - e["market_deviation"].to_numpy())
    rep.add("Reported market deviation equals locked sells minus delivery", n,
            int((err > TOL).sum()), float(err.max()))
    rep.add("Curtailment is non-negative", n, int((curt < -TOL).sum()),
            float(max(0.0, -curt.min())))
    rep.add("Actual generation in the output matches the data pack", n,
            int((np.abs(gen - mk["gen_act"].to_numpy()) > TOL).sum()),
            float(np.abs(gen - mk["gen_act"].to_numpy()).max()))
    return rep
