"""
The fast matrix assembler and the declarative Pyomo statement of the same model
must agree on the optimal objective.
"""
import numpy as np
import pytest

import config
from src import pyomo_reference
from tests.test_optimiser import make_epoch

pytestmark = pytest.mark.skipif(not pyomo_reference.available(),
                                reason="pyomo is not installed")


def test_simple_epoch_agrees():
    out = pyomo_reference.cross_check(make_epoch(T=32, price=2500.0))
    assert out["relative_gap"] < 1e-6, out


def test_epoch_with_surplus_and_binaries_agrees():
    out = pyomo_reference.cross_check(make_epoch(T=32, gen=165.0, price=4000.0))
    assert out["relative_gap"] < 1e-6, out


def test_epoch_with_locks_and_dsm_bands_agrees():
    T = 32
    locked = np.zeros(T, bool)
    locked[:6] = True
    fdre = np.zeros(T)
    fdre[:6] = 125.0
    dam_locked = np.ones(T, bool)
    dam_buy = np.zeros(T)
    dam_buy[:] = 30.0
    dam_sell = np.zeros(T)
    inp = make_epoch(T=T, gen=70.0, price=2800.0, fdre_locked=locked, fdre_value=fdre,
                     dam_locked=dam_locked, dam_buy_value=dam_buy,
                     dam_sell_value=dam_sell)
    out = pyomo_reference.cross_check(inp)
    assert out["relative_gap"] < 1e-6, out


def test_epoch_with_the_peak_obligation_agrees():
    T = 48
    peak = np.zeros(T)
    peak[:16] = 1
    inp = make_epoch(T=T, gen=45.0, price=5200.0, peak_flag=peak, peak_binding=True,
                     peak_target_mwh=config.FDRE_CONTRACT_MW * config.DT_HOURS * 16 * 0.9)
    out = pyomo_reference.cross_check(inp)
    assert out["relative_gap"] < 1e-6, out
