"""Load and check companies.yaml, the cited comparability table (D10).

Everything here is agent-facing. The loader never says which trap category is absent, never
opens a file in a `sealed` folder, and does not import footnote.holdout.
"""

from __future__ import annotations

import re
from collections.abc import Container, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from footnote.schema import COMPANIES, METRICS

# One field per trap category, so holding out a category removes exactly one field (D35).
FIELDS = {
    "revenue_basis": "revenue_basis",
    "presentation_format": "presentation_format",
    "fiscal_year_end": "fiscal_calendar",
    "revenue_components": "revenue_composition",
    "non_operating_items": "non_operating_items",
}
LIST_FIELDS = ("revenue_components", "non_operating_items")
NONE = "none"  # "the filing shows nothing notable here"; list fields only
MAX_QUOTE_CHARS = 300
QUARTER_ENDS = ("03-31", "06-30", "09-30", "12-31")

_ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")
_SLUG = re.compile(r"[a-z0-9]+(_[a-z0-9]+)*")

# Names that are also ordinary words (Affirm, Block, Square) are matched with their capital.
_NAMES = {
    "SOFI": r"(?i:\bsofi\b|\bgalileo\b|\btechnisys\b)",
    "AFRM": r"\bAffirm\b|\bAFRM\b",
    "UPST": r"(?i:\bupstart\b)|\bUPST\b",
    "XYZ": r"\bBlock\b|\bSquare\b|\bXYZ\b|(?i:\bcash app\b|\bafterpay\b)",
    "PYPL": r"(?i:\bpaypal\b|\bvenmo\b|\bbraintree\b)|\bPYPL\b",
}
_NOT_COMPANY_LEVEL = re.compile(
    r"\b(peers?|competitors?|versus|vs|unlike|questions?|traps?|held[- ]?out|answer key"
    r"|misleading|caveats?|apples|(both|either|other) (companies|company|issuers|firms|lenders))\b"
    # "the comparable period in 2025" is ordinary filing language, so it is let through.
    r"|\b(in)?comparab(ility|ly|le)\b(?! (prior|period|quarter|year))",
    re.IGNORECASE,
)
_UNFINISHED = re.compile(r"\b(TODO|TBD|UNVERIFIED)\b", re.IGNORECASE)


class TableError(ValueError):
    """The table breaks a rule in D10."""


@dataclass(frozen=True)
class Citation:
    accession: str
    section: str
    quote: str


@dataclass(frozen=True)
class Entry:
    value: tuple[str, ...]  # sorted, so equal sets compare equal
    description: str
    category: str
    affects: tuple[str, ...]
    citation: Citation


@dataclass(frozen=True)
class Table:
    companies: Mapping[str, Mapping[str, Entry]]
    vocabulary: Mapping[str, Mapping[str, str]]

    @property
    def fields(self) -> tuple[str, ...]:
        present = self.companies[COMPANIES[0]]
        return tuple(f for f in FIELDS if f in present)


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader keeps the last of two equal keys without a word. This one refuses."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        seen: list[Any] = []
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise TableError(f"duplicate key {key!r} on line {key_node.start_mark.line + 1}")
            seen.append(key)
        return super().construct_mapping(node, deep)


def read_yaml(path: str | Path) -> Any:
    with Path(path).open(encoding="utf-8") as f:
        return yaml.load(f, Loader=_StrictLoader)  # noqa: S506 (a SafeLoader subclass)


def is_sealed(path: str | Path) -> bool:
    return "sealed" in (part.lower() for part in Path(path).resolve().parts)


def load_table(path: str | Path) -> Table:
    if is_sealed(path):
        raise TableError("the agent-facing table is never read from a sealed folder")
    return parse_table(read_yaml(path))


def parse_table(raw: Any) -> Table:
    """Validate a table. It may cover fewer than five fields, but every company the same ones."""
    _keys(raw, {"version", "vocabulary", "companies"}, "table")
    if raw["version"] != 1:
        raise TableError(f"unknown table version {raw['version']!r}")
    _keys(raw["companies"], set(COMPANIES), "companies")
    names = {c: set(_mapping(raw["companies"][c], c)) for c in COMPANIES}
    for company, present in names.items():
        if unknown := present - set(FIELDS):
            raise TableError(f"{company}: unknown fields {sorted(unknown, key=str)}")
        if not present or present != names[COMPANIES[0]]:
            raise TableError(f"{company}: every company needs the same, non-empty set of fields")

    vocabulary = _vocabulary(raw["vocabulary"], names[COMPANIES[0]] - {"fiscal_year_end"})
    companies = {
        c: {f: _entry(c, f, raw["companies"][c][f], vocabulary) for f in FIELDS if f in names[c]}
        for c in COMPANIES
    }
    for f, defined in vocabulary.items():
        used = {v for c in COMPANIES for v in companies[c][f].value} - {NONE}
        if unused := set(defined) - used:
            raise TableError(f"vocabulary {f}: defined but never used {sorted(unused)}")
    return Table(companies, vocabulary)


def entry_for_agent(table: Table, company: str) -> dict[str, Any]:
    """What get_comparability returns: one company's entry and nothing about coverage."""
    if company not in table.companies:
        raise TableError(f"unknown company {company!r}; expected one of {COMPANIES}")
    return {"company": company, "fields": _fields_to_raw(table.companies[company])}


def to_raw(table: Table) -> dict[str, Any]:
    """The table as plain data, ready to write as YAML. parse_table(to_raw(t)) == t."""
    return {
        "version": 1,
        "vocabulary": {f: dict(words) for f, words in table.vocabulary.items()},
        "companies": {c: _fields_to_raw(entries) for c, entries in table.companies.items()},
    }


def year_end_month(entry: Entry) -> int:
    return int(entry.value[0][:2])


def unknown_accessions(table: Table, known: Mapping[str, Container[str]]) -> list[str]:
    """Citations whose accession is not among the filings known for that company.

    The loader only checks an accession's shape. Pass raw_facts accessions here to catch a
    mistyped or made-up one. A filing type absent from company-facts also shows up, so treat
    the result as a list to check by hand.
    """
    return [
        f"{c}.{f}: {e.citation.accession}"
        for c, entries in table.companies.items()
        for f, e in entries.items()
        if e.citation.accession not in known.get(c, ())
    ]


def _fields_to_raw(entries: Mapping[str, Entry]) -> dict[str, Any]:
    return {
        f: {
            "value": list(e.value) if f in LIST_FIELDS else e.value[0],
            "description": e.description,
            "category": e.category,
            "affects": list(e.affects),
            "citation": {
                "accession": e.citation.accession,
                "section": e.citation.section,
                "quote": e.citation.quote,
            },
        }
        for f, e in entries.items()
    }


def _vocabulary(raw: Any, expected: set[str]) -> dict[str, dict[str, str]]:
    _keys(raw, expected, "vocabulary")
    out: dict[str, dict[str, str]] = {}
    for f in (f for f in FIELDS if f in expected):
        out[f] = {}
        for word, meaning in _mapping(raw[f], f"vocabulary {f}").items():
            where = f"vocabulary {f}.{word}"
            if not isinstance(word, str) or not _SLUG.fullmatch(word) or word == NONE:
                raise TableError(f"{where}: use lower_snake_case, and not the reserved {NONE!r}")
            out[f][word] = _text(meaning, where)
    return out


def _entry(company: str, name: str, raw: Any, vocabulary: Mapping[str, Mapping[str, str]]) -> Entry:
    where = f"{company}.{name}"
    _keys(raw, {"value", "description", "category", "affects", "citation"}, where)
    if raw["category"] != FIELDS[name]:
        raise TableError(f"{where}: category must be {FIELDS[name]!r}, got {raw['category']!r}")
    value = _value(raw["value"], name, where, vocabulary)

    affects = raw["affects"]
    if not isinstance(affects, list) or any(m not in METRICS for m in affects):
        raise TableError(f"{where}: affects must be a list drawn from {METRICS}")
    if len(set(affects)) != len(affects) or (not affects and value != (NONE,)):
        raise TableError(f"{where}: affects must be non-empty (unless value is none), no repeats")

    cited = raw["citation"]
    _keys(cited, {"accession", "section", "quote"}, f"{where}.citation")
    if not isinstance(cited["accession"], str) or not _ACCESSION.fullmatch(cited["accession"]):
        raise TableError(f"{where}: accession must look like 0000000000-00-000000")
    quote = _text(cited["quote"], f"{where}.citation.quote", company)
    if len(quote) > MAX_QUOTE_CHARS:
        raise TableError(f"{where}: keep the quote under {MAX_QUOTE_CHARS} characters")
    citation = Citation(
        cited["accession"], _text(cited["section"], f"{where}.citation.section", company), quote
    )
    description = _text(raw["description"], f"{where}.description", company)
    ordered = tuple(m for m in METRICS if m in affects)
    return Entry(value, description, raw["category"], ordered, citation)


def _value(
    raw: Any, name: str, where: str, vocabulary: Mapping[str, Mapping[str, str]]
) -> tuple[str, ...]:
    if name == "fiscal_year_end":
        if raw not in QUARTER_ENDS:
            raise TableError(f'{where}: value must be a quoted quarter-end date like "12-31"')
        return (raw,)
    words = raw if name in LIST_FIELDS else [raw]
    if not isinstance(words, list) or not words or not all(isinstance(w, str) for w in words):
        shape = "a non-empty list of words" if name in LIST_FIELDS else "one word"
        raise TableError(f"{where}: value must be {shape}")
    if len(set(words)) != len(words) or (NONE in words and len(words) > 1):
        raise TableError(f"{where}: value repeats a word or mixes {NONE!r} with others")
    allowed = set(vocabulary[name]) | ({NONE} if name in LIST_FIELDS else set())
    if undefined := set(words) - allowed:
        raise TableError(f"{where}: {sorted(undefined)} not defined in the vocabulary")
    return tuple(sorted(words))


def _text(raw: Any, where: str, company: str | None = None) -> str:
    """Reject text that is empty, unfinished, or about more than this one company.

    This is a word list, not understanding. It misses a paraphrase ("the largest lender"),
    a misspelling, or a product it does not list, and it can refuse an innocent sentence.
    It backs up the owner's review at Checkpoint 1a and does not replace it.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise TableError(f"{where}: must be non-empty text")
    if m := _UNFINISHED.search(raw):
        raise TableError(f"{where}: unfinished text, contains {m[0]!r}")
    for other, pattern in _NAMES.items():
        if other != company and (m := re.search(pattern, raw)):
            raise TableError(f"{where}: mentions another company, {m[0]!r}")
    if m := _NOT_COMPANY_LEVEL.search(raw):
        raise TableError(f"{where}: must describe one company only, contains {m[0]!r}")
    return raw.strip()


def _mapping(raw: Any, where: str) -> dict:
    if not isinstance(raw, dict):
        raise TableError(f"{where} must be a mapping, got {type(raw).__name__}")
    return raw


def _keys(raw: Any, required: set[str], where: str) -> None:
    found = set(_mapping(raw, where))
    if found != required:
        missing, extra = sorted(required - found), sorted(found - required, key=str)
        raise TableError(f"{where}: missing keys {missing}, unexpected keys {extra}")
