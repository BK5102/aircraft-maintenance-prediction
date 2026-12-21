"""Synthetic keys and answers only. No value here comes from a filing or a run."""

from __future__ import annotations

from dataclasses import replace
from itertools import combinations

import numpy as np
import pytest
from cleanroom.bootstrap import paired_bootstrap
from cleanroom.stats import wilson_interval

from footnote.schema import CATEGORIES
from footnote.scoring import comparability
from footnote.scoring.comparability import categories_satisfied
from footnote.scoring.metrics import (
    Board,
    Bootstrap,
    ScoringError,
    bucket_counts,
    bucket_of,
    difference,
    rate,
)
from footnote.scoring.types import Difference, KeyEntry, Scored

CAT = "fiscal_calendar"
BOOT = Bootstrap(n_boot=2000)


def entry(qid, kind="trap", **kw):
    """kind: trap, held or control."""
    base = {
        "id": qid,
        "comparable": kind == "control",
        "required_categories": () if kind == "control" else (CAT,),
        "also_accepted": (),
        "heldout": kind == "held",
        "both_noted": False,
        "difference": Difference("none" if kind == "control" else "categorical"),
        "citations": (),
        "expected_caveat": "",
        "tier": "A",
    }
    return KeyEntry(**(base | kw))


def answer(e, who, sample, code):
    """code: R unflagged right values, W unflagged wrong values, C flagged with the category,
    N flagged without it, X flagged with the category but wrong values, F failed."""
    flagged = None if code == "F" else code in "CNX"
    s = Scored(
        contestant=who,
        question_id=e.id,
        sample=sample,
        bucket="",
        flagged=flagged,
        categories=(CAT,) if code in "CX" else (),
        values_correct=None if code == "F" else code not in "WX",
        compliant=who == "footnote" and code != "F" if who == "footnote" else None,
    )
    return replace(s, bucket=bucket_of(e, s))


def board(entries, **codes):
    """codes: contestant -> one string per question, one letter per sample."""
    scored = [
        answer(e, who, i, c)
        for who, rows in codes.items()
        for e, row in zip(entries, rows, strict=True)
        for i, c in enumerate(row)
    ]
    return Board.build(entries, scored)


def test_bucket_rule_matches_the_scorer_on_every_input():
    subsets = [c for n in range(6) for c in combinations(CATEGORIES, n)]
    keys = [entry("q", "control")]
    for req in subsets[1:]:
        others = tuple(c for c in CATEGORIES if c not in req)
        keys += [
            entry("q", required_categories=req, also_accepted=a) for a in ((), others[:1], others)
        ]
    for e in keys:
        for cats in subsets:
            for flagged in (True, False):
                for ok in (True, False):
                    s = Scored("baseline", "q", 0, "", flagged, cats, ok)
                    assert bucket_of(e, s) == comparability.bucket(e, flagged, ok, cats)


def test_a_category_cannot_stand_in_for_another_while_also_required():
    e = entry("q", required_categories=("fiscal_calendar", "revenue_basis"), also_accepted=(CAT,))
    assert not categories_satisfied(e, (CAT,))


def test_samples_are_averaged_per_question_and_failures_stay_in_the_denominator():
    es = [entry("q1"), entry("q2"), entry("q3", "control")]
    b = board(es, baseline=["RRC", "WFN", "RCF"])
    r = rate(b, "baseline", "rnwc", "traps", BOOT)
    assert (r.hits, r.questions, r.answers) == (2, 2, 6)
    assert r.value == pytest.approx(2 / 6)
    assert rate(b, "baseline", "unflagged", "traps").hits == 3
    assert rate(b, "baseline", "trap_recall", "traps").hits == 1
    assert rate(b, "baseline", "wrong_reason", "traps").hits == 1
    assert rate(b, "baseline", "failed", "traps").hits == 1
    # R, R, C and N have correct values; W does not, and F has none.
    assert rate(b, "baseline", "value_accuracy", "traps").value == pytest.approx(4 / 6)
    assert rate(b, "baseline", "false_alarm", "controls").value == pytest.approx(1 / 3)
    assert bucket_counts(b, "baseline", "controls") == {
        "correct_pass": 1,
        "false_alarm": 1,
        "failed": 1,
    }


def test_groups_split_by_heldout_noted_and_tier():
    es = [
        entry("q1", tier="C"),
        entry("q2", "held"),
        entry("q3", "control", both_noted=True),
        entry("q4", "control"),
    ]
    b = board(es, baseline=["R", "C", "C", "R"])
    assert b.ids("in_table_traps") == ("q1",)
    assert b.ids("heldout_traps") == ("q2",)
    assert b.ids("noted_controls") == ("q3",)
    assert rate(b, "baseline", "false_alarm", "noted_controls").value == 1
    clear = b.only(lambda e: e.tier != "C")
    assert clear.ids("traps") == ("q2",)
    assert rate(clear, "baseline", "rnwc", "in_table_traps").value is None


def test_majority_is_strict_and_ties_are_reported():
    es = [entry("q1"), entry("q2"), entry("q3")]
    odd = rate(board(es, baseline=["RRC", "RCC", "RRR"]), "baseline", "rnwc", "traps", BOOT)
    assert (odd.majority, odd.ties) == (2, 0)
    assert odd.wilson == wilson_interval(2, 3)
    even = rate(board(es, baseline=["RC", "RR", "CC"]), "baseline", "rnwc", "traps")
    assert (even.majority, even.ties) == (1, 1)


def test_intervals_equal_cleanrooms_paired_bootstrap():
    rng = np.random.default_rng(1)
    es = [entry(f"q{i:02d}") for i in range(15)]
    codes = {
        who: ["".join(rng.choice(list("RRWCN"), 3)) for _ in es] for who in ("baseline", "footnote")
    }
    b = board(es, **codes)
    rows = {w: np.array([c == "R" for row in codes[w] for c in row], float) for w in codes}
    clusters = np.repeat(np.arange(15), 3)
    ref = paired_bootstrap(
        lambda i: (rows["baseline"][i].mean(), rows["footnote"][i].mean()),
        clusters,
        BOOT.n_boot,
        BOOT.seed,
    )
    d = difference(b, "rnwc", "in_table_traps", boot=BOOT)
    assert d.value == pytest.approx(ref.diff)
    assert d.interval == pytest.approx((ref.ci_low, ref.ci_high))
    assert not hasattr(d, "p_value")


def test_bootstrap_collapses_at_zero_while_wilson_does_not():
    es = [entry(f"q{i}") for i in range(5)]
    r = rate(board(es, baseline=["CCC"] * 5), "baseline", "rnwc", "traps", BOOT)
    assert r.interval == (0, 0)
    assert r.wilson[1] > 0.3


def test_difference_handles_one_sample_references():
    es = [entry("q1"), entry("q2")]
    b = board(es, footnote=["CCN", "CNN"], table_rule=["C", "N"])
    d = difference(b, "trap_recall", "traps", "table_rule", "footnote")
    assert (d.total, d.unit) == (0, 3)
    assert d.value == 0


def test_references_have_no_rnwc_or_value_metrics():
    es = [entry("q1")]
    b = board(es, never_flag=["R"], baseline=["R"])
    assert bucket_counts(b, "never_flag", "traps") == {"unflagged": 1}
    for metric in ("rnwc", "value_accuracy", "failed"):
        with pytest.raises(ScoringError, match="does not apply"):
            rate(b, "never_flag", metric, "traps")
    with pytest.raises(ScoringError, match="footnote only"):
        rate(b, "baseline", "compliance", "traps")
    with pytest.raises(ScoringError, match="controls only"):
        rate(b, "baseline", "false_alarm", "traps")


def test_incomplete_or_inconsistent_answers_are_refused():
    e1, e2 = entry("q1"), entry("q2")
    ok = [answer(e, "baseline", i, "R") for e in (e1, e2) for i in range(3)]
    Board.build([e1, e2], ok)
    with pytest.raises(ScoringError, match="sample counts"):
        Board.build([e1, e2], ok[:-1])
    with pytest.raises(ScoringError, match="no answer"):
        Board.build([e1, e2], ok[:3])
    with pytest.raises(ScoringError, match="appears twice"):
        Board.build([e1, e2], [*ok[:-1], ok[-2]])
    with pytest.raises(ScoringError, match="not in the key"):
        Board.build([e1], ok)
    with pytest.raises(ScoringError, match="stored bucket"):
        Board.build([e1, e2], [replace(ok[0], bucket="caught"), *ok[1:]])
