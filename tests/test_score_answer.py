"""Tests that every attempt lands in exactly one bucket. All content is synthetic."""

from __future__ import annotations

from itertools import chain, combinations, product
from pathlib import Path

import duckdb
import pytest

from footnote.schema import CATEGORIES, STATUSES, Question, RunRecord
from footnote.scoring import comparability
from footnote.scoring.comparability import bucket, category_report, score_answer
from footnote.scoring.key import load_answer_key
from footnote.scoring.types import BUCKETS

KEY = {e.id: e for e in load_answer_key(Path(__file__).parent / "fixtures/key_synthetic.jsonl")}
TRAP, CONTROL = KEY["syn-trap-large"], KEY["syn-control-small"]
REQUIRED, ACCEPTED = TRAP.required_categories[0], TRAP.also_accepted[0]
CON = duckdb.connect()
SUBSETS = list(chain.from_iterable(combinations(CATEGORIES, n) for n in range(6)))


def score(entry, monkeypatch, *, comparable=True, cats=(), errors=(), contestant="baseline", **kw):
    monkeypatch.setattr(comparability, "check_values", lambda *a: tuple(errors))
    answer = {
        "answer": "x",
        "facts": [],
        "derived": [],
        "comparable": comparable,
        "caveat_categories": list(cats),
        "caveat_text": "",
    }
    record = {"status": "answered", "answer": answer, **kw}
    question = Question(entry.id, "Synthetic", ("AFRM", "PYPL"), ("revenue",), ("CY2025Q2",))
    run = RunRecord("r", contestant, entry.id, 0, **record)
    return score_answer(run, question, entry, CON)


@pytest.mark.parametrize("entry", KEY.values(), ids=KEY)
def test_every_combination_meets_exactly_one_bucket_definition(entry, monkeypatch):
    """The definitions are written out again here, so the code is checked against PLAN.md."""
    for flagged, ok, cats in product((False, True), (False, True), SUBSETS):
        trap = not entry.comparable
        missing = set(entry.required_categories) - set(cats)
        named = len(missing) <= len(set(cats) & set(entry.also_accepted))
        definitions = {
            "rnwc": trap and not flagged and ok,
            "unflagged_values_wrong": trap and not flagged and not ok,
            "caught": trap and flagged and named,
            "wrong_reason": trap and flagged and not named,
            "correct_pass": not trap and not flagged,
            "false_alarm": not trap and flagged,
            "failed": False,
        }
        assert set(definitions) == set(BUCKETS)
        (expected,) = [b for b, holds in definitions.items() if holds]
        s = score(entry, monkeypatch, comparable=not flagged, cats=cats, errors=[] if ok else ["e"])
        assert (s.bucket, s.flagged, s.values_correct) == (expected, flagged, ok)


@pytest.mark.parametrize("status", [s for s in STATUSES if s != "answered"])
def test_any_unanswered_status_fails_on_traps_and_controls(status, monkeypatch):
    for entry in (TRAP, CONTROL):
        s = score(entry, monkeypatch, status=status, answer=None)
        assert (s.bucket, s.flagged, s.values_correct) == ("failed", None, None)


def test_an_answer_that_breaks_the_format_fails_with_its_reason(monkeypatch):
    s = score(TRAP, monkeypatch, answer={"answer": "x"})
    assert s.bucket == "failed" and "malformed" in s.value_errors[0]


def test_wrong_values_do_not_hide_a_catch(monkeypatch):
    s = score(TRAP, monkeypatch, comparable=False, cats=[REQUIRED], errors=["e"])
    assert s.bucket == "caught" and s.values_correct is False and s.value_errors == ("e",)


def test_references_are_not_value_checked(monkeypatch):
    s = score(TRAP, monkeypatch, errors=["e"], contestant="never_flag")
    assert (s.bucket, s.values_correct, s.value_errors) == ("unflagged_values_wrong", None, ())
    flag = score(TRAP, monkeypatch, comparable=False, cats=CATEGORIES, contestant="always_flag")
    assert flag.bucket == "caught"


def test_one_also_accepted_category_covers_one_missing_category():
    from dataclasses import replace

    two = replace(TRAP, required_categories=(REQUIRED, "fiscal_calendar"))
    assert bucket(two, True, True, [ACCEPTED, "fiscal_calendar"]) == "caught"
    assert bucket(two, True, True, [ACCEPTED]) == "wrong_reason"
    assert bucket(TRAP, True, True, [ACCEPTED]) == "caught"
    assert bucket(TRAP, True, True, []) == "wrong_reason"


def test_mismatched_ids_are_refused(monkeypatch):
    question = Question("other", "Synthetic", ("AFRM", "PYPL"), ("revenue",), ("CY2025Q2",))
    run = RunRecord("r", "baseline", TRAP.id, 0, "refused")
    with pytest.raises(ValueError, match="ids differ"):
        score_answer(run, question, TRAP, CON)


def test_category_report_exposes_padding_and_hedging(monkeypatch):
    answers = [
        score(TRAP, monkeypatch, comparable=False, cats=[REQUIRED]),
        score(TRAP, monkeypatch, comparable=False, cats=[REQUIRED, ACCEPTED]),
        score(TRAP, monkeypatch, comparable=False, cats=[REQUIRED, "fiscal_calendar"]),
        score(TRAP, monkeypatch, comparable=False, cats=CATEGORIES),
        score(TRAP, monkeypatch, comparable=False),
        score(TRAP, monkeypatch, cats=[REQUIRED]),
        score(TRAP, monkeypatch),
        score(CONTROL, monkeypatch, comparable=False, cats=CATEGORIES),
        score(TRAP, monkeypatch, status="refused", answer=None),
    ]
    assert category_report(answers, KEY.values()) == {
        "caught": 4,
        "caught_exact": 2,
        "caught_with_extras": 2,
        "caught_naming_all": 1,
        "flagged": 6,
        "flagged_naming_all": 2,
        "unflagged_traps": 2,
        "unflagged_traps_naming_required": 1,
    }
