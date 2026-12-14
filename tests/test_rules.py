"""
Contractual-rule compliance of a real simulation, checked by the independent
validator on the written output frames.
"""
import pytest

import config
from src.simulator import Simulator
from src.strategies import MODEL_A, MODEL_B, MODEL_C
from src.validation import validate


@pytest.fixture(scope="module", params=[MODEL_A, MODEL_B, MODEL_C],
                ids=["model_A", "model_B", "model_C"])
def run(request, short_dataset):
    res = Simulator(short_dataset, request.param).run()
    rep = validate(res.execution, res.day_ahead, res.revisions, short_dataset,
                   res.final_schedule)
    return res, rep, short_dataset


def test_zero_violations(run):
    res, rep, _ = run
    failures = [(c.rule, c.violations, c.max_error) for c in rep.checks if c.violations]
    assert not failures, failures


def test_every_check_examined_something(run):
    """
    A check that examines nothing passes trivially.  Only checks that can
    legitimately have no subject on a short window are allowed to be empty, and
    they must still report zero violations.
    """
    _, rep, _ = run
    allowed = {"Revision log gate closures",
               "Obligation 4b - surplus is not sold and charged at the same time",
               "FDRE revision respects the 6-block lock",
               "RTM sell revision respects the 6-block lock",
               "RTM buy revision respects the 6-block lock"}
    empty = [c.rule for c in rep.checks if c.blocks_checked == 0]
    assert set(empty) <= allowed, empty
    assert all(c.violations == 0 for c in rep.checks if c.blocks_checked == 0)
    # the core obligations must always have examined real blocks
    core = [c for c in rep.checks if c.rule.startswith("Obligation 1")
            or c.rule.startswith("Obligation 2 ") or c.rule.startswith("Obligation 3")
            or c.rule.startswith("Obligation 5")]
    assert core and all(c.blocks_checked > 0 for c in core)


def test_revision_log_respects_the_six_block_lock(run):
    res, _, _ = run
    rev = res.revisions
    if not len(rev):
        pytest.skip("no revisions")
    gap = rev["target_block"] - rev["decision_block"]
    assert gap.min() >= config.FDRE_LOCK_BLOCKS


def test_no_dam_revision_after_the_lock(run):
    res, _, _ = run
    assert not res.revisions["item"].isin(["DAM sell", "DAM buy"]).any()


def test_day_ahead_files_cover_every_day(run):
    res, _, df = run
    assert sorted(res.day_ahead) == list(range(len(df) // config.BLOCKS_PER_DAY))


def test_soc_carries_over_between_days(run):
    res, _, df = run
    soc = res.execution["bess_soc_actual"].to_numpy()
    for day in range(1, len(df) // config.BLOCKS_PER_DAY):
        boundary = day * config.BLOCKS_PER_DAY
        assert abs(soc[boundary - 1] - soc[boundary]) < 0.2  # continuous, not reset to 1.0


def test_peak_obligation_is_met(run):
    res, _, _ = run
    ratio = res.extras["peak_delivered_mwh"] / res.extras["peak_contract_mwh"]
    assert ratio > config.PEAK_SUPPLY_MIN_RATIO, ratio
