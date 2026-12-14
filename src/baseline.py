"""
Model A - transparent rule-based baseline.

The benchmark the assignment describes: the battery "discharges at the first
shortfall and charges at the first surplus", with no valuation of stored
energy and no look-ahead beyond the block being planned.  Market participation
follows a simple, defensible price rule rather than an optimisation:

    surplus block   : charge first (up to the power limit), sell the remainder
                      of the surplus in the DAM, whose actual price is known
                      before the gate closes;
    shortfall block : discharge first (up to the power limit and the available
                      energy), then buy the remaining gap in the cheaper of the
                      two markets - but only when that price is below the FDRE
                      tariff, except in peak blocks, where the gap is always
                      bought so that the monthly peak-supply obligation can be
                      met;
    FDRE schedule   : whatever the above can actually deliver, capped at the
                      contracted quantity.

Everything the rule reads is taken from the same guarded information set used
by the optimisers, so the baseline is subject to exactly the same gate
closures, settlement and validation.
"""
from __future__ import annotations

import numpy as np

import config
from src import battery


def plan_rule_based(gen_est: np.ndarray, dam_price: np.ndarray, rtm_price: np.ndarray,
                    peak_flag: np.ndarray, soc0: float, dam_free: np.ndarray,
                    locked_dam_buy: np.ndarray | None = None,
                    locked_dam_sell: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """
    Apply the rule block by block over a horizon.

    ``dam_free`` marks the blocks whose DAM quantities may still be set.  Where
    it is False the DAM quantities are already locked and are supplied in
    ``locked_dam_buy`` / ``locked_dam_sell``: the rule must then size the FDRE
    schedule and the RTM quantities AROUND them, because a purchase that has
    already cleared still has to be delivered to FDRE.
    """
    T = len(gen_est)
    C = config.FDRE_CONTRACT_MW
    tau = config.FDRE_TARIFF_RS_MWH
    out = {k: np.zeros(T) for k in
           ("fdre", "dam_sell", "dam_buy", "rtm_sell", "rtm_buy", "ch", "ds", "soc")}
    zeros = np.zeros(T)
    locked_dam_buy = zeros if locked_dam_buy is None else np.asarray(locked_dam_buy)
    locked_dam_sell = zeros if locked_dam_sell is None else np.asarray(locked_dam_sell)
    soc = float(soc0)
    for i in range(T):
        gen = float(max(0.0, gen_est[i]))
        surplus = max(0.0, gen - C)
        ch = ds = 0.0
        if not dam_free[i]:
            out["dam_buy"][i] = float(locked_dam_buy[i])
            out["dam_sell"][i] = float(locked_dam_sell[i])
        already_bought = out["dam_buy"][i]
        if surplus > config.EPS and already_bought <= config.EPS:
            ch = min(config.BESS_MAX_CHARGE_MW, surplus, battery.max_charge_mw(soc))
            if dam_free[i]:
                out["dam_sell"][i] = max(0.0, surplus - ch)
        else:
            gap = max(0.0, C - gen - already_bought)
            if gap > config.EPS:
                ds = min(gap, battery.max_discharge_mw(soc))
            remaining = max(0.0, gap - ds)
            if remaining > config.EPS:
                p_dam, p_rtm = float(dam_price[i]), float(rtm_price[i])
                cheaper_is_dam = p_dam <= p_rtm
                price = min(p_dam, p_rtm)
                if price < tau or peak_flag[i]:
                    if cheaper_is_dam and dam_free[i]:
                        out["dam_buy"][i] = already_bought + remaining
                    else:
                        out["rtm_buy"][i] = remaining
        out["ch"][i], out["ds"][i] = ch, ds
        soc = float(np.clip(battery.soc_step(soc, ch, ds),
                            config.BESS_MIN_SOC, config.BESS_MAX_SOC))
        out["soc"][i] = soc
        buys = out["dam_buy"][i] + out["rtm_buy"][i]
        gen_to_fdre = min(max(0.0, C - buys - ds),
                          max(0.0, gen - ch - out["dam_sell"][i] - out["rtm_sell"][i]))
        out["fdre"][i] = min(C, gen_to_fdre + ds + buys)
    return out
