"""Shared vocabulary: metrics, trap categories, period labels, questions, answers, run records.

Agent-facing code may import this module. Nothing here describes the answer key, which is
defined only in footnote.scoring (CLAUDE.md rule 3).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

COMPANIES = ("SOFI", "AFRM", "UPST", "XYZ", "PYPL")
METRICS = ("revenue", "operating_income", "net_income", "operating_expenses")

# The fixed trap list (D22). Both agents see every name, including the held-out one (D35).
CATEGORIES = (
    "revenue_basis",
    "presentation_format",
    "fiscal_calendar",
    "revenue_composition",
    "non_operating_items",
)

AGENT_CONTESTANTS = ("baseline", "footnote")
REFERENCE_CONTESTANTS = ("table_rule", "always_flag", "never_flag")

# "answered" is the only status that can score as correct; the rest are failures (D23).
STATUSES = ("answered", "malformed", "refused", "timeout", "error", "cost_capped")

DERIVED_UNITS = ("percent", "ratio", "usd")

_PERIOD = re.compile(r"^(CY|FY)(\d{4})Q([1-4])$")


class SchemaError(ValueError):
    """A question, answer or run record does not match the agreed format."""


@dataclass(frozen=True, order=True)
class Period:
    """A quarter label. `kind` is CY (calendar) or FY (the company's own fiscal year)."""

    kind: str
    year: int
    quarter: int

    @classmethod
    def parse(cls, label: str) -> Period:
        m = _PERIOD.match(label) if isinstance(label, str) else None
        if not m:
            raise SchemaError(f"bad period label {label!r}; expected like CY2026Q2 or FY2027Q1")
        return cls(m[1], int(m[2]), int(m[3]))

    def __str__(self) -> str:
        return f"{self.kind}{self.year}Q{self.quarter}"


def _keys(d: Any, required: set[str], what: str) -> None:
    if not isinstance(d, dict):
        raise SchemaError(f"{what} must be an object, got {type(d).__name__}")
    if set(d) != required:
        missing, extra = sorted(required - set(d)), sorted(set(d) - required)
        raise SchemaError(f"{what}: missing keys {missing}, unexpected keys {extra}")


def _subset(values: Any, allowed: Iterable[str], what: str) -> tuple[str, ...]:
    allowed = tuple(allowed)
    if not isinstance(values, list | tuple) or any(v not in allowed for v in values):
        raise SchemaError(f"{what} must be a list drawn from {allowed}, got {values!r}")
    if len(set(values)) != len(values):
        raise SchemaError(f"{what} has duplicates: {values!r}")
    return tuple(values)


@dataclass(frozen=True)
class Question:
    """What an agent may see. Any other key is rejected, so a label cannot ride along (D14)."""

    id: str
    text: str
    companies: tuple[str, ...]
    metrics: tuple[str, ...]
    periods: tuple[str, ...]

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Question:
        _keys(d, {"id", "text", "companies", "metrics", "periods"}, "question")
        if not isinstance(d["id"], str) or not d["id"] or not isinstance(d["text"], str):
            raise SchemaError("question id and text must be non-empty strings")
        companies = _subset(d["companies"], COMPANIES, "question companies")
        if len(companies) < 2:
            raise SchemaError(f"question {d['id']} must compare at least two companies")
        metrics = _subset(d["metrics"], METRICS, "question metrics")
        if not metrics or not d["periods"]:
            raise SchemaError(f"question {d['id']} needs at least one metric and one period")
        periods = tuple(str(Period.parse(p)) for p in d["periods"])
        return cls(d["id"], d["text"], companies, metrics, periods)


def load_questions(path: str | Path) -> list[Question]:
    out = [Question.from_dict(d) for d in read_jsonl(path)]
    ids = [q.id for q in out]
    if len(set(ids)) != len(ids):
        raise SchemaError(f"duplicate question ids in {path}")
    return out


@dataclass(frozen=True)
class Fact:
    """One raw figure an agent cites. `id` (f1, f2, ...) is how formulas refer to it."""

    id: str
    company: str
    metric: str
    period: str
    value: int | float
    accession: str


@dataclass(frozen=True)
class Derived:
    """A computed figure: arithmetic over fact ids, for example (f1 - f2) / f2 * 100."""

    label: str
    formula: str
    value: int | float
    unit: str  # percent, ratio or usd


@dataclass(frozen=True)
class Answer:
    answer: str
    facts: tuple[Fact, ...]
    derived: tuple[Derived, ...]
    comparable: bool
    caveat_categories: tuple[str, ...]
    caveat_text: str

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Answer:
        _keys(d, set(cls.__dataclass_fields__), "answer")
        if not isinstance(d["answer"], str) or not isinstance(d["caveat_text"], str):
            raise SchemaError("answer and caveat_text must be strings")
        if not isinstance(d["comparable"], bool):
            raise SchemaError("comparable must be true or false")
        if not isinstance(d["facts"], list) or not isinstance(d["derived"], list):
            raise SchemaError("facts and derived must be lists")
        facts = []
        for f in d["facts"]:
            _keys(f, set(Fact.__dataclass_fields__), "fact")
            _subset([f["company"]], COMPANIES, "fact company")
            _subset([f["metric"]], METRICS, "fact metric")
            Period.parse(f["period"])
            _number(f["value"], "fact value")
            if not isinstance(f["id"], str) or not re.fullmatch(r"f[1-9]\d*", f["id"]):
                raise SchemaError(f"fact id must look like f1, f2, ...; got {f['id']!r}")
            if not isinstance(f["accession"], str):
                raise SchemaError("fact accession must be a string")
            facts.append(Fact(**f))
        if len({f.id for f in facts}) != len(facts):
            raise SchemaError("fact ids must be unique")
        derived = []
        for x in d["derived"]:
            _keys(x, set(Derived.__dataclass_fields__), "derived")
            _subset([x["unit"]], DERIVED_UNITS, "derived unit")
            _number(x["value"], "derived value")
            if not isinstance(x["label"], str) or not isinstance(x["formula"], str):
                raise SchemaError("derived label and formula must be strings")
            derived.append(Derived(**x))
        cats = _subset(d["caveat_categories"], CATEGORIES, "caveat_categories")
        return cls(
            d["answer"], tuple(facts), tuple(derived), d["comparable"], cats, d["caveat_text"]
        )


def _number(v: Any, what: str) -> None:
    if isinstance(v, bool) or not isinstance(v, int | float) or v != v or abs(v) == float("inf"):
        raise SchemaError(f"{what} must be a finite number, got {v!r}")


@dataclass(frozen=True)
class RunRecord:
    """One contestant's attempt at one question, as written to eval/runs/<run_id>.jsonl."""

    run_id: str
    contestant: str
    question_id: str
    sample: int
    status: str
    answer: dict[str, Any] | None = None
    compliant: bool | None = None  # footnote only: consulted the table for every company (D19)
    reminder_sent: bool = False
    tool_calls: tuple[str, ...] = ()
    usage: dict[str, int] = field(default_factory=dict)
    cost_usd: float = 0.0
    request_ids: tuple[str, ...] = ()
    error: str | None = None

    def __post_init__(self) -> None:
        if self.contestant not in AGENT_CONTESTANTS + REFERENCE_CONTESTANTS:
            raise SchemaError(f"unknown contestant {self.contestant!r}")
        if self.status not in STATUSES:
            raise SchemaError(f"unknown status {self.status!r}")
        if (self.answer is not None) != (self.status == "answered"):
            raise SchemaError("a record has an answer exactly when its status is 'answered'")

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RunRecord:
        d = dict(d)
        for k in ("tool_calls", "request_ids"):
            d[k] = tuple(d.get(k, ()))
        return cls(**d)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]
