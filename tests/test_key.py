"""Tests for the answer-key loader. All entries are synthetic."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from footnote.schema import Question
from footnote.scoring.key import AnswerKeyError, load_answer_key

KEY = Path(__file__).parent / "fixtures" / "key_synthetic.jsonl"
ROWS = {d["id"]: d for d in map(json.loads, KEY.read_text(encoding="utf-8").splitlines())}
LARGE, CONTROL = "syn-trap-large", "syn-control-borderline"


def dump(*rows):
    return "\n".join(json.dumps(r) for r in rows).encode()


def edited(row_id, path, value):
    row = copy.deepcopy(ROWS[row_id])
    target = row
    for k in path[:-1]:
        target = target[k]
    target[path[-1]] = value
    return row


def questions(ids):
    return [Question(i, "Synthetic", ("AFRM", "PYPL"), ("revenue",), ("CY2025Q2",)) for i in ids]


def test_loads_the_same_entries_from_path_and_bytes():
    entries = load_answer_key(KEY, questions(ROWS))
    assert entries == load_answer_key(KEY.read_bytes()) == load_answer_key(str(KEY))
    assert [e.id for e in entries] == list(ROWS)
    large = next(e for e in entries if e.id == LARGE)
    assert large.difference.size == 0.4 and large.difference.figures[0].id == "g1"
    assert large.disputed is False and large.disagreement_cause is None


@pytest.mark.parametrize("ids", [list(ROWS)[1:], [*ROWS, "syn-extra"]])
def test_ids_must_match_the_questions(ids):
    with pytest.raises(AnswerKeyError, match="ids do not match"):
        load_answer_key(KEY, questions(ids))


@pytest.mark.parametrize(
    "row_id,path,value,message",
    [
        # evidence
        (LARGE, ["citations"], [], "needs a filing citation"),
        (LARGE, ["citations", 0, "quote"], " ", "quote: text is missing"),
        (LARGE, ["citations", 0, "accession"], "10-K 2025", "accession number"),
        (LARGE, ["citations", 0, "section"], "comparability/companies.yaml AFRM", "must be a fil"),
        (LARGE, ["citations", 0, "quote"], "see Companies.YAML", "must be a filing"),
        (LARGE, ["citations", 0, "accession"], "holdout.yaml", "must be a filing"),
        (LARGE, ["difference", "figures", 0, "section"], "companies.yml", "must be a filing"),
        # difference
        (LARGE, ["difference"], {"kind": "none"}, "tier|recorded difference"),
        (LARGE, ["difference", "size"], None, "size must be"),
        (LARGE, ["difference", "size"], float("nan"), "size must be"),
        (LARGE, ["difference", "size"], -0.4, "cannot be negative"),
        (LARGE, ["difference", "figures"], [], "needs the filing figures"),
        (LARGE, ["difference", "formula"], None, "needs its formula"),
        (LARGE, ["difference", "kind"], "guess", "unknown difference kind"),
        (LARGE, ["difference", "categories"], [], "must name its categories"),
        (LARGE, ["difference", "categories"], ["fiscal_calendar"], "required or also accepted"),
        (LARGE, ["difference", "figures", 1, "id"], "g1", "must be unique"),
        # categories
        (LARGE, ["required_categories"], ["made_up"], "unknown categories"),
        (LARGE, ["required_categories"], [], "at least one required"),
        (LARGE, ["also_accepted"], ["revenue_basis"], "both required and also"),
        (CONTROL, ["required_categories"], ["fiscal_calendar"], "control cannot require"),
        # tier and flags
        (LARGE, ["tier"], "A", "recorded tier 'A', rule gives 'B'"),
        (LARGE, ["disputed"], True, "needs its cause"),
        (LARGE, ["disagreement_cause"], "owner_error", "no disagreement cause"),
        (LARGE, ["both_noted"], True, "controls only"),
        (LARGE, ["comparable"], "false", "true or false"),
        (CONTROL, ["heldout"], True, "cannot be a held-out"),
        (LARGE, ["expected_caveat"], "", "text is missing"),
        (LARGE, ["note"], "x", "unexpected keys"),
    ],
)
def test_rejects_a_bad_entry(row_id, path, value, message):
    with pytest.raises(AnswerKeyError, match=message):
        load_answer_key(dump(edited(row_id, path, value)))


def test_a_trap_with_no_difference_is_rejected_whatever_its_tier():
    row = {**ROWS[LARGE], "difference": {"kind": "none"}, "tier": "A"}
    with pytest.raises(AnswerKeyError, match="recorded difference"):
        load_answer_key(dump(row))


def test_rejects_duplicates_missing_keys_bad_json_and_empty_files():
    row = ROWS[LARGE]
    short = {k: v for k, v in row.items() if k != "tier"}
    for data, message in [
        (dump(row, row), "duplicate"),
        (dump(short), "missing keys"),
        (b"{not json", "line 1"),
        (b"[1]", "must be an object"),
        (b"\n", "empty"),
    ]:
        with pytest.raises(AnswerKeyError, match=message):
            load_answer_key(data)
