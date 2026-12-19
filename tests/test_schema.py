"""Tests for the shared question, answer and run-record formats."""

from __future__ import annotations

import copy

import pytest

from footnote.schema import Answer, Period, Question, RunRecord, SchemaError

QUESTION = {
    "id": "q1",
    "text": "Synthetic question",
    "companies": ["AFRM", "PYPL"],
    "metrics": ["revenue"],
    "periods": ["CY2025Q2"],
}
ANSWER = {
    "answer": "x",
    "facts": [
        {
            "id": "f1",
            "company": "AFRM",
            "metric": "revenue",
            "period": "CY2025Q2",
            "value": 100,
            "accession": "0000000001-25-000001",
        }
    ],
    "derived": [{"label": "double", "formula": "f1 * 2", "value": 200, "unit": "usd"}],
    "comparable": True,
    "caveat_categories": [],
    "caveat_text": "",
}


def test_period_round_trip_and_rejects_bad_labels():
    assert str(Period.parse("FY2027Q1")) == "FY2027Q1"
    for bad in ("2025Q1", "CY2025Q5", "CY2025", "", None):
        with pytest.raises(SchemaError):
            Period.parse(bad)


def test_question_rejects_any_answer_key_field():
    assert Question.from_dict(QUESTION).companies == ("AFRM", "PYPL")
    for leak in ("comparable", "required_categories", "heldout", "tier"):
        with pytest.raises(SchemaError, match="unexpected"):
            Question.from_dict({**QUESTION, leak: True})


def test_answer_accepts_the_agreed_shape():
    a = Answer.from_dict(ANSWER)
    assert a.facts[0].value == 100 and a.comparable is True


@pytest.mark.parametrize(
    "change",
    [
        {"comparable": "true"},
        {"caveat_categories": ["made_up"]},
        {"caveat_categories": ["revenue_basis", "revenue_basis"]},
        {"facts": "none"},
        {"extra": 1},
    ],
)
def test_answer_rejects_malformed_input(change):
    with pytest.raises(SchemaError):
        Answer.from_dict({**ANSWER, **change})


@pytest.mark.parametrize("key,bad", [("value", True), ("value", "100"), ("id", "x1")])
def test_answer_rejects_malformed_facts(key, bad):
    a = copy.deepcopy(ANSWER)
    a["facts"][0][key] = bad
    with pytest.raises(SchemaError):
        Answer.from_dict(a)


def test_run_record_has_an_answer_only_when_answered():
    ok = RunRecord("r", "baseline", "q1", 0, "answered", answer=ANSWER, tool_calls=("run_sql",))
    assert RunRecord.from_dict(ok.to_dict()) == ok
    with pytest.raises(SchemaError):
        RunRecord("r", "baseline", "q1", 0, "refused", answer=ANSWER)
    with pytest.raises(SchemaError):
        RunRecord("r", "baseline", "q1", 0, "answered")
