"""
Slab-based Deviation Settlement Mechanism (assignment section 5).

Deviation of a block is the SHORTFALL against the locked quantity, expressed as
a percentage of that locked quantity.  The penalty is charged slab by slab:
only the energy that falls inside a band pays that band's rate, and the rate is
a percentage of a reference rate (the FDRE tariff for FDRE, the actual market
price of that block for DAM and RTM).  A block with a zero locked quantity
carries no deviation.  Over-delivery is never penalised - surplus energy is
curtailed or sent to the BESS.
"""
from __future__ import annotations

import numpy as np

import config


def penalty_rs(scheduled_mwh: float, actual_mwh: float, reference_rate_rs_mwh: float) -> float:
    """
    Progressive DSM penalty, in Rs, for one block and one settlement stream.

    Worked example from the assignment brief: a 100 MW FDRE schedule with
    80 MW actually delivered over a 15-minute block at Rs 4500/MWh
    -> scheduled 25 MWh, delivered 20 MWh, shortfall 5 MWh = 20%
       0-5%  band : 1.25 MWh @   0%  = Rs     0.00
       5-10% band : 1.25 MWh @  10%  = Rs   562.50
       >10%  band : 2.50 MWh @ 100%  = Rs 11250.00
                                        -----------
                                        Rs 11812.50
    """
    s = float(scheduled_mwh)
    a = float(actual_mwh)
    if s <= config.EPS:
        return 0.0                      # zero schedule -> no deviation
    shortfall = max(0.0, s - a)
    if shortfall <= config.EPS:
        return 0.0
    limits_mwh = [s * p / 100.0 for p in config.DSM_SLAB_LIMITS_PCT]
    edges = [0.0, *limits_mwh, float("inf")]
    total = 0.0
    for i, rate_pct in enumerate(config.DSM_SLAB_PENALTY_PCT):
        lo, hi = edges[i], edges[i + 1]
        band = max(0.0, min(shortfall, hi) - lo)
        if band <= 0.0:
            continue
        total += band * reference_rate_rs_mwh * rate_pct / 100.0
    return total


def penalty_rs_vector(scheduled_mwh: np.ndarray, actual_mwh: np.ndarray,
                      reference_rate_rs_mwh: np.ndarray) -> np.ndarray:
    """Vectorised form of :func:`penalty_rs` (same slab arithmetic)."""
    s = np.asarray(scheduled_mwh, dtype=float)
    a = np.asarray(actual_mwh, dtype=float)
    r = np.asarray(reference_rate_rs_mwh, dtype=float)
    shortfall = np.maximum(0.0, s - a)
    active = s > config.EPS
    limits = [s * p / 100.0 for p in config.DSM_SLAB_LIMITS_PCT]
    edges = [np.zeros_like(s), *limits, np.full_like(s, np.inf)]
    total = np.zeros_like(s)
    for i, rate_pct in enumerate(config.DSM_SLAB_PENALTY_PCT):
        band = np.maximum(0.0, np.minimum(shortfall, edges[i + 1]) - edges[i])
        total += band * r * rate_pct / 100.0
    return np.where(active, total, 0.0)


def marginal_rate_rs_mwh(scheduled_mwh: float, delivered_mwh: float,
                         reference_rate_rs_mwh: float) -> float:
    """
    Penalty rate, Rs/MWh, that applies to the NEXT MWh of shortfall.
    Used by the optimiser and by the execution dispatch to price the last MWh
    of delivery.  Returns 0 while inside the free band.
    """
    s = float(scheduled_mwh)
    if s <= config.EPS:
        return 0.0
    shortfall_pct = 100.0 * max(0.0, s - delivered_mwh) / s
    for limit, rate in zip(config.DSM_SLAB_LIMITS_PCT, config.DSM_SLAB_PENALTY_PCT):
        if shortfall_pct < limit:
            return reference_rate_rs_mwh * rate / 100.0
    return reference_rate_rs_mwh * config.DSM_SLAB_PENALTY_PCT[-1] / 100.0


def piecewise_breakpoints(scheduled_mwh: float) -> tuple[list[float], list[float]]:
    """
    Convex piecewise-linear representation of the DSM penalty as a function of
    the shortfall, returned as (band widths in MWh, band rates as fractions of
    the reference rate).  The last band is unbounded and is given a width large
    enough to cover any physically possible shortfall (the full schedule).
    """
    s = max(0.0, float(scheduled_mwh))
    limits = [s * p / 100.0 for p in config.DSM_SLAB_LIMITS_PCT]
    widths = [limits[0]] + [limits[i] - limits[i - 1] for i in range(1, len(limits))] + [s]
    rates = [p / 100.0 for p in config.DSM_SLAB_PENALTY_PCT]
    return widths, rates
