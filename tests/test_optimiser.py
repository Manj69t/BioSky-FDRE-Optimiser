"""Formulation checks on the epoch model itself."""
import numpy as np
import pytest

import config
from src.optimisation import EpochInput, solve_epoch


def make_epoch(T=48, gen=80.0, price=3000.0, soc0=0.5, peak=False, **kw):
    g = np.full(T, float(gen))
    p = np.full(T, float(price))
    base = dict(
        t0=0, gen_central=g, gen_commit=g.copy(), gen_headroom=g.copy(),
        gen_sell=g.copy(), gen_peak_safe=g.copy(),
        dam_price=p, rtm_price=p.copy(),
        peak_flag=np.full(T, 1 if peak else 0),
        soc0=soc0,
        last_block_of_day=np.zeros(T),
        fdre_locked=np.zeros(T, bool), fdre_value=np.zeros(T),
        dam_locked=np.zeros(T, bool), dam_sell_value=np.zeros(T),
        dam_buy_value=np.zeros(T),
        rtm_locked=np.zeros(T, bool), rtm_sell_value=np.zeros(T),
        rtm_buy_value=np.zeros(T),
        peak_target_mwh=0.0, peak_binding=False,
    )
    base.update(kw)
    return EpochInput(**base)


def test_solves_and_respects_the_contract_cap():
    sol = solve_epoch(make_epoch())
    assert sol.status == "optimal"
    assert sol.x["fd"].max() <= config.FDRE_CONTRACT_MW + 1e-6


def test_buys_when_cheap_and_not_when_dear():
    cheap = solve_epoch(make_epoch(price=1000.0), want_water_value=False)
    dear = solve_epoch(make_epoch(price=9000.0), want_water_value=False)
    assert cheap.x["bd"].sum() + cheap.x["br"].sum() > 0
    assert dear.x["bd"].sum() + dear.x["br"].sum() == pytest.approx(0.0, abs=1e-6)


def test_no_sale_without_surplus():
    sol = solve_epoch(make_epoch(gen=80.0, price=9000.0), want_water_value=False)
    assert sol.x["sd"].sum() + sol.x["sr"].sum() == pytest.approx(0.0, abs=1e-6)


def test_sale_is_capped_by_surplus():
    T = 24
    inp = make_epoch(T=T, gen=160.0, price=9000.0)
    sol = solve_epoch(inp, want_water_value=False)
    assert np.all(sol.x["sd"] + sol.x["sr"] <= 20.0 + 1e-6)


def test_never_buys_and_sells_in_the_same_block():
    sol = solve_epoch(make_epoch(gen=170.0, price=4000.0), want_water_value=False)
    sells = sol.x["sd"] + sol.x["sr"]
    buys = sol.x["bd"] + sol.x["br"]
    assert np.all(np.minimum(sells, buys) <= 1e-6)


def test_never_charges_and_discharges_in_the_same_block():
    sol = solve_epoch(make_epoch(gen=170.0, price=2000.0), want_water_value=False)
    assert np.all(np.minimum(sol.x["ch"], sol.x["ds"]) <= 1e-6)


def test_soc_stays_inside_the_window_and_follows_the_recursion():
    sol = solve_epoch(make_epoch(gen=170.0, price=1000.0, soc0=0.2), want_water_value=False)
    soc = sol.x["soc"]
    assert soc.min() >= -1e-9 and soc.max() <= 1.0 + 1e-9
    prev = np.concatenate([[0.2], soc[:-1]])
    expect = prev + (config.BESS_EFFICIENCY * sol.x["ch"] * config.DT_HOURS
                     - sol.x["ds"] * config.DT_HOURS / config.BESS_EFFICIENCY
                     ) / config.BESS_CAPACITY_MWH
    assert np.allclose(expect, soc, atol=1e-8)


def test_battery_arbitrages_a_price_spread():
    T = 96
    p = np.full(T, 1000.0)
    p[40:56] = 9000.0
    inp = make_epoch(T=T, gen=80.0, soc0=0.5, dam_price=p, rtm_price=p.copy())
    sol = solve_epoch(inp, want_water_value=False)
    # charges before the spike, discharges into it
    assert sol.x["ch"][:40].sum() > 0
    assert sol.x["ds"][40:56].sum() > sol.x["ds"][:40].sum()


def test_locked_fdre_schedule_is_not_rewritten():
    """
    A locked FDRE schedule that cannot be met must stay at its locked value and
    surface as a shortfall; the optimiser must not quietly lower it.  The DAM is
    locked at zero here, so the gap cannot be bought away.
    """
    T = 24
    locked = np.zeros(T, bool)
    locked[:6] = True
    value = np.zeros(T)
    value[:6] = 120.0
    inp = make_epoch(T=T, gen=30.0, fdre_locked=locked, fdre_value=value,
                     dam_locked=np.ones(T, bool), rtm_locked=locked.copy(),
                     soc0=0.0)
    sol = solve_epoch(inp, want_water_value=False)
    assert np.allclose(sol.fdre_schedule[:6], 120.0)
    # only generation is available, so delivery is capped well below the schedule
    assert sol.x["fd"][:6].max() <= 30.0 + 1e-6


def test_peak_obligation_forces_purchases():
    T = 48
    peak = np.zeros(T)
    peak[:16] = 1
    target = config.FDRE_CONTRACT_MW * config.DT_HOURS * 16 * 0.9
    free = make_epoch(T=T, gen=40.0, price=9000.0, peak_flag=peak)
    bound = make_epoch(T=T, gen=40.0, price=9000.0, peak_flag=peak,
                       peak_target_mwh=target, peak_binding=True)
    a = solve_epoch(free, want_water_value=False)
    b = solve_epoch(bound, want_water_value=False)
    assert (b.x["bd"] + b.x["br"])[:16].sum() > (a.x["bd"] + a.x["br"])[:16].sum()


def test_water_value_is_positive_and_bounded():
    sol = solve_epoch(make_epoch(price=3000.0, soc0=0.5))
    assert sol.water_value_rs_mwh >= -1e-6
    ceiling = config.FDRE_TARIFF_RS_MWH / config.BESS_EFFICIENCY
    assert sol.water_value_rs_mwh <= ceiling + 1e-6


def test_water_value_matches_a_direct_finite_difference():
    """The reported water value must equal d(profit)/d(stored MWh)."""
    probe = config.WATER_VALUE_PROBE_MWH / config.BESS_CAPACITY_MWH
    base = solve_epoch(make_epoch(price=2500.0, soc0=0.40))
    up = solve_epoch(make_epoch(price=2500.0, soc0=0.40 + probe),
                     want_water_value=False)
    direct = (up.objective - base.objective) / config.WATER_VALUE_PROBE_MWH
    assert base.water_value_rs_mwh == pytest.approx(direct, rel=0.02, abs=5.0)
