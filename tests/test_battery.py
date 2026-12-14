"""BESS energy model and metrics."""
import numpy as np
import pytest

import config
from src import battery


def test_soc_step_matches_the_brief_formula():
    soc = battery.soc_step(0.5, charge_mw=20.0, discharge_mw=0.0)
    expected = 0.5 + (config.BESS_EFFICIENCY * 20.0 * config.DT_HOURS) / config.BESS_CAPACITY_MWH
    assert soc == pytest.approx(expected)


def test_discharge_consumes_more_stored_energy_than_it_delivers():
    soc = battery.soc_step(0.9, 0.0, 20.0)
    delivered = 20.0 * config.DT_HOURS
    consumed = (0.9 - soc) * config.BESS_CAPACITY_MWH
    assert consumed == pytest.approx(delivered / config.BESS_EFFICIENCY)


def test_round_trip_efficiency_is_eta_squared():
    assert config.ROUND_TRIP_EFFICIENCY == pytest.approx(0.8649, abs=1e-9)
    soc0 = 0.2
    mwh_in = 10.0
    soc1 = soc0 + config.BESS_EFFICIENCY * mwh_in / config.BESS_CAPACITY_MWH
    out = (soc1 - soc0) * config.BESS_CAPACITY_MWH * config.BESS_EFFICIENCY
    assert out / mwh_in == pytest.approx(config.ROUND_TRIP_EFFICIENCY)


def test_power_limits_respect_the_pack_state():
    assert battery.max_charge_mw(1.0) == 0.0
    assert battery.max_discharge_mw(0.0) == 0.0
    assert battery.max_charge_mw(0.0) == config.BESS_MAX_CHARGE_MW
    assert battery.max_discharge_mw(1.0) == config.BESS_MAX_DISCHARGE_MW
    # nearly full: charging is limited by the remaining headroom, not the rating
    soc = 1.0 - 0.5 / config.BESS_CAPACITY_MWH
    assert battery.max_charge_mw(soc) < config.BESS_MAX_CHARGE_MW


def test_trajectory_matches_repeated_steps():
    rng = np.random.default_rng(0)
    ch = rng.uniform(0, 20, 50)
    ds = np.zeros(50)
    traj = battery.soc_trajectory(ch, ds, 0.0)
    soc = 0.0
    for i in range(50):
        soc = battery.soc_step(soc, ch[i], ds[i])
        assert traj[i] == pytest.approx(soc)


def test_equivalent_full_cycles_definition():
    n = 40
    ds = np.zeros(n)
    ds[:] = config.BESS_CAPACITY_MWH / (n * config.DT_HOURS)
    m = battery.summarise(np.zeros(n), ds, np.full(n, 0.5), np.zeros(n))
    assert m.equivalent_full_cycles == pytest.approx(1.0)


def test_wear_cost_basis():
    mwh = 10.0
    assert battery.wear_cost_rs(0.0, mwh) == pytest.approx(
        config.BESS_WEAR_COST_RS_PER_MWH * mwh)
