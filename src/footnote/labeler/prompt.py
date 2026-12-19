"""Input and output format of the blind second labeler (D36, D38).

Blindness is structural. The only inputs are a schema.Question, which rejects any label field,
and FilingNote objects, which can only be read from text files named after a company and an
accession number, outside the comparability/ and eval/ folders. This package never imports
footnote.scoring or the table loader, and a test proves both. The category definitions are the
ones the agents see, so a label and an answer mean the same thing by a category.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from footnote.agents.prompts import CATEGORY_DEFINITIONS
from footnote.config import ROOT
from footnote.schema import CATEGORIES, COMPANIES, Question, SchemaError

BLOCKED_DIRS = ("comparability", "eval", "local", "docs")
_NOTE_NAME = re.compile(
    rf"({'|'.join(COMPANIES)})__(\d{{10}}-\d{{2}}-\d{{6}})__([a-z0-9][a-z0-9-]*)\.txt"
)
# Field names that occur in label files and in the table, never in a filing.
_LABEL_MARKERS = (
    "required_categories",
    "also_accepted",
    "expected_caveat",
    "disagreement_cause",
    "companies.yaml",
    "holdout.yaml",
)

# The D12 rule, worded for a reader who sees filings and not the table (D34).
COMPARABLE_RULE = """\
A comparison is NOT comparable only if both of these hold.
(a) For the exact metric and period the question asks about, the filings show that at least one \
company defines, presents or times the metric differently from another company in the question.
(b) The difference is material. It is material if removing it would change the direction or the \
ranking of the comparison, or would move the metric by at least 10 percent, computed from figures \
in the filing text. A difference of kind is always material: the same quarter label covers \
different calendar months, or one company has no comparable line for the metric.
If either part fails, the comparison is comparable, even when some smaller difference exists. \
No two companies are identical, so a difference alone is not enough."""

SYSTEM_PROMPT = f"""\
You check whether a comparison between companies is valid, using only the filing notes you are \
given. Do not use anything you remember about these companies. If the notes do not support a \
difference, do not claim one.

RULE
{COMPARABLE_RULE}

CATEGORIES
{chr(10).join(f"- {name}: {text}." for name, text in CATEGORY_DEFINITIONS.items())}

OUTPUT
Reply with one JSON object and nothing else.
- passage: the filing passage you rely on most, copied word for word. Empty if none applies.
- passage_accession: the accession number of the note the passage is in. Empty if none.
- reasoning: two to five short sentences applying parts (a) and (b) of the rule.
- size_estimate: the size of the largest difference as a fraction of the metric (0.12 means 12 \
percent), from figures in the notes, or null if it cannot be computed or is a difference of kind.
- categories: every category that makes the comparison not comparable. Empty if comparable.
- comparable: true or false."""

# Evidence and reasoning come before the verdict, so the verdict is written after them.
OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "passage": {"type": "string"},
        "passage_accession": {"type": "string"},
        "reasoning": {"type": "string"},
        "size_estimate": {"type": ["number", "null"]},
        "categories": {"type": "array", "items": {"type": "string", "enum": list(CATEGORIES)}},
        "comparable": {"type": "boolean"},
    },
    "required": [
        "passage",
        "passage_accession",
        "reasoning",
        "size_estimate",
        "categories",
        "comparable",
    ],
    "additionalProperties": False,
}


class LabelerInputError(ValueError):
    """Something other than a question and whole filing notes was offered to the labeler."""


@dataclass(frozen=True)
class FilingNote:
    """One whole filing note. Build it with load_note, never by hand outside tests."""

    company: str
    accession: str
    section: str
    text: str
    sha256: str


def load_note(path: str | Path, root: Path = ROOT) -> FilingNote:
    """Read one note named <TICKER>__<accession>__<section>.txt."""
    p = Path(path).resolve()
    if any(p.is_relative_to((root / d).resolve()) for d in BLOCKED_DIRS):
        raise LabelerInputError(f"{p} is in a folder the labeler must not read")
    m = _NOTE_NAME.fullmatch(p.name)
    if not m:
        raise LabelerInputError(
            f"{p.name} is not named like XYZ__0001234567-26-000001__revenue-note.txt"
        )
    data = p.read_bytes()
    text = data.decode("utf-8").replace("\r\n", "\n")
    found = [w for w in _LABEL_MARKERS if w in text]
    if found or not text.strip():
        raise LabelerInputError(f"{p.name} is empty or contains label fields {found}")
    return FilingNote(m[1], m[2], m[3], text, hashlib.sha256(data).hexdigest())


def load_notes(folder: str | Path, root: Path = ROOT) -> tuple[FilingNote, ...]:
    """Every file in the folder must be a valid note. A stray file stops the run."""
    files = sorted(Path(folder).iterdir())
    if not files:
        raise LabelerInputError(f"no filing notes in {folder}")
    return tuple(load_note(p, root) for p in files)


def notes_for(question: Question, notes: Sequence[FilingNote]) -> tuple[FilingNote, ...]:
    """All notes of every company in the question. Nobody picks notes per question (D38)."""
    missing = sorted(set(question.companies) - {n.company for n in notes})
    if missing:
        raise LabelerInputError(f"{question.id}: no filing notes for {missing}")
    return tuple(n for c in question.companies for n in notes if n.company == c)


def build_messages(question: Question, notes: Sequence[FilingNote]) -> list[dict[str, str]]:
    """The full model input. The question id is left out: it carries no information."""
    if type(question) is not Question or any(type(n) is not FilingNote for n in notes):
        raise LabelerInputError("the labeler accepts only a Question and FilingNote objects")
    parts = [
        f"=== FILING NOTE: company {n.company}, accession {n.accession}, section {n.section} ===\n"
        f"{n.text.strip()}\n=== END OF NOTE ==="
        for n in notes_for(question, notes)
    ]
    parts.append(
        f"QUESTION\n{question.text}\n"
        f"Companies: {', '.join(question.companies)}\n"
        f"Metrics: {', '.join(question.metrics)}\n"
        f"Periods: {', '.join(question.periods)} (CY is a calendar quarter, FY is the company's "
        "own fiscal quarter)\n"
        "Is this comparison comparable under the rule?"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


@dataclass(frozen=True)
class Label:
    """One blind label. `passage_found` says whether the quoted passage is really in a note."""

    id: str
    comparable: bool
    categories: tuple[str, ...]
    passage: str
    passage_accession: str
    passage_found: bool
    size_estimate: float | None
    reasoning: str

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Label:
        if not isinstance(d, dict) or set(d) != set(cls.__dataclass_fields__):
            raise SchemaError("label has missing or unexpected keys")
        if not isinstance(d["id"], str) or not isinstance(d["passage_found"], bool):
            raise SchemaError("label id must be a string and passage_found a boolean")
        _check_output({k: v for k, v in d.items() if k in OUTPUT_SCHEMA["properties"]})
        return cls(**{**d, "categories": tuple(d["categories"])})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _check_output(d: Any) -> None:
    if not isinstance(d, dict) or set(d) != set(OUTPUT_SCHEMA["properties"]):
        raise SchemaError("labeler output has missing or unexpected keys")
    if any(not isinstance(d[k], str) for k in ("passage", "passage_accession", "reasoning")):
        raise SchemaError("passage, passage_accession and reasoning must be strings")
    size = d["size_estimate"]
    if size is not None and (
        isinstance(size, bool) or not isinstance(size, int | float) or not 0 <= abs(size) < 1e9
    ):
        raise SchemaError(f"size_estimate must be a finite number or null, got {size!r}")
    cats = d["categories"]
    if not isinstance(cats, list | tuple) or any(c not in CATEGORIES for c in cats):
        raise SchemaError(f"categories must come from the fixed list, got {cats!r}")
    if len(set(cats)) != len(cats):
        raise SchemaError("categories has duplicates")
    if not isinstance(d["comparable"], bool):
        raise SchemaError("comparable must be true or false")
    if d["comparable"] == bool(cats):
        raise SchemaError("a comparable label has no categories; a not comparable one needs some")


def parse_label(question: Question, notes: Sequence[FilingNote], content: str) -> Label:
    """Validate the model's JSON and check its quote against the notes it was shown."""
    try:
        d = json.loads(content)
    except ValueError as err:
        raise SchemaError(f"labeler output is not JSON: {err}") from err
    _check_output(d)
    passage = _squash(d["passage"])
    found = bool(passage) and any(
        passage in _squash(n.text)
        for n in notes_for(question, notes)
        if n.accession == d["passage_accession"]
    )
    return Label(
        id=question.id,
        comparable=d["comparable"],
        categories=tuple(d["categories"]),
        passage=d["passage"],
        passage_accession=d["passage_accession"],
        passage_found=found,
        size_estimate=d["size_estimate"],
        reasoning=d["reasoning"],
    )


def _squash(text: str) -> str:
    return " ".join(text.split())


def prompt_sha256() -> str:
    """Hash of the fixed instructions and output schema, recorded with every labeling run."""
    blob = SYSTEM_PROMPT + json.dumps(OUTPUT_SCHEMA, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
