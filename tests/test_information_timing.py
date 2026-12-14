"""
Causality tests - the assignment's time-ordering rule.

Two independent checks:

1.  The guarded readers of InformationSet refuse an actual value that belongs to
    the present or the future.

2.  A perturbation test.  The month is re-simulated with the actual generation
    and the actual RTM prices of every block from a cut-off onwards replaced by
    different numbers.  Every decision taken at or before the cut-off, and every
    executed block before it, must come out bit-identical: if any of them moved,
    information from the future had leaked into them.
"""
import numpy as np
import pandas as pd
import pytest

import config
from src.information import InformationSet, LeakError
from src.simulator import Simulator
from src.strategies import MODEL_B, MODEL_C


def test_guarded_readers_refuse_present_and_future(short_dataset):
    info = InformationSet(short_dataset)
    assert info.actual_generation(10, known_until=11) == pytest.approx(
        short_dataset["gen_act"].iloc[10])
    with pytest.raises(LeakError):
        info.actual_generation(11, known_until=11)
    with pytest.raises(LeakError):
        info.actual_rtm_price(50, known_until=20)


def test_rtm_actual_price_is_never_used_as_a_forecast(short_dataset):
    info = InformationSet(short_dataset)
    idx = np.arange(100, 180)
    series = info.rtm_price(idx, known_until=100)
    actual = short_dataset["rtm_act"].to_numpy()[idx]
    # the forecast series must differ from the realised prices on most blocks
    assert np.mean(np.abs(series - actual) > 1e-9) > 0.9


def _perturb(df: pd.DataFrame, cut: int, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    out = df.copy()
    n = len(out) - cut
    gen = out["gen_act"].to_numpy().copy()
    rtm = out["rtm_act"].to_numpy().copy()
    gen[cut:] = np.clip(gen[cut:] * rng.uniform(0.2, 1.8, n), 0, 220)
    rtm[cut:] = np.clip(rtm[cut:] * rng.uniform(0.2, 2.5, n), 0, 10000)
    out["gen_act"] = gen
    out["rtm_act"] = rtm
    return out


@pytest.mark.parametrize("strategy", [MODEL_B, MODEL_C], ids=["model_B", "model_C"])
def test_future_actuals_do_not_change_earlier_decisions(short_dataset, strategy):
    cut = 2 * config.BLOCKS_PER_DAY            # start of day 3
    base = Simulator(short_dataset, strategy).run()
    pert = Simulator(_perturb(short_dataset, cut), strategy).run()

    # (a) executed blocks strictly before the cut-off are unchanged
    a = base.execution.iloc[:cut].reset_index(drop=True)
    b = pert.execution.iloc[:cut].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b, check_exact=False, atol=1e-6)

    # (b) decisions taken at or before the cut-off are unchanged.  A decision at
    #     block t may read actuals up to t-1, so every row with
    #     decision_block <= cut must be identical.
    ra = base.revisions[base.revisions["decision_block"] <= cut].reset_index(drop=True)
    rb = pert.revisions[pert.revisions["decision_block"] <= cut].reset_index(drop=True)
    pd.testing.assert_frame_equal(ra.drop(columns=["reason"]),
                                  rb.drop(columns=["reason"]),
                                  check_exact=False, atol=1e-6)

    # (c) day-ahead snapshots whose epoch is at or before the cut-off are unchanged
    from src.day_ahead import epoch_block_for_day
    for day in sorted(base.day_ahead):
        if max(0, epoch_block_for_day(day)) <= cut:
            pd.testing.assert_frame_equal(base.day_ahead[day], pert.day_ahead[day],
                                          check_exact=False, atol=1e-6)


def test_perturbation_actually_changes_something(short_dataset):
    """Guard against a vacuous causality test."""
    cut = 2 * config.BLOCKS_PER_DAY
    base = Simulator(short_dataset, MODEL_B).run()
    pert = Simulator(_perturb(short_dataset, cut), MODEL_B).run()
    after_a = base.execution.iloc[cut:]["net_revenue_rs"].sum()
    after_b = pert.execution.iloc[cut:]["net_revenue_rs"].sum()
    assert abs(after_a - after_b) > 1.0
