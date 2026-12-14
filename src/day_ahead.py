"""
Stage A and Stage B - day-ahead planning and DAM finalisation.

Timing (assignment section 4, config.DA_PLAN_BLOCK):

    the plan for day D is built at the START of block DA_PLAN_BLOCK of day D-1
    (block 41 = 10:00, the IEX day-ahead gate).  At that instant:
        * actual generation is known up to block 40 of day D-1 and no further;
        * the day-ahead generation forecast and the DAM/RTM price forecasts for
          day D are available;
        * Stage A builds a preliminary plan on those forecasts alone;
        * the DAM ACTUAL prices for day D are then published;
        * Stage B re-optimises with them, and the DAM quantities of day D are
          locked permanently.  The whole plan for day D as it stands at that
          moment is written out as output 1.

The remaining open blocks of day D-1 are part of the same optimisation (they
are still revisable), so the SoC handed over at midnight is planned, not
assumed.  Because the preliminary stage is never applied to the schedule book,
it cannot create spurious revision-log rows.
"""
from __future__ import annotations

import logging

import numpy as np

import config
from src.information import build_epoch_input
from src.optimisation import solve_epoch

log = logging.getLogger(__name__)


def epoch_block_for_day(day: int) -> int:
    """Global index of the block at whose start day ``day`` is planned."""
    return (day - 1) * config.BLOCKS_PER_DAY + (config.DA_PLAN_BLOCK - 1)


def horizon_for_day(day: int, n: int) -> tuple[int, int]:
    """(t0, t_end) of the day-ahead optimisation horizon."""
    t0 = max(0, epoch_block_for_day(day))
    t_end = min(n - 1, (day + 1) * config.BLOCKS_PER_DAY - 1
                + config.DA_LOOKAHEAD_TAIL_BLOCKS)
    return t0, t_end


def run_day_ahead(ctx, day: int) -> dict:
    """Run Stage A and Stage B for ``day`` and lock its DAM quantities."""
    info, book = ctx.info, ctx.book
    n = info.n
    t0, t_end = horizon_for_day(day, n)
    known_until = max(0, epoch_block_for_day(day))
    day_blocks = np.arange(day * config.BLOCKS_PER_DAY,
                           min(n, (day + 1) * config.BLOCKS_PER_DAY))
    # blocks this epoch may change: the 6-block lock applies inside the horizon,
    # but a day that has never been planned is open from its first block
    first_open = max(t0 + config.FDRE_LOCK_BLOCKS, 0) if day > 0 else 0
    soc0 = ctx.soc_at(t0)

    out = {}
    for stage in ("preliminary", "final"):
        if stage == "final":
            info.publish_dam_prices(day)          # DAM actual prices arrive
        peak_target = ctx.peak_target(t0, t_end)
        inp = build_epoch_input(info, book, t0, t_end, soc0, known_until, stage,
                                peak_target, first_open, ctx.soc_reserve,
                                peak_binding=ctx.peak_binding(t0, t_end),
                                peak_quantile=ctx.peak_quantile)
        sol = solve_epoch(inp, want_water_value=(stage == "final"))
        if sol.status != "optimal":
            raise RuntimeError(f"day-ahead {stage} stage for day {day} failed: {sol.status}")
        out[stage] = sol
        ctx.record_solve(sol)

    final = out["final"]
    idx = np.arange(t0, t_end + 1)
    # ---- apply the final plan ----------------------------------------
    # Blocks of the day being planned are CREATED here, not revised: the epoch
    # sits on day D-1, so for every day after the first they are already far
    # beyond the 6-block gate.  The only exception is the very first day of the
    # dataset, which has no preceding day and is therefore planned at its own
    # first block (documented boundary condition).  Blocks that belong to the
    # PRECEDING day are genuine revisions and the gate is enforced on them.
    day_first = day * config.BLOCKS_PER_DAY
    for k, g in enumerate(idx):
        if g < first_open:
            continue
        creating = g >= day_first
        reason = "day-ahead plan" if creating else "day-ahead re-plan of open blocks"
        book.set(g, "FDRE", final.fdre_schedule[k], t0, reason, enforce_lock=not creating)
        book.set(g, "RTM sell", final.x["sr"][k], t0, reason, enforce_lock=not creating)
        book.set(g, "RTM buy", final.x["br"][k], t0, reason, enforce_lock=not creating)
        if not book.dam_locked[g]:
            book.set(g, "DAM sell", final.x["sd"][k], t0, reason, enforce_lock=False)
            book.set(g, "DAM buy", final.x["bd"][k], t0, reason, enforce_lock=False)
    book.mark_planned(idx[idx >= first_open])
    # ---- lock the DAM of this day and snapshot output 1 ---------------
    book.lock_dam(day_blocks)
    ctx.save_day_ahead_snapshot(day, final, t0, t_end, preliminary=out["preliminary"])
    book.mark_snapshotted(day_blocks)
    log.debug("day %d planned at block %d (horizon %d..%d)", day, t0, t0, t_end)
    return out
