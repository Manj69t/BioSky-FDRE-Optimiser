"""
Information sets and gate closures - the part of the project that guarantees
that no decision ever uses a value it could not have known.

A single object owns the whole month of data and will only hand out a value
when the caller states the epoch at which it is asking.  The three rules of
section 4 are enforced here, once, rather than being re-checked in every model:

*   actual generation of block g is readable only from the start of block g+1;
*   the actual RTM price of block g is readable only from the start of g+1,
    and never for choosing that block's own quantity;
*   the actual DAM price of every block of day D becomes readable at day D's
    day-ahead epoch (the data pack publishes it after the forecasts and before
    the DAM lock) and not earlier.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import config
from src.forecasting import GenerationForecaster, RtmPriceForecaster, newsvendor_level


class LeakError(RuntimeError):
    """Raised when a model asks for information it may not have."""


class InformationSet:
    def __init__(self, df: pd.DataFrame, use_bias_correction: bool = False,
                 use_persistence: bool = False, use_ev_commitment: bool = False):
        self.df = df
        self.n = len(df)
        self.gen_fc = df["gen_fc"].to_numpy(dtype=float)
        self.gen_act = df["gen_act"].to_numpy(dtype=float)
        self.dam_fc = df["dam_fc"].to_numpy(dtype=float)
        self.dam_act = df["dam_act"].to_numpy(dtype=float)
        self.rtm_act = df["rtm_act"].to_numpy(dtype=float)
        self.block = df["block"].to_numpy()
        self.hour = df["ts"].dt.hour.to_numpy()
        self.peak_flag = df["peak_flag"].to_numpy()
        self.day_index = df["day_index"].to_numpy()
        self.last_block_of_day = (self.block == config.BLOCKS_PER_DAY).astype(int)

        self.rtm_fc_model = RtmPriceForecaster(df)
        self.gen_model = GenerationForecaster(df)

        self.use_bias = use_bias_correction
        self.use_persistence = use_persistence
        self.use_ev_commitment = use_ev_commitment

        # DAM actual price publication flag, flipped day by day by the simulator
        self.dam_price_published = np.zeros(self.n, dtype=bool)
        # audit trail of every read of an actual value
        self.read_log: list[tuple[int, str, int]] = []

    # ------------------------------------------------------------------
    # guarded readers
    # ------------------------------------------------------------------
    def actual_generation(self, g: int, known_until: int) -> float:
        if g >= known_until:
            raise LeakError(f"actual generation of block {g} requested with known_until={known_until}")
        return float(self.gen_act[g])

    def actual_rtm_price(self, g: int, known_until: int) -> float:
        if g >= known_until:
            raise LeakError(f"actual RTM price of block {g} requested with known_until={known_until}")
        return float(self.rtm_act[g])

    def publish_dam_prices(self, day: int) -> None:
        """Called once per day, at that day's day-ahead epoch."""
        lo = day * config.BLOCKS_PER_DAY
        hi = min(self.n, lo + config.BLOCKS_PER_DAY)
        self.dam_price_published[lo:hi] = True

    # ------------------------------------------------------------------
    # estimates handed to the optimiser
    # ------------------------------------------------------------------
    def generation_estimates(self, idx: np.ndarray, known_until: int
                             ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """
        Returns (central, commit, headroom, sell) in MW for the horizon blocks
        ``idx``, using only data revealed before ``known_until``.

        central   - best point estimate, used in the energy balance and as the
                    cap on generation that may be committed to FDRE
        commit    - cap on generation committed to the FDRE schedule
        headroom  - generation ASSUMED when the market purchase is sized
        sell      - generation assumed when a market SALE is committed

        Note which decision the uncertainty belongs to.  Delivery in a block is
        min(locked schedule, generation + purchases + discharge), and the
        schedule is itself generation + purchases + discharge capped at the
        contract, so holding BACK the generation committed to the schedule does
        not protect anything - it only lowers the schedule, and therefore lowers
        delivery, in exactly the blocks where generation turns up.  The
        commitment cap is therefore the central estimate for every strategy, and
        all of the forecast intelligence goes where it changes an outcome: the
        size of the market purchase (``headroom``) and the size of a market sale
        (``sell``).

        Model B leaves all four equal to the raw day-ahead forecast.  Model C
        corrects the point estimate for trailing hour-of-day bias and for the
        persistence of the most recent residuals, then replaces ``commit`` and
        ``headroom`` with the single expected-value optimal assumption level of
        ``forecasting.GenerationForecaster.optimal_assumption_levels`` - the
        schedule and the purchase that go with it are one joint decision, so
        they share one assumption - and commits sales against a deliberately
        low quantile of its own.
        """
        idx = np.asarray(idx, dtype=int)
        base = self.gen_fc[idx].copy()
        hours = self.hour[idx]
        ahead = idx - (known_until - 1)
        persist = (self.gen_model.persistence(known_until, ahead)
                   if self.use_persistence else np.zeros(len(idx)))

        central = base.copy()
        if self.use_bias:
            central = central + self.gen_model.bias(known_until, hours)
        central = np.maximum(0.0, central + persist)

        sell_floor = central.copy()
        if config.SELL_RISK_CONTROL_FOR_ALL_MODELS:
            sell_floor = np.minimum(central, np.maximum(
                0.0, base + self.gen_model.residual_quantile(
                    known_until, hours, np.full(len(idx), config.GEN_QUANTILE_FOR_SELL))))

        if not self.use_ev_commitment:
            return central, central.copy(), central.copy(), sell_floor

        price = self.market_price_for_headroom(idx, known_until)
        peak = self.peak_flag[idx].astype(bool)
        # value of a delivered MWh: the tariff, plus the shadow value of the
        # monthly peak obligation inside a peak window
        value = np.where(peak,
                         config.FDRE_TARIFF_RS_MWH + config.PEAK_ENERGY_PREMIUM_RS_MWH,
                         config.FDRE_TARIFF_RS_MWH)
        if config.PURCHASE_SIZING_RULE == "newsvendor":
            levels = newsvendor_level(price, value)
        else:
            levels = np.empty(len(idx))
            for tariff, mask in ((config.FDRE_TARIFF_RS_MWH, ~peak),
                                 (config.FDRE_TARIFF_RS_MWH
                                  + config.PEAK_ENERGY_PREMIUM_RS_MWH, peak)):
                if mask.any():
                    levels[mask] = self.gen_model.assumption_level(
                        known_until, hours[mask], price[mask], tariff)
        assume = np.maximum(0.0, base + self.gen_model.commitment_offset(
            known_until, hours, levels, ahead))
        # Market sales are committed on a strict low quantile of the RAW
        # residual - no bias term and no persistence term.  Surplus is
        # generation above the contracted quantity, i.e. a tail quantity: a
        # correction worth a few MW on generation can double or halve the
        # surplus, and an undelivered sale is charged at 100% of the market
        # price.  Measured over the month, committing sales on the corrected
        # estimate costs several times what the sales earn.
        return central, assume, assume.copy(), sell_floor

    def peak_safe_generation(self, idx: np.ndarray, known_until: int,
                             quantile: float | None = None) -> np.ndarray:
        """
        Conservative generation estimate used ONLY by the monthly peak-supply
        obligation row of the optimiser.

        The obligation is contractual and is measured on energy actually
        delivered, so planning it on a central forecast means missing it
        roughly half the time.  The obligation is therefore planned against a
        low quantile of the causal residual distribution: whatever the
        conservative generation estimate cannot cover has to be bought, and
        purchases clear in full, so the scheduled peak delivery becomes close
        to certain.  This is the documented safety margin for forecast
        uncertainty that the assignment asks for; it is applied to every
        strategy, including the rule-based baseline, because it protects a
        contractual obligation rather than an economic choice.
        """
        idx = np.asarray(idx, dtype=int)
        hours = self.hour[idx]
        ahead = idx - (known_until - 1)
        off = self.gen_model.commitment_offset(
            known_until, hours,
            np.full(len(idx), config.PEAK_OBLIGATION_GEN_QUANTILE
                    if quantile is None else float(quantile)), ahead)
        base = self.gen_fc[idx]
        warm = np.clip(self.gen_model.history_size(known_until)
                       / max(1, config.PEAK_COLD_START_WARMUP_BLOCKS), 0.0, 1.0)
        cold = base * (1.0 - config.PEAK_COLD_START_HAIRCUT)
        return np.maximum(0.0, warm * (base + off) + (1.0 - warm) * cold)

    def dam_price(self, idx: np.ndarray, known_until: int, stage: str = "final") -> np.ndarray:
        """
        DAM price to use for the horizon blocks.  The actual price is used only
        for blocks whose day has already published it (and never during the
        preliminary day-ahead stage), the forecast otherwise.
        """
        idx = np.asarray(idx, dtype=int)
        if stage == "preliminary":
            return self.dam_fc[idx].copy()
        published = self.dam_price_published[idx]
        return np.where(published, self.dam_act[idx], self.dam_fc[idx])

    def rtm_price(self, idx: np.ndarray, known_until: int) -> np.ndarray:
        """
        RTM price to use for the horizon blocks: ALWAYS the day-ahead forecast
        (gap-filled causally).  The RTM actual of a block is a settlement input
        only; it is never available when the block's quantity is chosen.
        """
        idx = np.asarray(idx, dtype=int)
        series = self.rtm_fc_model.series(known_until)
        return series[idx].copy()

    def market_price_for_headroom(self, idx: np.ndarray, known_until: int) -> np.ndarray:
        """Cheapest purchase price signal available for the block (DAM or RTM)."""
        return np.minimum(self.dam_price(idx, known_until),
                          self.rtm_price(idx, known_until))


# ----------------------------------------------------------------------
# Shared epoch builder - the ONLY place an EpochInput is assembled, so the
# day-ahead stage and the in-day revision stage are guaranteed to use the same
# formulation and the same gate-closure logic.
# ----------------------------------------------------------------------
def build_epoch_input(info: "InformationSet", book, t0: int, t_end: int, soc0: float,
                      known_until: int, stage: str, peak_target_mwh: float,
                      first_open_block: int, soc_reserve: np.ndarray | None = None,
                      peak_binding: bool = True, peak_quantile: float | None = None):
    """
    Assemble the optimisation input for one decision epoch.

    ``first_open_block`` is the first block whose FDRE / RTM quantity this
    epoch is allowed to change (t0 + 6 during the day, or t0 itself for a day
    that has never been planned).  Everything before it enters the model as a
    locked quantity so that the SoC trajectory and the DSM exposure of the
    frozen window are accounted for, but cannot be rewritten.
    """
    from src.optimisation import EpochInput

    idx = np.arange(t0, t_end + 1)
    central, commit, headroom, sell = info.generation_estimates(idx, known_until)
    peak_safe = info.peak_safe_generation(idx, known_until, peak_quantile)
    dam_p = info.dam_price(idx, known_until, stage=stage)
    rtm_p = info.rtm_price(idx, known_until)

    fdre_locked = idx < first_open_block
    rtm_locked = fdre_locked.copy()
    dam_locked = book.dam_locked[idx].copy()

    reserve = None
    if soc_reserve is not None:
        reserve = soc_reserve[idx]

    return EpochInput(
        t0=t0, gen_central=central, gen_commit=commit, gen_headroom=headroom,
        gen_sell=sell, gen_peak_safe=peak_safe,
        dam_price=dam_p, rtm_price=rtm_p, peak_flag=info.peak_flag[idx],
        soc0=float(soc0), last_block_of_day=info.last_block_of_day[idx],
        fdre_locked=fdre_locked, fdre_value=book.fdre[idx].copy(),
        dam_locked=dam_locked, dam_sell_value=book.dam_sell[idx].copy(),
        dam_buy_value=book.dam_buy[idx].copy(),
        rtm_locked=rtm_locked, rtm_sell_value=book.rtm_sell[idx].copy(),
        rtm_buy_value=book.rtm_buy[idx].copy(),
        peak_target_mwh=float(peak_target_mwh), soc_reserve_floor=reserve,
        peak_binding=bool(peak_binding),
        # Energy still in the pack after the LAST block of the dataset cannot be
        # sold or delivered any more, so it is worth nothing.  Giving the final
        # horizon a terminal value would let the optimiser bank energy it can
        # never settle, and would flatter it against the baseline, which simply
        # spends the pack.  Every earlier horizon keeps the terminal value, so
        # the rolling optimiser still looks beyond its own window.
        terminal_soc_value_rs_mwh=(0.0 if t_end >= info.n - 1
                                   else config.TERMINAL_SOC_VALUE_RS_MWH),
    )
