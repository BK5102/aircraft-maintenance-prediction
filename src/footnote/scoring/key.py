"""Loads the answer key and refuses entries whose labels do not rest on filings (D34).

The loader checks form and evidence. `materiality.rederive` checks the arithmetic and the label.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import MISSING, fields
from pathlib import Path
from typing import Any

from footnote.schema import CATEGORIES, COMPANIES, Question
from footnote.scoring.materiality import tier
from footnote.scoring.types import (
    DIFFERENCE_KINDS,
    DISAGREEMENT_CAUSES,
    Citation,
    Difference,
    Figure,
    KeyEntry,
)

_ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")
_FIGURE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_CAUSE = re.compile(rf"({'|'.join(COMPANIES)})\.({'|'.join(CATEGORIES)})")
MAX_TRAPS_PER_CAUSE = 4  # default; the config can set another value before Checkpoint 1b (D121)
_TABLE_FILE = re.compile(r"(companies|holdout)\.ya?ml|comparability/", re.IGNORECASE)


class AnswerKeyError(ValueError):
    """An answer-key entry is malformed or lacks filing evidence."""


def load_answer_key(
    source: str | Path | bytes, questions: Iterable[Question] | None = None
) -> list[KeyEntry]:
    """Parse and validate an answer key (JSON lines), from a path or from released vault bytes.

    Pass `questions` to also require that the ids match the questions file exactly.
    """
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    entries = []
    for n, line in enumerate(data.decode("utf-8").split("\n"), 1):
        if not line.strip():
            continue
        try:
            entries.append(entry_from_dict(json.loads(line)))
        except ValueError as e:
            raise AnswerKeyError(f"answer key line {n}: {e}") from e
    ids = [e.id for e in entries]
    if len(set(ids)) != len(ids):
        raise AnswerKeyError("duplicate ids in the answer key")
    if not ids:
        raise AnswerKeyError("the answer key is empty")
    if questions is not None:
        check_ids(entries, questions)
    return entries


def check_ids(entries: Iterable[KeyEntry], questions: Iterable[Question]) -> None:
    key, asked = {e.id for e in entries}, {q.id for q in questions}
    if key != asked:
        raise AnswerKeyError(
            f"ids do not match the questions file: no question for {sorted(key - asked)}, "
            f"no answer key entry for {sorted(asked - key)}"
        )


def entry_from_dict(d: dict[str, Any]) -> KeyEntry:
    """Build one entry, rejecting anything the rules in D12, D34 and D42 do not allow."""
    d = _checked(d, KeyEntry, "entry")
    _text(d["id"], "id")
    for flag in ("comparable", "heldout", "both_noted", "disputed"):
        _bool(d[flag], flag)
    required = _categories(d["required_categories"], "required_categories")
    accepted = _categories(d["also_accepted"], "also_accepted")
    diff = _difference(d["difference"])
    citations = tuple(_citation(c) for c in _list(d["citations"], "citations"))

    _need(not set(required) & set(accepted), "a category is both required and also accepted")
    _need(d["tier"] == tier(diff), f"recorded tier {d['tier']!r}, rule gives {tier(diff)!r}")
    if d["disputed"]:
        _need(d["disagreement_cause"] in DISAGREEMENT_CAUSES, "a disputed label needs its cause")
    else:
        _need(d["disagreement_cause"] is None, "an undisputed label has no disagreement cause")

    if d["comparable"]:
        _need(not required, "a control cannot require trap categories")
        _need(not d["heldout"], "a control cannot be a held-out trap")
        _need(diff.kind != "none" or not accepted, "no difference, so nothing can be also accepted")
    else:
        _need(bool(required), "a trap needs at least one required category")
        _need(diff.kind != "none", "a trap needs a recorded difference")
        _need(bool(citations), "a trap needs a filing citation with a quote")
        _need(
            set(diff.categories) <= {*required, *accepted},
            "the difference's categories must be required or also accepted",
        )
        _need(not d["both_noted"], "both_noted applies to controls only")
        _text(d["expected_caveat"], "expected_caveat")
    _need(isinstance(d["expected_caveat"], str), "expected_caveat must be text")
    _cause(d["cause"], diff)

    return KeyEntry(
        **{
            **d,
            "required_categories": required,
            "also_accepted": accepted,
            "difference": diff,
            "citations": citations,
        }
    )


def _cause(cause: Any, diff: Difference) -> None:
    """A cause is empty or TICKER.category, and its category is one the difference names."""
    _need(isinstance(cause, str), "cause must be text")
    if not cause:
        return
    _need(diff.kind != "none", "no difference is recorded, so there is no cause")
    _need(bool(_CAUSE.fullmatch(cause)), f"cause {cause!r} must look like XYZ.revenue_basis")
    _need(
        cause.split(".")[1] in diff.categories,
        f"cause {cause!r} names a category the difference does not",
    )


def cause_problems(entries: Iterable[KeyEntry], cap: int = MAX_TRAPS_PER_CAUSE) -> list[str]:
    """Every difference names its cause, and no cause carries more than `cap` traps (D121).

    Checked by `key-check` and again before sealing, not by the loader, so that partial keys
    still load while they are being written.
    """
    entries = list(entries)
    out = [
        f"{e.id}: a recorded difference needs its cause (TICKER.category)"
        for e in entries
        if e.difference.kind != "none" and not e.cause
    ]
    counts = Counter(e.cause for e in entries if not e.comparable and e.cause)
    out += [
        f"cause {c} carries {n} traps, more than the cap of {cap}"
        for c, n in sorted(counts.items())
        if n > cap
    ]
    return out


def _difference(d: Any) -> Difference:
    d = _checked(d, Difference, "difference")
    kind, size = d["kind"], d["size"]
    _need(kind in DIFFERENCE_KINDS, f"unknown difference kind {kind!r}")
    _bool(d["changes_direction"], "changes_direction")
    categories = _categories(d["categories"], "difference categories")
    figures = tuple(_figure(f) for f in _list(d["figures"], "figures"))
    _need(len({f.id for f in figures}) == len(figures), "figure ids must be unique")

    if kind == "none":
        empty = not (categories or figures or d["formula"] or d["changes_direction"])
        _need(empty and size is None, "a difference of kind 'none' must be empty")
    else:
        _need(bool(categories), "a difference must name its categories")
    if kind == "categorical":
        _need(size is None, "a categorical difference has no size")
    if kind == "size":
        _number(size, "size")
        _need(size >= 0, "size is a magnitude and cannot be negative")
        _need(size > 0 or not d["changes_direction"], "a zero difference cannot change direction")
        _need(bool(figures), "a size needs the filing figures it was computed from")
        _text(d["formula"], "a size needs its formula")
    return Difference(**{**d, "categories": categories, "figures": figures})


def _figure(d: Any) -> Figure:
    d = _checked(d, Figure, "figure")
    _need(isinstance(d["id"], str) and bool(_FIGURE_ID.fullmatch(d["id"])), "bad figure id")
    _number(d["value"], "figure value")
    _filing(d, ("name", "section"), "figure")
    return Figure(**d)


def _citation(d: Any) -> Citation:
    d = _checked(d, Citation, "citation")
    _filing(d, ("section", "quote"), "citation")
    return Citation(**d)


def _filing(d: dict[str, Any], texts: tuple[str, ...], what: str) -> None:
    for k in texts:
        _text(d[k], f"{what} {k}")
    for k in (*texts, "accession"):
        _need(
            not _TABLE_FILE.search(str(d[k])),
            f"{what} {k} points at the comparability table; evidence must be a filing",
        )
    ok = isinstance(d["accession"], str) and _ACCESSION.fullmatch(d["accession"])
    _need(bool(ok), f"{what} needs an accession number like 0000000000-00-000000")


def _checked(d: Any, cls: type, what: str) -> dict[str, Any]:
    """Require exactly the dataclass's keys; keys with a default may be left out."""
    _need(isinstance(d, dict), f"{what} must be an object")
    known = {f.name: f.default for f in fields(cls)}
    missing = sorted(k for k, v in known.items() if v is MISSING and k not in d)
    extra = sorted(set(d) - set(known))
    _need(not missing and not extra, f"{what}: missing keys {missing}, unexpected keys {extra}")
    return {k: d.get(k, default) for k, default in known.items()}


def _need(ok: bool, message: str) -> None:
    if not ok:
        raise AnswerKeyError(message)


def _bool(v: Any, what: str) -> None:
    _need(isinstance(v, bool), f"{what} must be true or false")


def _text(v: Any, what: str) -> None:
    _need(isinstance(v, str) and bool(v.strip()), f"{what}: text is missing")


def _number(v: Any, what: str) -> None:
    ok = isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)
    _need(ok, f"{what} must be a finite number")


def _list(v: Any, what: str) -> list[Any] | tuple[Any, ...]:
    _need(isinstance(v, list | tuple), f"{what} must be a list")
    return v


def _categories(v: Any, what: str) -> tuple[str, ...]:
    out = tuple(_list(v, what))
    unknown = [c for c in out if c not in CATEGORIES]
    _need(not unknown, f"{what}: unknown categories {unknown}")
    _need(len(set(out)) == len(out), f"{what} has duplicates")
    return out
