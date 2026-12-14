"""
BESS energy model, wear cost and performance metrics.

State of charge recursion (assignment section 5):

    SoC(t) = SoC(t-1) + [ eta * E_ch(t) - E_dis(t) / eta ] / Q_bess

with E_ch, E_dis in MWh (= MW * TIME_BLOCK_MIN / 60), eta = BESS_EFFICIENCY
applied once on each leg, and Q_bess = BESS_CAPACITY_MWH.

Consequence used throughout the optimiser: delivering 1 MWh out of the battery
consumes 1/eta MWh of stored energy, which itself required 1/eta**2 = 1.1565
MWh of charged (generated) energy.  The round-trip efficiency is therefore
eta**2 = 86.49%.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

import config


def soc_step(soc_prev: float, charge_mw: float, discharge_mw: float) -> float:
    """One block of the SoC recursion.  Powers in MW, SoC as a fraction."""
    e_ch = charge_mw * config.DT_HOURS
    e_dis = discharge_mw * config.DT_HOURS
    delta = (config.BESS_EFFICIENCY * e_ch - e_dis / config.BESS_EFFICIENCY) / config.BESS_CAPACITY_MWH
    return soc_prev + delta


def soc_trajectory(charge_mw: np.ndarray, discharge_mw: np.ndarray, soc_initial: float) -> np.ndarray:
    """Vectorised SoC path; element i is the SoC *after* block i."""
    e_ch = np.asarray(charge_mw, dtype=float) * config.DT_HOURS
    e_dis = np.asarray(discharge_mw, dtype=float) * config.DT_HOURS
    delta = (config.BESS_EFFICIENCY * e_ch - e_dis / config.BESS_EFFICIENCY) / config.BESS_CAPACITY_MWH
    return soc_initial + np.cumsum(delta)


def max_charge_mw(soc_prev: float) -> float:
    """Charging power that neither exceeds the power limit nor overfills the pack."""
    headroom_mwh = max(0.0, (config.BESS_MAX_SOC - soc_prev) * config.BESS_CAPACITY_MWH)
    by_energy = headroom_mwh / (config.BESS_EFFICIENCY * config.DT_HOURS)
    return float(min(config.BESS_MAX_CHARGE_MW, max(0.0, by_energy)))


def max_discharge_mw(soc_prev: float) -> float:
    """Discharging power that neither exceeds the power limit nor empties past SoC_min."""
    available_mwh = max(0.0, (soc_prev - config.BESS_MIN_SOC) * config.BESS_CAPACITY_MWH)
    by_energy = available_mwh * config.BESS_EFFICIENCY / config.DT_HOURS
    return float(min(config.BESS_MAX_DISCHARGE_MW, max(0.0, by_energy)))


def wear_cost_rs(charge_mwh: float | np.ndarray, discharge_mwh: float | np.ndarray) -> float | np.ndarray:
    """
    Battery wear (degradation) cost in Rs.

    Default basis: BESS_WEAR_COST_RS_PER_MWH charged against DISCHARGED energy
    (throughput measured at the battery terminals).  With WEAR_ON_CHARGE_LEG
    the same total is split evenly over the charge and the discharge leg, which
    is the convention some OEM warranties use.  This is an ASSUMED parameter -
    it is not part of the company data pack - and it is swept in the
    sensitivity analysis.
    """
    rate = config.BESS_WEAR_COST_RS_PER_MWH
    if config.WEAR_ON_CHARGE_LEG:
        return 0.5 * rate * (np.asarray(charge_mwh) + np.asarray(discharge_mwh))
    return rate * np.asarray(discharge_mwh)


@dataclass
class BatteryMetrics:
    """Monthly BESS performance summary (assignment section 9 'BESS use')."""
    charge_energy_mwh: float = 0.0
    discharge_energy_mwh: float = 0.0
    throughput_mwh: float = 0.0
    equivalent_full_cycles: float = 0.0
    round_trip_losses_mwh: float = 0.0
    soc_mean: float = 0.0
    soc_min: float = 0.0
    soc_max: float = 0.0
    soc_final: float = 0.0
    wear_cost_rs: float = 0.0
    peak_discharge_mwh: float = 0.0
    peak_discharge_share: float = 0.0
    charge_blocks: int = 0
    discharge_blocks: int = 0
    extras: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "extras"}
        d.update(self.extras)
        return d


def summarise(charge_mw: np.ndarray, discharge_mw: np.ndarray, soc: np.ndarray,
              peak_flag: np.ndarray) -> BatteryMetrics:
    """
    Battery KPIs.

    Equivalent full cycles (EFC) definition used in this project:

        EFC = total DISCHARGED energy at the battery terminals (MWh)
              / BESS_CAPACITY_MWH

    i.e. one equivalent full cycle is one full usable-capacity discharge.  The
    same definition is applied to the baseline and to every optimiser so the
    comparison is like for like.  Round-trip losses are the difference between
    energy taken from generation and energy returned to the plant:
    E_ch - E_dis  is not the loss; the loss is
        (1 - eta) * E_ch  +  (1/eta - 1) * E_dis
    which is exactly  E_ch - E_dis  only when the SoC returns to its start.
    """
    e_ch = np.asarray(charge_mw, dtype=float) * config.DT_HOURS
    e_dis = np.asarray(discharge_mw, dtype=float) * config.DT_HOURS
    pk = np.asarray(peak_flag).astype(bool)
    losses = (1.0 - config.BESS_EFFICIENCY) * e_ch.sum() + (1.0 / config.BESS_EFFICIENCY - 1.0) * e_dis.sum()
    m = BatteryMetrics(
        charge_energy_mwh=float(e_ch.sum()),
        discharge_energy_mwh=float(e_dis.sum()),
        throughput_mwh=float(e_ch.sum() + e_dis.sum()),
        equivalent_full_cycles=float(e_dis.sum() / config.BESS_CAPACITY_MWH),
        round_trip_losses_mwh=float(losses),
        soc_mean=float(np.mean(soc)) if len(soc) else 0.0,
        soc_min=float(np.min(soc)) if len(soc) else 0.0,
        soc_max=float(np.max(soc)) if len(soc) else 0.0,
        soc_final=float(soc[-1]) if len(soc) else 0.0,
        wear_cost_rs=float(wear_cost_rs(e_ch.sum(), e_dis.sum())),
        peak_discharge_mwh=float(e_dis[pk].sum()),
        charge_blocks=int((np.asarray(charge_mw) > config.EPS).sum()),
        discharge_blocks=int((np.asarray(discharge_mw) > config.EPS).sum()),
    )
    m.peak_discharge_share = float(m.peak_discharge_mwh / m.discharge_energy_mwh) if m.discharge_energy_mwh > 0 else 0.0
    return m
