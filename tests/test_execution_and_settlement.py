"""Block-level execution dispatch and settlement accounting."""
import numpy as np
import pytest

import config
from src import battery
from src.execution import LockedBlock, execute_block, execute_block_greedy

C = config.FDRE_CONTRACT_MW
DT = config.DT_HOURS


def lk(**kw):
    base = dict(fdre=0.0, dam_sell=0.0, dam_buy=0.0, rtm_sell=0.0, rtm_buy=0.0)
    base.update(kw)
    return LockedBlock(**base)


@pytest.mark.parametrize("fn", [lambda *a: execute_block(*a, 0.0), execute_block_greedy],
                         ids=["lp", "greedy"])
def test_energy_balance_closes(fn):
    res = fn(95.0, 0.6, lk(fdre=C, dam_buy=40.0), 3000.0, 3200.0)
    assert res.fg + res.ch + res.sd + res.sr + res.curtailed == pytest.approx(95.0, abs=1e-6)


@pytest.mark.parametrize("fn", [lambda *a: execute_block(*a, 0.0), execute_block_greedy],
                         ids=["lp", "greedy"])
def test_no_sale_when_generation_is_below_contract(fn):
    res = fn(80.0, 0.5, lk(fdre=C, dam_sell=10.0), 5000.0, 5000.0)
    assert res.sd == 0.0 and res.sr == 0.0


@pytest.mark.parametrize("fn", [lambda *a: execute_block(*a, 0.0), execute_block_greedy],
                         ids=["lp", "greedy"])
def test_sale_limited_to_surplus(fn):
    res = fn(C + 12.0, 0.5, lk(fdre=C, dam_sell=30.0), 5000.0, 5000.0)
    assert res.sd + res.sr <= 12.0 + 1e-6


@pytest.mark.parametrize("fn", [lambda *a: execute_block(*a, 0.0), execute_block_greedy],
                         ids=["lp", "greedy"])
def test_one_direction_per_block(fn):
    res = fn(C + 20.0, 0.5, lk(fdre=C, dam_sell=10.0, dam_buy=10.0), 3000.0, 3000.0)
    assert min(res.sd + res.sr, res.bd + res.br) == 0.0


@pytest.mark.parametrize("fn", [lambda *a: execute_block(*a, 0.0), execute_block_greedy],
                         ids=["lp", "greedy"])
def test_never_charges_and_discharges_together(fn):
    res = fn(C + 40.0, 0.5, lk(fdre=C), 3000.0, 3000.0)
    assert min(res.ch, res.ds) == 0.0


@pytest.mark.parametrize("fn", [lambda *a: execute_block(*a, 0.0), execute_block_greedy],
                         ids=["lp", "greedy"])
def test_delivery_never_exceeds_contract_or_schedule(fn):
    res = fn(200.0, 1.0, lk(fdre=100.0, dam_buy=0.0), 3000.0, 3000.0)
    assert res.fdre_delivered <= 100.0 + 1e-6


def test_purchased_energy_cannot_charge_the_battery():
    res = execute_block(0.0, 0.5, lk(fdre=C, dam_buy=60.0), 1.0, 1.0, 4000.0)
    assert res.ch == 0.0                     # no generation -> nothing to charge from
    assert res.fdre_delivered == pytest.approx(60.0 + res.ds)


def test_soc_recursion_is_applied():
    res = execute_block(C + 40.0, 0.4, lk(fdre=C), 2000.0, 2000.0, 4000.0)
    assert res.soc == pytest.approx(battery.soc_step(0.4, res.ch, res.ds), abs=1e-9)


def test_water_value_drives_the_battery():
    """High water value -> hold the charge; zero water value -> spend it."""
    hold = execute_block(60.0, 0.8, lk(fdre=C, dam_buy=20.0), 1000.0, 1000.0, 9000.0)
    spend = execute_block(60.0, 0.8, lk(fdre=C, dam_buy=20.0), 1000.0, 1000.0, 0.0)
    assert spend.ds > hold.ds


def test_settlement_identity():
    res = execute_block(60.0, 0.8, lk(fdre=C, dam_buy=20.0), 3000.0, 3100.0, 1000.0)
    expect = (res.fdre_revenue_rs + res.dam_sell_rs + res.rtm_sell_rs
              - res.dam_buy_rs - res.rtm_buy_rs
              - res.dsm_fdre_rs - res.dsm_dam_rs - res.dsm_rtm_rs - res.wear_rs)
    assert res.net_revenue_rs == pytest.approx(expect, abs=1e-6)


def test_shortfall_is_reported_not_hidden():
    res = execute_block(10.0, 0.0, lk(fdre=C), 3000.0, 3000.0, 0.0)
    assert res.fdre_shortfall == pytest.approx(C - res.fdre_delivered, abs=1e-6)
    assert res.dsm_fdre_rs > 0.0
