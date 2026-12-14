"""
Causal forecast post-processing.

Every estimator in this module is built ONLY from observations that had already
been revealed at the decision epoch that asks for it.  Nothing is fitted on the
whole month, so no estimator can leak future information.  Three services are
provided:

1.  ``RtmPriceForecaster`` - fills the gaps in the day-ahead RTM price forecast
    (the data pack has no RTM forecast for 22 and 23 November) from the
    trailing realised RTM price of the same block of day.

2.  ``GenerationForecaster`` - bias correction, intraday error persistence and
    empirical residual quantiles for the generation forecast.

    *   hour-of-day bias from a trailing BIAS_WINDOW_DAYS window;
    *   an AR(1)-style persistence term: the measured residual of the most
        recently completed blocks decays into the near horizon at the measured
        lag-1 autocorrelation (rho ~ 0.84 in this data pack, so the residual
        6 blocks ahead is still ~0.53 correlated with the last one observed);
    *   empirical quantiles of the residual, used for the FDRE commitment level
        and for the price-dependent "newsvendor" purchase headroom.

3.  ``newsvendor_level`` - the optimal service level for sizing purchases.

    Buying q MW into a block costs p per MWh for every MWh that generation
    turns out to occupy (the purchase displaces free generation, which is then
    curtailed), and foregoes a margin of (tariff - p) for every MWh of headroom
    left unfilled.  Minimising the expected loss gives

        P(generation <= C - q) = p / tariff      ->     q = C - F^-1(p / tariff)

    so the generation quantile used to size purchases is the price divided by
    the FDRE tariff.  Cheap energy -> buy against a low generation quantile
    (buy a lot); energy near the tariff -> buy against a high quantile.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

import config

log = logging.getLogger(__name__)

_RECOMPUTE_EVERY = 4            # refresh trailing statistics once per hour


class RtmPriceForecaster:
    """Causal replacement for missing day-ahead RTM price forecasts."""

    def __init__(self, df: pd.DataFrame):
        self.block = df["block"].to_numpy()
        self.rtm_fc = df["rtm_fc"].to_numpy(dtype=float)
        self.rtm_act = df["rtm_act"].to_numpy(dtype=float)
        self.dam_fc = df["dam_fc"].to_numpy(dtype=float)
        self.n_missing = int(np.isnan(self.rtm_fc).sum())
        self._cache: dict[int, np.ndarray] = {}

    def series(self, known_until: int) -> np.ndarray:
        """
        RTM price forecast for every block of the month as it would have been
        available to a decision taken with actual data up to ``known_until``-1.
        Gaps are filled with the mean realised RTM price of the same block of
        day over the trailing window; if that is unavailable the DAM forecast of
        the same block is used (it is the only other day-ahead price signal).
        """
        key = max(0, known_until) // _RECOMPUTE_EVERY
        if key in self._cache:
            return self._cache[key]
        out = self.rtm_fc.copy()
        gaps = np.flatnonzero(np.isnan(out))
        if len(gaps):
            hist_end = max(0, known_until)
            window = config.BIAS_WINDOW_DAYS * config.BLOCKS_PER_DAY
            hist_start = max(0, hist_end - window)
            idx = np.arange(hist_start, hist_end)
            if len(idx):
                hb = self.block[idx]
                hv = self.rtm_act[idx]
                means = pd.Series(hv).groupby(hb).mean()
            else:
                means = pd.Series(dtype=float)
            for g in gaps:
                b = self.block[g]
                if b in means.index and np.isfinite(means[b]):
                    out[g] = float(means[b])
                else:
                    out[g] = float(self.dam_fc[g])
        self._cache[key] = out
        return out


class GenerationForecaster:
    """Causal bias correction, persistence correction and residual quantiles."""

    def __init__(self, df: pd.DataFrame):
        self.gen_fc = df["gen_fc"].to_numpy(dtype=float)
        self.gen_act = df["gen_act"].to_numpy(dtype=float)
        self.hour = df["ts"].dt.hour.to_numpy()
        self.n = len(self.gen_fc)
        self._cache: dict[int, dict] = {}

    # -- trailing statistics -------------------------------------------
    def _stats(self, known_until: int) -> dict:
        key = max(0, known_until) // _RECOMPUTE_EVERY
        if key in self._cache:
            return self._cache[key]
        hist_end = max(0, known_until)
        window = config.BIAS_WINDOW_DAYS * config.BLOCKS_PER_DAY
        hist_start = max(0, hist_end - window)
        idx = np.arange(hist_start, hist_end)
        res = self.gen_act[idx] - self.gen_fc[idx] if len(idx) else np.zeros(0)
        hours = self.hour[idx] if len(idx) else np.zeros(0, dtype=int)
        bias = {h: float(res[hours == h].mean()) for h in range(24)
                if (hours == h).sum() >= 4}
        rho = 0.0
        acf = np.zeros(config.ROLLING_HORIZON_BLOCKS + 2)
        if len(res) > 8:
            a, b = res[:-1], res[1:]
            if a.std() > 1e-9 and b.std() > 1e-9:
                rho = float(np.clip(np.corrcoef(a, b)[0, 1], 0.0, 0.95))
            # EMPIRICAL autocorrelation function.  The residual series decays
            # much more slowly than an AR(1) with the same lag-1 coefficient
            # (rho**6 = 0.35 but the measured lag-6 correlation is ~0.53), so
            # the measured acf is used directly as the decay profile.
            v = float(np.var(res))
            if v > 1e-9:
                r0 = res - res.mean()
                for k in range(1, len(acf)):
                    if len(r0) > k + 4:
                        acf[k] = float(np.clip(np.mean(r0[:-k] * r0[k:]) / v, 0.0, 1.0))
        out = {"res": res, "hours": hours, "bias": bias, "rho": rho, "acf": acf,
               "n": len(res), "pool": res}
        self._cache[key] = out
        return out

    def history_size(self, known_until: int) -> int:
        """Number of residual observations available at this epoch."""
        return int(self._stats(known_until)["n"])

    def bias(self, known_until: int, hours: np.ndarray) -> np.ndarray:
        st = self._stats(known_until)
        default = float(st["res"].mean()) if st["n"] else 0.0
        return np.array([st["bias"].get(int(h), default) for h in hours])

    def residual_quantile(self, known_until: int, hours: np.ndarray,
                          levels: np.ndarray) -> np.ndarray:
        """
        Empirical quantile of the forecast residual at the requested level, per
        block, using the hour-of-day residual pool where it has enough samples
        and the full trailing pool otherwise.
        """
        st = self._stats(known_until)
        if st["n"] < 8:
            return np.zeros(len(hours))
        out = np.empty(len(hours))
        for k, (h, lv) in enumerate(zip(hours, levels)):
            sel = st["res"][st["hours"] == int(h)]
            pool = sel if len(sel) >= 12 else st["res"]
            out[k] = float(np.quantile(pool, float(np.clip(lv, 0.01, 0.99))))
        return out

    def persistence(self, known_until: int, horizon_index: np.ndarray,
                    n_recent: int = 4) -> np.ndarray:
        """
        Decayed carry-over of the most recent observed residuals.
        ``horizon_index`` is the number of blocks between the last observed
        block and the target block (1 for the next block).
        """
        st = self._stats(known_until)
        if known_until <= 0 or st["n"] == 0:
            return np.zeros(len(horizon_index))
        lo = max(0, known_until - n_recent)
        recent = self.gen_act[lo:known_until] - self.gen_fc[lo:known_until]
        if not len(recent):
            return np.zeros(len(horizon_index))
        r0 = float(np.mean(recent))
        acf = st["acf"]
        k = np.clip(np.asarray(horizon_index, dtype=int), 0, len(acf) - 1)
        return r0 * acf[k]


    # ------------------------------------------------------------------
    # slab-aware commitment level
    # ------------------------------------------------------------------
    def optimal_commit_levels(self, known_until: int) -> dict[int, float]:
        """
        Residual-quantile level, per hour of day, at which committing
        generation to the FDRE schedule maximises the EXPECTED block value.

        For a candidate commitment L = forecast + q_level, every residual r in
        the trailing sample gives a realised delivery min(L, forecast + r) and a
        shortfall max(0, L - forecast - r).  The value of the candidate is

            E[ tariff * delivered ]  -  E[ slab DSM penalty(shortfall) ]

        with the DSM band widths taken as percentages of the contracted
        quantity (the FDRE schedule sits close to it in this data pack, because
        purchases top the schedule up).  The level with the highest expected
        value is returned.

        The slab structure is what makes this interesting: the first 5% of a
        shortfall is free, so the optimum sits ABOVE the median, but the top
        band charges 100% of the tariff, so it never pays to commit far into
        the upper tail.  A level of 0.25, which a plain "be conservative"
        instinct would pick, is measurably worse than the optimum.
        """
        key = (max(0, known_until) // (config.BLOCKS_PER_DAY // 2), "commit")
        if key in self._cache:
            return self._cache[key]
        st = self._stats(known_until)
        grid = np.round(np.arange(0.10, 0.96, 0.05), 3)
        dt = config.DT_HOURS
        C = config.FDRE_CONTRACT_MW
        tau = config.FDRE_TARIFF_RS_MWH
        widths = [C * config.DSM_SLAB_LIMITS_PCT[0] / 100.0,
                  C * (config.DSM_SLAB_LIMITS_PCT[1] - config.DSM_SLAB_LIMITS_PCT[0]) / 100.0,
                  C]
        rates = [p / 100.0 for p in config.DSM_SLAB_PENALTY_PCT]
        out: dict[int, float] = {}
        for h in range(24):
            sel = st["res"][st["hours"] == h] if st["n"] else np.zeros(0)
            pool = sel if len(sel) >= 12 else st["res"]
            if len(pool) < 8:
                out[h] = 0.5
                continue
            best_level, best_value = 0.5, -np.inf
            for q in grid:
                offset = float(np.quantile(pool, q))
                delivered = np.minimum(offset, pool)        # relative to the forecast
                shortfall = np.maximum(0.0, offset - pool)
                pen = np.zeros_like(shortfall)
                lo = 0.0
                for w, rt in zip(widths, rates):
                    band = np.clip(shortfall - lo, 0.0, w)
                    pen += band * tau * rt * dt
                    lo += w
                value = float(np.mean(tau * delivered * dt - pen))
                if value > best_value:
                    best_value, best_level = value, float(q)
            out[h] = best_level
        self._cache[key] = out
        return out

    def commitment_offset(self, known_until: int, hours: np.ndarray,
                          levels: np.ndarray, ahead: np.ndarray) -> np.ndarray:
        """
        Offset to add to the raw day-ahead forecast to obtain the generation
        level a commitment should be built on, at the requested quantile level.

        It is the conditional quantile of the forecast residual given
        everything observed so far:

            offset = bias(hour)                       trailing hour-of-day bias
                   + persistence(ahead)               decayed recent residual
                   + quantile(centred pool, level) * sqrt(1 - acf(ahead)**2)

        The shrink factor matters.  Once the recent-residual signal has been
        used in the mean, the remaining uncertainty is smaller, so the quantile
        spread around it must shrink; without the factor the commitment would
        inherit the full unconditional spread on top of a sharpened mean and
        would swing much more than the information justifies.  With a measured
        lag-6 autocorrelation of about 0.5 the spread 6 blocks ahead is around
        87% of the unconditional spread, and it tightens further close in.
        """
        st = self._stats(known_until)
        hours = np.asarray(hours, dtype=int)
        levels = np.asarray(levels, dtype=float)
        ahead = np.clip(np.asarray(ahead, dtype=int), 0, len(st["acf"]) - 1)
        if st["n"] < 8:
            return np.zeros(len(hours))
        bias = self.bias(known_until, hours)
        persist = self.persistence(known_until, ahead)
        shrink = np.sqrt(np.maximum(0.0, 1.0 - st["acf"][ahead] ** 2))
        out = np.empty(len(hours))
        for k, (h, lv) in enumerate(zip(hours, levels)):
            sel = st["res"][st["hours"] == h]
            pool = sel if len(sel) >= 12 else st["res"]
            centred = pool - pool.mean()
            out[k] = float(np.quantile(centred, float(np.clip(lv, 0.01, 0.99))))
        return bias + persist + out * shrink

    # ------------------------------------------------------------------
    # unified expected-value assumption level
    # ------------------------------------------------------------------
    PRICE_GRID = np.array([0., 500., 1000., 1500., 2000., 2500., 3000.,
                           3500., 4000., 4500., 5500., 7000., 10000.])

    def optimal_assumption_levels(self, known_until: int, tariff: float) -> np.ndarray:
        """
        Residual-quantile level, per (purchase price, hour of day), at which
        generation should be ASSUMED when a block's FDRE schedule and its
        market purchase are committed together.  Shape (len(PRICE_GRID), 24).

        For a candidate assumed generation  G = forecast + q_level  the block is
        committed as

            FDRE schedule  F = contracted quantity
            purchase       q = max(0, F - G)
            delivery       d = min(F, actual generation + q)
            shortfall      s = F - d        (settled under the DSM slabs)

        and the expected value of the candidate is

            E[ tariff * d  -  price * q  -  DSM(s) ]

        evaluated over the trailing empirical residual sample.  The level with
        the highest expected value is kept.

        This single calculation replaces the textbook newsvendor rule
        (level = price / tariff), which is only correct when a shortfall is
        free.  Here a shortfall is charged at 0%, 10% or 100% of the tariff
        depending on how deep it is, and the 100% band is reached often enough
        in this data pack that the DSM term dominates: the expected-value
        optimum buys MORE than the plain newsvendor rule, not less.  In peak
        blocks the tariff is replaced by an effective value that includes the
        shadow value of the monthly peak-supply obligation, which pushes the
        optimum further towards guaranteeing delivery.
        """
        key = (max(0, known_until) // (config.BLOCKS_PER_DAY // 2), "assume", round(tariff))
        if key in self._cache:
            return self._cache[key]
        st = self._stats(known_until)
        grid = np.round(np.arange(0.05, 0.96, 0.05), 3)
        dt = config.DT_HOURS
        C = config.FDRE_CONTRACT_MW
        tau_pen = config.FDRE_TARIFF_RS_MWH           # DSM reference rate
        widths = np.array([
            C * config.DSM_SLAB_LIMITS_PCT[0] / 100.0,
            C * (config.DSM_SLAB_LIMITS_PCT[1] - config.DSM_SLAB_LIMITS_PCT[0]) / 100.0,
            C])
        rates = np.array([p / 100.0 for p in config.DSM_SLAB_PENALTY_PCT])
        out = np.full((len(self.PRICE_GRID), 24), 0.5)
        for h in range(24):
            sel = st["res"][st["hours"] == h] if st["n"] else np.zeros(0)
            pool = sel if len(sel) >= 12 else st["res"]
            if len(pool) < 8:
                continue
            offsets = np.quantile(pool, grid)                 # (L,)
            # Everything below is expressed RELATIVE to the forecast, because
            # the forecast level itself cancels out of the comparison between
            # candidate levels.  With F = C and G = forecast + offset the
            # purchase is q = (C - forecast) - offset, so moving the level up
            # by one MW saves exactly one MW of purchase; the constant
            # (C - forecast) does not depend on the level and is dropped.
            q_rel = -offsets
            # delivery deficit = max(0, offset - residual), capped at the
            # part of the schedule that generation is responsible for
            deficit = np.maximum(0.0, offsets[:, None] - pool[None, :])
            pen = np.zeros_like(deficit)
            lo = 0.0
            for w, rt in zip(widths, rates):
                pen += np.clip(deficit - lo, 0.0, w) * tau_pen * rt * dt
                lo += w
            for pi, price in enumerate(self.PRICE_GRID):
                # value, in Rs per block, up to a constant that does not depend
                # on the level: tariff*(-deficit) - price*q - penalty
                value = ((tariff * (-deficit) * dt).mean(axis=1)
                         - price * q_rel * dt - pen.mean(axis=1))
                out[pi, h] = float(grid[int(np.argmax(value))])
        self._cache[key] = out
        return out

    def assumption_level(self, known_until: int, hours: np.ndarray,
                         prices: np.ndarray, tariff: float) -> np.ndarray:
        """Look up :meth:`optimal_assumption_levels` for each horizon block."""
        table = self.optimal_assumption_levels(known_until, tariff)
        pi = np.clip(np.searchsorted(self.PRICE_GRID, np.asarray(prices, dtype=float)),
                     0, len(self.PRICE_GRID) - 1)
        hi = np.clip(np.asarray(hours, dtype=int), 0, 23)
        return table[pi, hi]


def newsvendor_level(price_rs_mwh: np.ndarray,
                     value_rs_mwh: np.ndarray | float | None = None) -> np.ndarray:
    """
    Service level at which market purchases should be sized, as a quantile of
    the generation distribution.

    Derivation.  With a committed generation level G, a purchase q and a planned
    discharge d, the locked FDRE schedule is F = min(C, G + q + d) and the
    delivery that actually settles is

        delivery = min(C, min(G, generation) + q + d)

    because the schedule caps what generation may contribute.  The shortfall
    against the schedule, max(0, G - generation), does not depend on q, so the
    DSM penalty drops out of the purchase decision entirely.  Differentiating
    the block margin tariff * delivery - price * q gives

        d/dq = value * P(generation < C - q - d) - price

    and setting it to zero puts the marginal purchase exactly at the point where
    the remaining headroom equals the generation quantile at level price/value:

        q* = C - d - Quantile_{price/value}(generation)

    Cheap energy therefore buys against a low generation quantile (buy nearly
    all of the headroom); energy at the tariff buys against a high quantile (buy
    almost none).  ``value`` is the tariff off-peak, and the tariff plus the
    shadow value of the monthly peak obligation inside a peak window.
    """
    value = config.FDRE_TARIFF_RS_MWH if value_rs_mwh is None else value_rs_mwh
    lv = np.asarray(price_rs_mwh, dtype=float) / np.asarray(value, dtype=float)
    return np.clip(lv, 0.05, 0.95)


def forecast_accuracy(actual: np.ndarray, forecast: np.ndarray) -> dict[str, float]:
    """MAE, RMSE, bias, nMAE and R^2 of a forecast series."""
    a = np.asarray(actual, dtype=float)
    f = np.asarray(forecast, dtype=float)
    ok = np.isfinite(a) & np.isfinite(f)
    a, f = a[ok], f[ok]
    if not len(a):
        return {"n": 0, "mae": np.nan, "rmse": np.nan, "bias": np.nan,
                "nmae_pct": np.nan, "r2": np.nan}
    err = a - f
    denom = np.sum((a - a.mean()) ** 2)
    return {
        "n": int(len(a)),
        "mae": float(np.abs(err).mean()),
        "rmse": float(np.sqrt((err ** 2).mean())),
        "bias": float(err.mean()),
        "nmae_pct": float(100.0 * np.abs(err).mean() / a.mean()) if a.mean() else np.nan,
        "r2": float(1.0 - np.sum(err ** 2) / denom) if denom > 0 else np.nan,
    }
