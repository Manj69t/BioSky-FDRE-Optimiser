"""
The month-long simulation driver.

One pass over the 2 880 blocks of the month.  At the start of block t:

    1.  if t is the day-ahead epoch of some day D, run Stage A (preliminary
        plan on forecasts), then Stage B (re-plan with the published DAM actual
        prices), lock day D's DAM quantities and write output 1 for day D;
    2.  otherwise run Stage C, the in-day revision: re-optimise with everything
        known up to block t-1 and rewrite the FDRE and RTM quantities of blocks
        t+6 and later;
    3.  then execute block t: reveal its actual generation and its actual RTM
        price, dispatch the battery and the generation physically against the
        locked quantities, and settle the block.

Steps 1 and 2 may only read actuals strictly before block t.  Step 3 is the
only place where actuals of block t are touched, and by then every quantity it
is settled against is already locked.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config
from src import battery, day_ahead, rolling_horizon
from src.execution import LockedBlock, execute_block, execute_block_greedy
from src.baseline import plan_rule_based
from src.information import InformationSet
from src.schedule_book import ScheduleBook
from src.strategies import Strategy

log = logging.getLogger(__name__)

EXEC_COLUMNS = ["date", "block", "gen_actual", "fdre_actual", "dam_sell_actual",
                "dam_buy_actual", "rtm_sell_actual", "rtm_buy_actual",
                "bess_charge_actual", "bess_discharge_actual", "bess_soc_actual",
                "curtailed", "fdre_shortfall", "market_deviation",
                "dsm_penalty_rs", "net_revenue_rs"]

DA_COLUMNS = ["date", "block", "peak_flag", "gen_forecast", "fdre_schedule",
              "dam_sell", "dam_buy", "rtm_sell", "rtm_buy",
              "bess_charge", "bess_discharge", "bess_soc_planned"]


@dataclass
class SimulationResult:
    strategy: Strategy
    execution: pd.DataFrame
    day_ahead: dict[int, pd.DataFrame]
    day_ahead_preliminary: dict[int, pd.DataFrame]
    revisions: pd.DataFrame
    final_schedule: pd.DataFrame
    diagnostics: pd.DataFrame
    solver_stats: dict
    runtime_s: float = 0.0
    extras: dict = field(default_factory=dict)


class Simulator:
    """Runs one strategy over the whole month."""

    def __init__(self, df: pd.DataFrame, strategy: Strategy):
        self.df = df.reset_index(drop=True)
        self.strategy = strategy
        self.n = len(self.df)
        self.info = InformationSet(
            self.df,
            use_bias_correction=strategy.use_bias_correction,
            use_persistence=strategy.use_persistence,
            use_ev_commitment=strategy.use_ev_commitment,
        )
        self.book = ScheduleBook(n=self.n)
        self.n_days = self.n // config.BLOCKS_PER_DAY

        # realised state
        self.soc_hist = np.full(self.n, np.nan)       # SoC after each block
        self.water = np.zeros(self.n)
        self.peak_delivered_mwh = 0.0
        self.peak_scheduled_mwh = 0.0
        self.peak_quantile = config.PEAK_OBLIGATION_GEN_QUANTILE
        self.peak_q_history: list[dict] = []
        self.exec_rows: list[dict] = []
        self.da_snapshots: dict[int, pd.DataFrame] = {}
        self.da_preliminary: dict[int, pd.DataFrame] = {}
        self.solve_times: list[float] = []
        self.solve_binaries: list[int] = []
        self.n_solves = 0
        self.diag_rows: list[dict] = []

        # monthly peak obligation, with the safety margin
        self.n_peak_blocks = int(self.info.peak_flag.sum())
        self.peak_required_mwh = (
            (config.PEAK_SUPPLY_MIN_RATIO + config.PEAK_MARGIN)
            * config.FDRE_CONTRACT_MW * config.DT_HOURS * self.n_peak_blocks)
        self.peak_contract_mwh = (config.FDRE_CONTRACT_MW * config.DT_HOURS
                                  * self.n_peak_blocks)
        self._peak_cumcount = np.cumsum(self.info.peak_flag)

        # Model C pre-peak SoC reserve
        self.soc_reserve = None
        if strategy.use_peak_soc_reserve and config.RESERVE_SOC_FOR_PEAK > 0:
            res = np.zeros(self.n)
            blocks = self.df["block"].to_numpy()
            pre = set()
            for pb in config.PEAK_BLOCKS:
                for k in range(1, 5):
                    if pb - k not in config.PEAK_BLOCKS:
                        pre.add(pb - k)
            res[np.isin(blocks, sorted(pre))] = config.RESERVE_SOC_FOR_PEAK
            self.soc_reserve = res

        # map: decision block -> day whose day-ahead plan is built there
        self.da_epochs: dict[int, int] = {}
        for d in range(self.n_days):
            self.da_epochs[max(0, day_ahead.epoch_block_for_day(d))] = d

    # ------------------------------------------------------------------
    # context helpers used by day_ahead / rolling_horizon
    # ------------------------------------------------------------------
    def soc_at(self, t: int) -> float:
        """SoC at the START of block t, from realised execution only."""
        if t <= 0:
            return config.BESS_INITIAL_SOC
        v = self.soc_hist[t - 1]
        return float(v) if np.isfinite(v) else config.BESS_INITIAL_SOC

    @property
    def peak_realisation(self) -> float:
        """
        Share of SCHEDULED peak energy that has actually been delivered so far.

        This is the feedback term that makes the monthly obligation hold in
        reality and not only in the plan.  The optimiser can only schedule up
        to the contracted quantity, and generation forecast error means part of
        what is scheduled is not delivered.  Measuring the realised ratio over
        the peak blocks that have already run - a strictly causal statistic -
        and inflating the remaining requirement by its reciprocal closes the
        loop: if 95% of scheduled peak energy is being delivered, the plan aims
        at 1/0.95 of the remaining requirement.
        """
        if self.peak_scheduled_mwh <= config.EPS:
            return 1.0
        return float(np.clip(self.peak_delivered_mwh / self.peak_scheduled_mwh,
                             config.PEAK_REALISATION_FLOOR, 1.0))

    def peak_target(self, t0: int, t_end: int) -> float:
        """Monthly peak obligation pro-rated onto the horizon [t0, t_end]."""
        remaining_req = max(0.0, self.peak_required_mwh - self.peak_delivered_mwh)
        peak_before = int(self._peak_cumcount[t0 - 1]) if t0 > 0 else 0
        peak_remaining = int(self._peak_cumcount[-1]) - peak_before
        if peak_remaining <= 0:
            return 0.0
        peak_in_horizon = int(self.info.peak_flag[t0:t_end + 1].sum())
        # Deficit-aware pro rata: whatever has not been delivered yet is spread
        # over the peak blocks that are still open, so falling behind raises the
        # target automatically.  The second feedback loop (the generation
        # quantile, see update_peak_controller) is what makes the scheduled
        # energy actually arrive; dividing here by the realisation as well would
        # double-count the same error and over-buy.
        target = remaining_req * peak_in_horizon / peak_remaining
        # never ask the plan for more than the contract allows in those blocks
        ceiling = 0.999 * config.FDRE_CONTRACT_MW * config.DT_HOURS * peak_in_horizon
        self._last_peak_tightness = (target / ceiling) if ceiling > 0 else 0.0
        return float(min(target, ceiling))

    def update_peak_controller(self, t: int) -> None:
        """
        Proportional controller on the generation quantile that the monthly
        peak obligation is planned against.

        Two feedback loops protect the obligation.  The first (``peak_target``)
        raises the energy the plan must schedule; it saturates once the plan
        schedules the full contracted quantity in every remaining peak block.
        The second, here, attacks the other side of the problem: how much of
        the scheduled peak energy is actually delivered.  Lowering the quantile
        makes the optimiser buy a larger share of the peak gap - and purchases
        clear in full - so delivery tracks the schedule more closely.  Raising
        it again stops paying for certainty once the obligation is comfortable.
        """
        if not self.info.peak_flag[t]:
            return
        elapsed = int(self._peak_cumcount[t])
        pace = (config.PEAK_SUPPLY_MIN_RATIO + config.PEAK_MARGIN) * \
            config.FDRE_CONTRACT_MW * config.DT_HOURS * elapsed
        if pace <= config.EPS:
            return
        # error is measured on the quantity the obligation is written on:
        # cumulative delivered peak energy against the pace it has to keep
        err = (self.peak_delivered_mwh - pace) / pace
        q = self.peak_quantile + config.PEAK_Q_GAIN * err
        self.peak_quantile = float(np.clip(q, config.PEAK_Q_MIN, config.PEAK_Q_MAX))
        self.peak_q_history.append({
            "g": t, "peak_quantile": self.peak_quantile,
            "pace_error_pct": 100.0 * err,
            "realisation": self.peak_realisation,
            "delivered_mwh": self.peak_delivered_mwh,
            "pace_required_mwh": pace})

    def peak_binding(self, t0: int, t_end: int) -> bool:
        """Is the monthly peak obligation tight enough to cap peak commitments?"""
        return getattr(self, "_last_peak_tightness", 1.0) >= config.PEAK_BINDING_THRESHOLD

    def record_solve(self, sol) -> None:
        self.n_solves += 1
        self.solve_times.append(sol.solve_time_s)
        self.solve_binaries.append(sol.n_binaries)

    def reason_for_epoch(self, t: int, sol) -> str:
        return f"rolling revision at block {t}"

    def save_day_ahead_snapshot(self, day: int, sol, t0: int, t_end: int,
                                preliminary=None) -> None:
        """Write output 1 for ``day`` exactly as the plan stood at the DAM lock."""
        lo = day * config.BLOCKS_PER_DAY
        hi = min(self.n, lo + config.BLOCKS_PER_DAY)
        sl = slice(lo - t0, hi - t0)
        sub = self.df.iloc[lo:hi]
        frame = pd.DataFrame({
            "date": sub["date"].astype(str).to_numpy(),
            "block": sub["block"].to_numpy(),
            "peak_flag": sub["peak_flag"].to_numpy(),
            "gen_forecast": np.round(sub["gen_fc"].to_numpy(), 4),
            "fdre_schedule": np.round(self.book.fdre[lo:hi], 4),
            "dam_sell": np.round(self.book.dam_sell[lo:hi], 4),
            "dam_buy": np.round(self.book.dam_buy[lo:hi], 4),
            "rtm_sell": np.round(self.book.rtm_sell[lo:hi], 4),
            "rtm_buy": np.round(self.book.rtm_buy[lo:hi], 4),
            "bess_charge": np.round(sol.x["ch"][sl], 4),
            "bess_discharge": np.round(sol.x["ds"][sl], 4),
            "bess_soc_planned": np.round(sol.x["soc"][sl], 6),
        })[DA_COLUMNS]
        self.da_snapshots[day] = frame
        if preliminary is not None:
            self.da_preliminary[day] = pd.DataFrame({
                "date": sub["date"].astype(str).to_numpy(),
                "block": sub["block"].to_numpy(),
                "peak_flag": sub["peak_flag"].to_numpy(),
                "gen_forecast": np.round(sub["gen_fc"].to_numpy(), 4),
                "fdre_schedule": np.round(preliminary.fdre_schedule[sl], 4),
                "dam_sell": np.round(preliminary.x["sd"][sl], 4),
                "dam_buy": np.round(preliminary.x["bd"][sl], 4),
                "rtm_sell": np.round(preliminary.x["sr"][sl], 4),
                "rtm_buy": np.round(preliminary.x["br"][sl], 4),
                "bess_charge": np.round(preliminary.x["ch"][sl], 4),
                "bess_discharge": np.round(preliminary.x["ds"][sl], 4),
                "bess_soc_planned": np.round(preliminary.x["soc"][sl], 6),
            })[DA_COLUMNS]

    # ------------------------------------------------------------------
    # rule-based planning (Model A)
    # ------------------------------------------------------------------
    def _rule_plan(self, t0: int, t_end: int, known_until: int, first_open: int,
                   day: int | None, reason: str) -> dict:
        idx = np.arange(t0, t_end + 1)
        central = self.info.generation_estimates(idx, known_until)[0]
        dam_p = self.info.dam_price(idx, known_until)
        rtm_p = self.info.rtm_price(idx, known_until)
        dam_free = ~self.book.dam_locked[idx]
        plan = plan_rule_based(central, dam_p, rtm_p, self.info.peak_flag[idx],
                               self.soc_at(t0), dam_free,
                               locked_dam_buy=self.book.dam_buy[idx],
                               locked_dam_sell=self.book.dam_sell[idx])
        day_blocks = set()
        if day is not None:
            day_blocks = set(range(day * config.BLOCKS_PER_DAY,
                                   min(self.n, (day + 1) * config.BLOCKS_PER_DAY)))
        for k, g in enumerate(idx):
            if g < first_open:
                continue
            enforce = (g not in day_blocks) and (day is None or g < day * config.BLOCKS_PER_DAY)
            self.book.set(g, "FDRE", plan["fdre"][k], t0, reason, enforce_lock=enforce)
            self.book.set(g, "RTM sell", plan["rtm_sell"][k], t0, reason, enforce_lock=enforce)
            self.book.set(g, "RTM buy", plan["rtm_buy"][k], t0, reason, enforce_lock=enforce)
            if not self.book.dam_locked[g]:
                self.book.set(g, "DAM sell", plan["dam_sell"][k], t0, reason, enforce_lock=False)
                self.book.set(g, "DAM buy", plan["dam_buy"][k], t0, reason, enforce_lock=False)
        self.book.mark_planned(idx[idx >= first_open])
        return plan

    def _rule_day_ahead(self, day: int) -> None:
        t0, t_end = day_ahead.horizon_for_day(day, self.n)
        known_until = max(0, day_ahead.epoch_block_for_day(day))
        self.info.publish_dam_prices(day)
        first_open = 0 if day == 0 else t0 + config.FDRE_LOCK_BLOCKS
        plan = self._rule_plan(t0, t_end, known_until, first_open, day, "day-ahead rule plan")
        day_blocks = np.arange(day * config.BLOCKS_PER_DAY,
                               min(self.n, (day + 1) * config.BLOCKS_PER_DAY))
        self.book.lock_dam(day_blocks)
        lo, hi = int(day_blocks[0]), int(day_blocks[-1]) + 1
        sl = slice(lo - t0, hi - t0)
        sub = self.df.iloc[lo:hi]
        self.da_snapshots[day] = pd.DataFrame({
            "date": sub["date"].astype(str).to_numpy(),
            "block": sub["block"].to_numpy(),
            "peak_flag": sub["peak_flag"].to_numpy(),
            "gen_forecast": np.round(sub["gen_fc"].to_numpy(), 4),
            "fdre_schedule": np.round(self.book.fdre[lo:hi], 4),
            "dam_sell": np.round(self.book.dam_sell[lo:hi], 4),
            "dam_buy": np.round(self.book.dam_buy[lo:hi], 4),
            "rtm_sell": np.round(self.book.rtm_sell[lo:hi], 4),
            "rtm_buy": np.round(self.book.rtm_buy[lo:hi], 4),
            "bess_charge": np.round(plan["ch"][sl], 4),
            "bess_discharge": np.round(plan["ds"][sl], 4),
            "bess_soc_planned": np.round(plan["soc"][sl], 6),
        })[DA_COLUMNS]
        self.book.mark_snapshotted(day_blocks)

    # ------------------------------------------------------------------
    def run(self) -> SimulationResult:
        t_start = time.perf_counter()
        is_rule = self.strategy.kind == "rule"
        log.info("running %s over %d blocks", self.strategy.name, self.n)

        for t in range(self.n):
            # ---- 1/2. decision stage -------------------------------
            if t in self.da_epochs:
                day = self.da_epochs[t]
                if is_rule:
                    self._rule_day_ahead(day)
                else:
                    sol = day_ahead.run_day_ahead(self, day)["final"]
                    self.water[t] = sol.water_value_rs_mwh
            elif t % config.REOPT_EVERY_BLOCKS == 0:
                if is_rule:
                    first_open = t + config.FDRE_LOCK_BLOCKS
                    last_planned = self.book.last_planned_block
                    if first_open <= last_planned:
                        t_end = min(last_planned, t + config.ROLLING_HORIZON_BLOCKS - 1)
                        self._rule_plan(t, t_end, t, first_open, None,
                                        f"rolling rule revision at block {t}")
                else:
                    sol = rolling_horizon.run_revision(self, t)
                    if sol is not None:
                        self.water[t] = sol.water_value_rs_mwh
            if not is_rule and self.water[t] == 0.0 and t > 0:
                self.water[t] = self.water[t - 1]

            # ---- 3. execution --------------------------------------
            locked = LockedBlock(
                fdre=float(self.book.fdre[t]),
                dam_sell=float(self.book.dam_sell[t]), dam_buy=float(self.book.dam_buy[t]),
                rtm_sell=float(self.book.rtm_sell[t]), rtm_buy=float(self.book.rtm_buy[t]))
            gen = float(self.info.gen_act[t])
            p_dam = float(self.info.dam_act[t])
            p_rtm = float(self.info.rtm_act[t])
            soc_prev = self.soc_at(t)
            if is_rule:
                res = execute_block_greedy(gen, soc_prev, locked, p_dam, p_rtm)
            else:
                res = execute_block(gen, soc_prev, locked, p_dam, p_rtm, self.water[t])
            self.soc_hist[t] = res.soc
            if self.info.peak_flag[t]:
                self.peak_delivered_mwh += res.fdre_delivered * config.DT_HOURS
                self.peak_scheduled_mwh += locked.fdre * config.DT_HOURS
                self.update_peak_controller(t)

            row = self.df.iloc[t]
            self.exec_rows.append({
                "date": str(row["date"]), "block": int(row["block"]),
                "gen_actual": round(gen, 4), "fdre_actual": round(res.fdre_delivered, 4),
                "dam_sell_actual": round(res.sd, 4), "dam_buy_actual": round(res.bd, 4),
                "rtm_sell_actual": round(res.sr, 4), "rtm_buy_actual": round(res.br, 4),
                "bess_charge_actual": round(res.ch, 4),
                "bess_discharge_actual": round(res.ds, 4),
                "bess_soc_actual": round(res.soc, 6),
                "curtailed": round(res.curtailed, 4),
                "fdre_shortfall": round(res.fdre_shortfall, 4),
                "market_deviation": round(res.market_deviation, 4),
                "dsm_penalty_rs": round(res.dsm_fdre_rs + res.dsm_dam_rs + res.dsm_rtm_rs, 4),
                "net_revenue_rs": round(res.net_revenue_rs, 4),
            })
            self.diag_rows.append({
                "g": t, "date": str(row["date"]), "block": int(row["block"]),
                "peak_flag": int(row["peak_flag"]),
                "gen_forecast": float(row["gen_fc"]), "gen_actual": gen,
                "dam_price": p_dam, "rtm_price": p_rtm,
                "dam_forecast": float(row["dam_fc"]),
                "sched_fdre": locked.fdre, "sched_dam_sell": locked.dam_sell,
                "sched_dam_buy": locked.dam_buy, "sched_rtm_sell": locked.rtm_sell,
                "sched_rtm_buy": locked.rtm_buy,
                "gen_to_fdre": res.fg, "water_value_rs_mwh": self.water[t],
                "fdre_revenue_rs": res.fdre_revenue_rs,
                "dam_sell_rs": res.dam_sell_rs, "rtm_sell_rs": res.rtm_sell_rs,
                "dam_buy_rs": res.dam_buy_rs, "rtm_buy_rs": res.rtm_buy_rs,
                "dsm_fdre_rs": res.dsm_fdre_rs, "dsm_dam_rs": res.dsm_dam_rs,
                "dsm_rtm_rs": res.dsm_rtm_rs, "wear_rs": res.wear_rs,
                "net_revenue_rs": res.net_revenue_rs,
            })
            if (t + 1) % (config.BLOCKS_PER_DAY * 5) == 0:
                log.info("  %s: %d/%d blocks", self.strategy.key, t + 1, self.n)

        runtime = time.perf_counter() - t_start
        execution = pd.DataFrame(self.exec_rows)[EXEC_COLUMNS]
        diagnostics = pd.DataFrame(self.diag_rows)
        final_sched = pd.DataFrame({
            "date": self.df["date"].astype(str), "block": self.df["block"],
            "peak_flag": self.df["peak_flag"],
            "fdre_locked": np.round(self.book.fdre, 4),
            "dam_sell_locked": np.round(self.book.dam_sell, 4),
            "dam_buy_locked": np.round(self.book.dam_buy, 4),
            "rtm_sell_locked": np.round(self.book.rtm_sell, 4),
            "rtm_buy_locked": np.round(self.book.rtm_buy, 4),
        })
        stats = {
            "n_solves": self.n_solves,
            "solve_time_total_s": float(np.sum(self.solve_times)) if self.solve_times else 0.0,
            "solve_time_mean_ms": float(np.mean(self.solve_times) * 1000) if self.solve_times else 0.0,
            "solve_time_max_ms": float(np.max(self.solve_times) * 1000) if self.solve_times else 0.0,
            "binaries_mean": float(np.mean(self.solve_binaries)) if self.solve_binaries else 0.0,
            "binaries_max": int(np.max(self.solve_binaries)) if self.solve_binaries else 0,
            "runtime_s": runtime,
        }
        log.info("%s finished in %.1fs (%d solves, mean %.1f ms)",
                 self.strategy.key, runtime, stats["n_solves"], stats["solve_time_mean_ms"])
        return SimulationResult(
            strategy=self.strategy, execution=execution, day_ahead=self.da_snapshots,
            day_ahead_preliminary=self.da_preliminary,
            revisions=self.book.revision_log(), final_schedule=final_sched,
            diagnostics=diagnostics, solver_stats=stats, runtime_s=runtime,
            extras={"peak_delivered_mwh": self.peak_delivered_mwh,
                    "peak_contract_mwh": self.peak_contract_mwh,
                    "peak_required_mwh": self.peak_required_mwh,
                    "water_value": self.water.copy(),
                    "peak_quantile_final": self.peak_quantile,
                    "peak_controller": pd.DataFrame(self.peak_q_history)},
        )
