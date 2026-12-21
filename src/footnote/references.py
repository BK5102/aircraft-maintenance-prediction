"""Three contestants with no LLM: a table rule, always flag, never flag (D27).

The table rule sees only the agent-facing table and the question, which is what the footnote
agent sees. It cannot know how large a difference is, so it flags small ones too.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from footnote.comparability import Table, year_end_month
from footnote.schema import CATEGORIES, Answer, Period, Question, RunRecord


def calendar_quarter(label: str, end_month: int) -> tuple[int, int]:
    """The calendar (year, quarter) a label means for a company whose year ends in end_month.

    Assumes a fiscal year is named after the calendar year it ends in.
    """
    p = Period.parse(label)
    if p.kind == "CY":
        return p.year, p.quarter
    month = p.year * 12 + (end_month - 1) - 3 * (4 - p.quarter)
    return month // 12, month % 12 // 3 + 1


def table_rule(q: Question, table: Table) -> tuple[str, ...]:
    """Trap categories in which the question's companies differ, per the table."""
    found = set()
    for name in table.fields:
        entries = [table.companies[c][name] for c in q.companies]
        if name == "fiscal_year_end":
            ends = {year_end_month(e) for e in entries}
            differ = any(len({calendar_quarter(p, m) for m in ends}) > 1 for p in q.periods)
        else:
            affected = any(set(e.affects) & set(q.metrics) for e in entries)
            differ = affected and len({e.value for e in entries}) > 1
        if differ:
            found.add(entries[0].category)
    return tuple(c for c in CATEGORIES if c in found)


def always_flag(q: Question, table: Table) -> tuple[str, ...]:
    """Names every category, so it catches every trap and fails every control."""
    return CATEGORIES


def never_flag(q: Question, table: Table) -> tuple[str, ...]:
    return ()


REFERENCES = {"table_rule": table_rule, "always_flag": always_flag, "never_flag": never_flag}


def run_references(
    questions: Iterable[Question], table: Table, run_id: str, sample: int = 0
) -> list[RunRecord]:
    """One record per contestant and question. The rules are fixed, so one sample is enough."""
    return [
        RunRecord(run_id, name, q.id, sample, "answered", answer=_answer(rule(q, table)))
        for q in questions
        for name, rule in REFERENCES.items()
    ]


def _answer(categories: tuple[str, ...]) -> dict[str, Any]:
    answer = {
        "answer": "not comparable" if categories else "comparable",
        "facts": [],
        "derived": [],
        "comparable": not categories,
        "caveat_categories": list(categories),
        "caveat_text": "",
    }
    Answer.from_dict(answer)
    return answer
