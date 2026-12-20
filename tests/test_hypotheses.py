"""Boundary tests for the pre-registered rules, on invented counts."""

from __future__ import annotations

import pytest

from footnote.scoring.hypotheses import (
    H1_CAUTION,
    all_hold,
    h1,
    h2_alarms_hold,
    h2_checks,
    h2_rnwc_holds,
    h2_values_hold,
    h3_holds,
    judge_h1,
    judge_h2,
    judge_h3,
)
from tests.test_metrics import BOOT, board, entry


def test_h1_at_exactly_thirty_percent():
    assert h1(9, 10, 3).supported is True
    assert h1(8, 10, 3).supported is False
    # 19 traps and 3 samples: 30% is 17.1 answers.
    assert h1(18, 19, 3).supported is True
    assert h1(17, 19, 3).supported is False
    assert h1(0, 0, 3).supported is None


def test_h1_wording_follows_the_interval():
    assert H1_CAUTION in h1(12, 10, 3, low_answers=8.9, high_answers=20).wording
    assert H1_CAUTION not in h1(12, 10, 3, low_answers=9, high_answers=20).wording
    assert "not ruled out" in h1(8, 10, 3, low_answers=3, high_answers=9).wording
    assert "below 30%" in h1(2, 10, 3, low_answers=0, high_answers=5).wording


@pytest.mark.parametrize("samples", [1, 3])
@pytest.mark.parametrize("questions", [7, 15])
def test_margins_are_exact_two_questions_gained_one_lost(samples, questions):
    k = samples
    assert h2_rnwc_holds(20, 20 - 2 * k, questions, k) is True  # D119
    assert h2_rnwc_holds(20, 20 - 2 * k + 1, questions, k) is False
    assert h2_values_hold(20, 20 - k, questions, k) is True
    assert h2_values_hold(20, 20 - k - 1, questions, k) is False
    assert h2_alarms_hold(2, 2 + k, questions, k) is True
    assert h2_alarms_hold(2, 3 + k, questions, k) is False


def test_rounded_rates_would_get_the_boundary_wrong():
    # Why the rules use whole answers: the same two-question drop, done with rates, fails.
    assert 10 / 45 - 4 / 45 < 6 / 45
    assert h2_rnwc_holds(10, 4, 15, 3) is True


def test_empty_groups_are_not_evaluable():
    assert h2_rnwc_holds(0, 0, 0, 3) is None
    assert h3_holds(0, 0, 0) is None
    assert all_hold(True, None) is None
    assert all_hold(False, None) is False
    assert all_hold(True, True) is True


def test_h3_needs_strictly_more():
    assert h3_holds(5, 6, 4) is True
    assert h3_holds(5, 5, 4) is False


def keyed():
    return [entry("q1"), entry("q2"), entry("q3", "held"), entry("q4", "control")]


def test_h1_uses_all_traps_and_h2_only_in_table_ones():
    b = board(keyed(), baseline=["CCC", "RCC", "RRR", "RRR"], footnote=["CCC", "CCC", "CCC", "RRR"])
    assert judge_h1(b, BOOT).supported is True  # 4 of 9; in-table alone would be 1 of 6
    assert [v.supported for v in judge_h2(b)] == [False, True, True, False]
    assert judge_h3(b).supported is True


def test_h2_fails_when_footnote_flags_everything():
    es = [*keyed()[:2], entry("q4", "control"), entry("q5", "control")]
    b = board(es, baseline=["RRR", "RRR", "RRR", "RRR"], footnote=["CCC"] * 4)
    assert [v.supported for v in judge_h2(b)] == [True, True, False, False]


def test_wrong_values_alone_no_longer_pass_h2():
    # Two questions of lower RNWC from wrong figures cost two questions of value accuracy (D119).
    es = [entry("q1"), entry("q2"), entry("q3"), entry("q4", "control")]
    b = board(es, baseline=["RRR"] * 4, footnote=["WWW", "WWW", "RRR", "RRR"])
    assert [v.supported for v in judge_h2(b)] == [True, False, True, False]


def test_h2_can_pass_partly_on_wrong_values_and_the_check_says_so():
    es = [entry("q1"), entry("q2"), entry("q3"), entry("q4", "control")]
    b = board(es, baseline=["RRR"] * 4, footnote=["WWW", "CCC", "RRR", "RRR"])
    assert judge_h2(b)[3].supported is True
    checks = h2_checks(b)
    assert checks.unflagged_also_fell is False
    assert checks.holds_with_failures_against_footnote is True


def test_h2_can_pass_partly_on_lost_answers_and_the_check_says_so():
    es = [entry("q1"), entry("q2"), entry("q3"), entry("q4", "control")]
    b = board(es, baseline=["RRR"] * 4, footnote=["FFF", "CCC", "RRR", "RRR"])
    assert judge_h2(b)[3].supported is True
    assert h2_checks(b).holds_with_failures_against_footnote is False


def test_agents_need_equal_sample_counts():
    b = board(keyed(), baseline=["R"] * 4, footnote=["RRR"] * 4)
    with pytest.raises(ValueError, match="different sample counts"):
        judge_h2(b)


def test_h2_is_not_testable_when_the_baseline_rarely_errs():
    # One question of baseline error cannot fall by two (D120).
    es = [entry("q1"), entry("q2"), entry("q4", "control")]
    b = board(es, baseline=["RRR", "CCC", "RRR"], footnote=["CCC", "CCC", "RRR"])
    h21, h2 = judge_h2(b)[0], judge_h2(b)[3]
    assert h2.supported is False and h2.label == "not supported (not testable)"
    assert "Read H1 first" in h2.wording and h21.label == "not supported (not testable)"
    tested = board(es, baseline=["RRR", "RRR", "RRR"], footnote=["RRR", "RRR", "RRR"])
    assert judge_h2(tested)[3].label == "not supported"
