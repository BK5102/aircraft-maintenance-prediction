"""Tests for the dev and test split. All questions and labels are synthetic."""

from __future__ import annotations

import json
from dataclasses import asdict, replace

import pytest

from footnote.schema import Question, load_questions
from footnote.scoring.key import load_answer_key
from footnote.scoring.split import SplitError, check_pair, make_split, split_files, strata
from footnote.scoring.types import Citation, Difference, KeyEntry

IN_TABLE = ("revenue_basis", "presentation_format", "fiscal_calendar", "non_operating_items")
HELD_OUT = "revenue_composition"
PAIRS = [("SOFI", "AFRM"), ("SOFI", "UPST"), ("AFRM", "XYZ"), ("XYZ", "PYPL"), ("UPST", "PYPL")]
METRICS = ("revenue", "net_income")
QUARTERS = ("CY2025Q1", "CY2025Q2", "CY2025Q3", "CY2025Q4")


def question(n: int) -> Question:
    """Each n gives a different combination of companies, metric and period."""
    return Question(
        f"q{n}",
        f"Synthetic question {n}",
        PAIRS[n % 5],
        (METRICS[n // 5 % 2],),
        (QUARTERS[n // 10],),
    )


def entry(n: int, category: str | None = None, heldout=False, noted=False) -> KeyEntry:
    cats = (category,) if category else ()
    return KeyEntry(
        id=f"q{n}",
        comparable=category is None,
        required_categories=cats,
        also_accepted=(),
        heldout=heldout,
        both_noted=noted,
        difference=Difference("categorical", cats) if category else Difference("none"),
        citations=(Citation("0000000001-25-000001", "Synthetic note", "Synthetic quote."),),
        expected_caveat="Synthetic caveat.",
        tier="A",
    )


def dataset() -> tuple[list[Question], list[KeyEntry]]:
    entries = [entry(n, IN_TABLE[n % 4]) for n in range(20)]
    entries += [entry(n, noted=n < 23) for n in range(20, 30)]
    entries += [entry(n, HELD_OUT, heldout=True) for n in range(30, 34)]
    return [question(n) for n in range(34)], entries


def write(path, rows) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


@pytest.mark.parametrize("seed", range(25))
def test_every_category_and_the_controls_are_in_both_sets(seed):
    questions, entries = dataset()
    s = make_split(questions, entries, seed=seed)
    assert (len(s.dev), len(s.test)) == (8, 26)
    key = {e.id: e for e in entries}
    assert not any(key[i].heldout for i in s.dev)
    for side in (s.dev, s.test):
        assert set(IN_TABLE) <= {c for i in side for c in key[i].required_categories}
        assert any(key[i].comparable for i in side)
    assert any(key[i].both_noted for i in s.test)
    traps = [i for i in s.test if not key[i].comparable]
    assert (len(traps), len(s.test) - len(traps)) == (19, 7)


def test_the_seed_fixes_the_split_whatever_the_file_order():
    questions, entries = dataset()
    a = make_split(questions, entries, seed=7)
    assert a == make_split(questions[::-1], entries[::-1], seed=7)
    assert len({make_split(questions, entries, seed=s).dev for s in range(10)}) > 1


def test_a_multi_category_trap_is_filed_under_its_rarest_category():
    entries = [entry(n, "revenue_basis") for n in range(5)]
    entries.append(
        replace(
            entry(5), comparable=False, required_categories=("revenue_basis", "fiscal_calendar")
        )
    )
    assert strata(entries)["q5"] == "fiscal_calendar"


def test_the_same_comparison_never_sits_in_both_sets():
    questions, entries = dataset()
    # q0 and q4 share a category, so a free draw would often separate them.
    questions[4] = replace(questions[0], id="q4", text="Same comparison, other words")
    for seed in range(40):
        dev = make_split(questions, entries, seed=seed).dev
        assert ("q0" in dev) == ("q4" in dev)


def test_refuses_what_cannot_be_split():
    questions, entries = dataset()
    with pytest.raises(SplitError, match="fewer than 2"):
        lone = [entry(0, "revenue_basis"), *[entry(n) for n in range(1, 30)]]
        make_split(questions[:30], lone, seed=1)
    with pytest.raises(SplitError, match="cannot cover"):
        make_split(questions, entries, seed=1, n_dev=4)
    with pytest.raises(SplitError, match="ids do not match"):
        make_split(questions[:-1], entries, seed=1)


def test_ids_that_hint_at_the_label_are_refused():
    q = replace(question(1), id="trap-1")
    with pytest.raises(SplitError, match="neutral"):
        check_pair([q], [replace(entry(1), id="trap-1")])


def test_files_are_written_once_and_the_record_hides_the_heldout_category(tmp_path):
    questions, entries = dataset()
    draft = tmp_path / "eval" / "sealed" / "draft"
    draft.mkdir(parents=True)
    write(draft / "q.jsonl", map(asdict, questions))
    write(draft / "k.jsonl", map(asdict, entries))
    write(draft / "b.jsonl", [{"id": "q0", "x": 1}, {"id": "q33", "x": 2}])
    kwargs = {
        "dev_dir": tmp_path / "eval",
        "sealed_dir": tmp_path / "eval" / "sealed",
        "record_path": tmp_path / "eval" / "split_record.json",
        "seed": 3,
        "label_files": {"labeler_b": draft / "b.jsonl"},
    }
    s = split_files(draft / "q.jsonl", draft / "k.jsonl", **kwargs)

    sealed = tmp_path / "eval" / "sealed"
    for folder, side, ids in ((tmp_path / "eval", "dev", s.dev), (sealed, "test", s.test)):
        qs = load_questions(folder / f"questions_{side}.jsonl")
        ks = load_answer_key(folder / f"answer_key_{side}.jsonl")
        assert [q.id for q in qs] == [k.id for k in ks] == list(ids)
    assert '"q33"' in (sealed / "labeler_b_test.jsonl").read_text()
    assert HELD_OUT not in kwargs["record_path"].read_text()
    assert b"\r" not in (sealed / "questions_test.jsonl").read_bytes()

    before = (sealed / "questions_test.jsonl").read_bytes()
    with pytest.raises(SplitError, match="overwrite"):
        split_files(draft / "q.jsonl", draft / "k.jsonl", **{**kwargs, "seed": 4})
    assert (sealed / "questions_test.jsonl").read_bytes() == before


def test_the_record_cannot_be_hidden_in_the_sealed_folder(tmp_path):
    questions, entries = dataset()
    write(tmp_path / "q.jsonl", map(asdict, questions))
    write(tmp_path / "k.jsonl", map(asdict, entries))
    with pytest.raises(SplitError, match="committed"):
        split_files(
            tmp_path / "q.jsonl",
            tmp_path / "k.jsonl",
            dev_dir=tmp_path / "dev",
            sealed_dir=tmp_path / "sealed",
            record_path=tmp_path / "sealed" / "r.json",
            seed=1,
        )
    assert not (tmp_path / "dev").exists()
