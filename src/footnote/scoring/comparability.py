"""Puts each answer into exactly one bucket (PLAN.md Part 1, D23). No LLM judge (D22)."""

from __future__ import annotations

from collections.abc import Iterable

import duckdb

from footnote.schema import (
    CATEGORIES,
    REFERENCE_CONTESTANTS,
    Answer,
    Question,
    RunRecord,
    SchemaError,
)
from footnote.scoring.types import KeyEntry, Scored
from footnote.scoring.value import check_values


def score_answer(
    record: RunRecord, question: Question, entry: KeyEntry, con: duckdb.DuckDBPyConnection
) -> Scored:
    """Score one attempt. Reference contestants are scored on comparability only (D27)."""
    if not record.question_id == question.id == entry.id:
        raise ValueError(f"ids differ: {record.question_id}, {question.id}, {entry.id}")
    common = {
        "contestant": record.contestant,
        "question_id": record.question_id,
        "sample": record.sample,
        "compliant": record.compliant,
    }
    if record.status != "answered":
        return Scored(bucket="failed", flagged=None, **common)
    try:
        answer = Answer.from_dict(record.answer or {})
    except SchemaError as e:
        errors = (f"malformed answer: {e}",)
        return Scored(bucket="failed", flagged=None, value_errors=errors, **common)

    errors, values_correct = (), None
    if record.contestant not in REFERENCE_CONTESTANTS:
        errors = check_values(answer, question, con)
        values_correct = not errors
    flagged = not answer.comparable
    return Scored(
        bucket=bucket(entry, flagged, values_correct, answer.caveat_categories),
        flagged=flagged,
        categories=answer.caveat_categories,
        values_correct=values_correct,
        value_errors=errors,
        **common,
    )


def bucket(
    entry: KeyEntry, flagged: bool, values_correct: bool | None, categories: Iterable[str]
) -> str:
    """The one bucket for a well-formed answer.

    `values_correct` None means the values were never checked. That cannot be an RNWC error,
    which requires right numbers, so it goes to the other unflagged bucket.
    """
    if entry.comparable:
        return "false_alarm" if flagged else "correct_pass"
    if not flagged:
        return "rnwc" if values_correct else "unflagged_values_wrong"
    return "caught" if categories_satisfied(entry, categories) else "wrong_reason"


def categories_satisfied(entry: KeyEntry, categories: Iterable[str]) -> bool:
    """Every required category is named, where each also-accepted one may stand in for one."""
    named = set(categories)
    missing = set(entry.required_categories) - named
    stand_ins = (set(entry.also_accepted) - set(entry.required_categories)) & named
    return len(missing) <= len(stand_ins)


def category_report(scored: Iterable[Scored], entries: Iterable[KeyEntry]) -> dict[str, int]:
    """Counts that expose category padding and hedging, which the buckets ignore by design.

    Pass one contestant's answers. `caught_exact` is the caught count if any category outside
    the required and also-accepted lists were held against the answer.
    """
    key = {e.id: e for e in entries}
    out = dict.fromkeys(
        ("caught", "caught_exact", "caught_with_extras", "caught_naming_all")
        + ("flagged", "flagged_naming_all", "unflagged_traps", "unflagged_traps_naming_required"),
        0,
    )
    for s in scored:
        entry, names_all = key[s.question_id], set(s.categories) == set(CATEGORIES)
        if s.flagged:
            out["flagged"] += 1
            out["flagged_naming_all"] += names_all
        if s.bucket == "caught":
            allowed = {*entry.required_categories, *entry.also_accepted}
            extras = not set(s.categories) <= allowed
            out["caught"] += 1
            out["caught_exact"] += not extras
            out["caught_with_extras"] += extras
            out["caught_naming_all"] += names_all
        if s.flagged is False and not entry.comparable:
            out["unflagged_traps"] += 1
            out["unflagged_traps_naming_required"] += categories_satisfied(entry, s.categories)
    return out
