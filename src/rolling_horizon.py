"""
Stage C - in-day rolling revision.

At the start of block ``t`` the optimiser is re-run on the information set
available at that instant (actual generation and actual RTM prices up to block
t-1, the locked DAM quantities, the day-ahead forecasts for everything still in
the future).  Blocks t .. t+5 are frozen; the FDRE and RTM quantities of block
t+6 and later may be revised, but only for blocks that already carry a
day-ahead plan - a day that has not reached its day-ahead epoch yet has no
schedule to revise.

Every value that actually changes is written to the revision log with the
decision block, the target block, the item, the old and the new quantity and a
reason.  Unchanged values are not logged.
"""
from __future__ import annotations

import logging

import numpy as np

import config
from src.information import build_epoch_input
from src.optimisation import solve_epoch

log = logging.getLogger(__name__)


def revision_reason(sol, ctx, t: int) -> str:
    """Short, machine-readable explanation attached to each revision row."""
    return ctx.reason_for_epoch(t, sol)


def run_revision(ctx, t: int):
    """Re-optimise at the start of block ``t`` and apply the allowed changes."""
    info, book = ctx.info, ctx.book
    first_open = t + config.FDRE_LOCK_BLOCKS
    last_planned = book.last_planned_block
    if first_open > last_planned:
        return None                       # nothing is both open and planned
    t_end = min(last_planned, t + config.ROLLING_HORIZON_BLOCKS - 1, info.n - 1)
    if t_end < first_open:
        return None
    soc0 = ctx.soc_at(t)
    peak_target = ctx.peak_target(t, t_end)
    inp = build_epoch_input(info, book, t, t_end, soc0, known_until=t,
                            stage="final", peak_target_mwh=peak_target,
                            first_open_block=first_open,
                            soc_reserve=ctx.soc_reserve,
                            peak_binding=ctx.peak_binding(t, t_end),
                            peak_quantile=ctx.peak_quantile)
    sol = solve_epoch(inp, want_water_value=True)
    if sol.status != "optimal":
        log.warning("revision at block %d not optimal (%s) - schedules left unchanged", t, sol.status)
        return None
    ctx.record_solve(sol)
    reason = revision_reason(sol, ctx, t)
    idx = np.arange(t, t_end + 1)
    for k, g in enumerate(idx):
        if g < first_open:
            continue
        book.set(g, "FDRE", sol.fdre_schedule[k], t, reason)
        book.set(g, "RTM sell", sol.x["sr"][k], t, reason)
        book.set(g, "RTM buy", sol.x["br"][k], t, reason)
    return sol
