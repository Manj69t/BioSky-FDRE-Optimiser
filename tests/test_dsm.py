"""DSM slab arithmetic, including the worked example from the brief."""
import numpy as np
import pytest

import config
from src import dsm

DT = config.DT_HOURS


def pen(sched_mw, actual_mw, rate=config.FDRE_TARIFF_RS_MWH):
    return dsm.penalty_rs(sched_mw * DT, actual_mw * DT, rate)


def test_worked_example_from_the_brief():
    # 100 MW scheduled, 80 MW delivered, 15-minute block, Rs 4500/MWh
    assert pen(100, 80) == pytest.approx(11812.50, abs=1e-6)


def test_zero_deviation_is_free():
    assert pen(100, 100) == 0.0
    assert pen(140, 140) == 0.0


def test_exactly_five_percent_is_free():
    assert pen(100, 95) == pytest.approx(0.0, abs=1e-9)


def test_exactly_ten_percent_charges_only_the_second_band():
    # 2.5 MWh scheduled deviation: 1.25 MWh free + 1.25 MWh at 10% of 4500
    assert pen(100, 90) == pytest.approx(1.25 * 450.0, abs=1e-6)


def test_fifteen_percent():
    # bands: 1.25 free, 1.25 @ 450, 1.25 @ 4500
    assert pen(100, 85) == pytest.approx(1.25 * 450 + 1.25 * 4500, abs=1e-6)


def test_twenty_percent_matches_the_brief():
    assert pen(100, 80) == pytest.approx(11812.50, abs=1e-6)


def test_complete_delivery_failure():
    # 25 MWh scheduled, nothing delivered
    expected = 1.25 * 0.0 + 1.25 * 450.0 + 22.5 * 4500.0
    assert pen(100, 0) == pytest.approx(expected, abs=1e-6)


def test_zero_schedule_carries_no_penalty():
    assert pen(0, 0) == 0.0
    assert pen(0, 50) == 0.0


def test_over_delivery_is_never_penalised():
    assert pen(100, 120) == 0.0


def test_penalty_is_monotone_and_convex_in_the_shortfall():
    xs = np.linspace(0, 100, 51)
    ys = np.array([pen(100, 100 - x) for x in xs])
    assert np.all(np.diff(ys) >= -1e-9)
    assert np.all(np.diff(ys, 2) >= -1e-6)


def test_market_streams_use_the_block_price_as_reference():
    assert pen(100, 80, rate=2000.0) == pytest.approx(11812.50 * 2000 / 4500, abs=1e-6)


def test_vector_matches_scalar():
    s = np.array([25.0, 25.0, 0.0, 10.0])
    a = np.array([20.0, 25.0, 0.0, 0.0])
    r = np.full(4, 4500.0)
    got = dsm.penalty_rs_vector(s, a, r)
    want = [dsm.penalty_rs(si, ai, ri) for si, ai, ri in zip(s, a, r)]
    assert np.allclose(got, want)


def test_piecewise_breakpoints_reproduce_the_penalty():
    sched = 25.0
    widths, rates = dsm.piecewise_breakpoints(sched)
    for shortfall in (0.0, 1.0, 1.25, 2.0, 2.5, 5.0, 12.0, 25.0):
        total, lo = 0.0, 0.0
        for w, rt in zip(widths, rates):
            band = max(0.0, min(shortfall, lo + w) - lo)
            total += band * config.FDRE_TARIFF_RS_MWH * rt
            lo += w
        assert total == pytest.approx(
            dsm.penalty_rs(sched, sched - shortfall, config.FDRE_TARIFF_RS_MWH), abs=1e-6)


def test_marginal_rate_steps_through_the_slabs():
    s = 25.0
    assert dsm.marginal_rate_rs_mwh(s, s, 4500.0) == 0.0
    assert dsm.marginal_rate_rs_mwh(s, s * 0.93, 4500.0) == pytest.approx(450.0)
    assert dsm.marginal_rate_rs_mwh(s, s * 0.85, 4500.0) == pytest.approx(4500.0)
