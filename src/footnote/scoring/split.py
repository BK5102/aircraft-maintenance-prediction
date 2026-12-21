"""Seeded, stratified split of the question and answer-key files into dev and test.

Dev files are committed. Test files go to the gitignored sealed folder (D39). All held-out
questions go to test (D35). Every in-table category, and the controls, appear in both sets (D15).

The split is drawn by rejection sampling from one seed: shuffle inside each stratum, take the
fixed quota for dev, and redraw (continuing the same random stream) until the coverage rules
hold. The seed and the number of draws are recorded, so the same files always split the same way.
"""

from __future__ import annotations

import json
import random
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from cleanroom.provenance import file_sha256

from footnote.schema import Question, load_questions, read_jsonl
from footnote.scoring.types import KeyEntry

CONTROL = "control"
MAX_DRAWS = 10_000
_ID = re.compile(r"q\d{1,3}")


class SplitError(ValueError):
    """The files cannot be split under the rules, or the split would overwrite something."""


@dataclass(frozen=True)
class Split:
    dev: tuple[str, ...]
    test: tuple[str, ...]
    seed: int
    draws: int
    dev_quota: dict[str, int]


def check_pair(questions: Sequence[Question], entries: Sequence[KeyEntry]) -> None:
    """Every question has exactly one key entry, and ids carry no hint of the label."""
    q, k = [x.id for x in questions], [e.id for e in entries]
    for name, ids in (("questions", q), ("answer key", k)):
        repeated = sorted(i for i, n in Counter(ids).items() if n > 1)
        if repeated:
            raise SplitError(f"{name} repeats ids {repeated}")
    if set(q) != set(k):
        raise SplitError(
            f"ids do not match: without a key entry {sorted(set(q) - set(k))}, "
            f"without a question {sorted(set(k) - set(q))}"
        )
    bad = sorted(i for i in q if not _ID.fullmatch(i))
    if bad:
        raise SplitError(f"ids must be neutral, like q7, so they cannot hint at a label: {bad}")


def strata(entries: Sequence[KeyEntry]) -> dict[str, str]:
    """Stratum of each question that is not held out.

    A trap with several required categories is filed under its rarest one, because the rarest
    label is the one a random split is most likely to lose.
    """
    open_ = [e for e in entries if not e.heldout]
    counts = Counter(c for e in open_ if not e.comparable for c in e.required_categories)
    out = {}
    for e in open_:
        if e.comparable:
            out[e.id] = CONTROL
        elif not e.required_categories:
            raise SplitError(f"trap {e.id} has no required category")
        else:
            out[e.id] = min(e.required_categories, key=lambda c: (counts[c], c))
    return out


def _quotas(sizes: Mapping[str, int], n_dev: int) -> dict[str, int]:
    """Proportional dev quotas by largest remainder, at least 1 in dev and 1 in test."""
    small = sorted(s for s, n in sizes.items() if n < 2)
    if small:
        raise SplitError(f"these strata have fewer than 2 questions, so cannot be split: {small}")
    if not len(sizes) <= n_dev <= sum(sizes.values()) - len(sizes):
        raise SplitError(f"{n_dev} dev questions cannot cover {len(sizes)} strata in both sets")
    total = sum(sizes.values())
    exact = {s: Fraction(n * n_dev, total) for s, n in sizes.items()}
    quota = {s: min(max(1, int(exact[s])), sizes[s] - 1) for s in sizes}
    while sum(quota.values()) != n_dev:
        step = 1 if sum(quota.values()) < n_dev else -1
        movable = [s for s in sizes if 1 <= quota[s] + step <= sizes[s] - 1]
        # Furthest below (or above) the exact share moves first; names break ties.
        s = min(movable, key=lambda s: (step * (quota[s] - exact[s]), s))
        quota[s] += step
    return quota


def _problem(
    dev: set[str], questions: Mapping[str, Question], entries: Sequence[KeyEntry]
) -> str | None:
    open_traps = [e for e in entries if not e.heldout and not e.comparable]
    for cat in sorted({c for e in open_traps for c in e.required_categories}):
        sides = {e.id in dev for e in open_traps if cat in e.required_categories}
        if len(sides) < 2:
            return f"category {cat} is missing from one set"
    noted = [e.id for e in entries if e.both_noted]
    if noted and all(i in dev for i in noted):
        return "no control with table notes is left in test"

    def target(i: str) -> tuple[frozenset[str], ...]:
        q = questions[i]
        return frozenset(q.companies), frozenset(q.metrics), frozenset(q.periods)

    dev_targets = {target(i) for i in dev}
    if any(target(i) in dev_targets for i in questions if i not in dev):
        return "a dev and a test question ask for the same companies, metrics and periods"
    return None


def make_split(
    questions: Sequence[Question], entries: Sequence[KeyEntry], *, seed: int, n_dev: int = 8
) -> Split:
    check_pair(questions, entries)
    for e in entries:
        if e.heldout and e.comparable:
            raise SplitError(f"{e.id} is marked held out but is a control; held-out means a trap")
    by_id = {q.id: q for q in questions}
    stratum = strata(entries)
    members: dict[str, list[str]] = {}
    for i in sorted(stratum):
        members.setdefault(stratum[i], []).append(i)
    if CONTROL not in members:
        raise SplitError("there are no controls to split")
    quota = _quotas({s: len(m) for s, m in members.items()}, n_dev)

    rng = random.Random(seed)
    why = None
    for draw in range(1, MAX_DRAWS + 1):
        dev = {i for s in sorted(members) for i in rng.sample(members[s], quota[s])}
        why = _problem(dev, by_id, entries)
        if why is None:
            test = tuple(sorted(set(by_id) - dev))
            return Split(tuple(sorted(dev)), test, seed, draw, quota)
    raise SplitError(f"no valid split in {MAX_DRAWS} draws; last problem: {why}")


def _rows(path: str | Path, ids: set[str], *, complete: bool) -> dict[str, dict[str, Any]]:
    rows = read_jsonl(path)
    by_id = {r.get("id"): r for r in rows}
    if len(by_id) != len(rows):
        raise SplitError(f"{path} repeats an id")
    extra, missing = set(by_id) - ids, ids - set(by_id)
    if extra or (complete and missing):
        raise SplitError(f"{path}: unknown ids {sorted(map(str, extra))}, missing {missing or ''}")
    return by_id


def split_files(
    questions_path: str | Path,
    key_path: str | Path,
    *,
    dev_dir: str | Path,
    sealed_dir: str | Path,
    record_path: str | Path,
    seed: int,
    n_dev: int = 8,
    label_files: Mapping[str, str | Path] | None = None,
) -> Split:
    """Write questions_, answer_key_ and any label files as `<name>_{dev,test}.jsonl`.

    `label_files` maps a name (labeler_b, owner_labels) to a JSONL file with one row per id;
    rows may be missing there, because a labeler can fail. Nothing is written if any target
    exists. The record is safe to commit: it never names the held-out category or a test label.
    """
    from footnote.scoring.key import load_answer_key

    questions, entries = load_questions(questions_path), load_answer_key(key_path)
    split = make_split(questions, entries, seed=seed, n_dev=n_dev)
    ids = {q.id for q in questions}
    sources = {
        "questions": _rows(questions_path, ids, complete=True),
        "answer_key": _rows(key_path, ids, complete=True),
    }
    for name, path in (label_files or {}).items():
        if name in sources:
            raise SplitError(f"label file name {name!r} is reserved")
        sources[name] = _rows(path, ids, complete=False)

    dev_dir, sealed_dir, record_path = Path(dev_dir), Path(sealed_dir), Path(record_path)
    if dev_dir.resolve() == sealed_dir.resolve():
        raise SplitError("dev files and sealed test files must go to different folders")
    if record_path.resolve().is_relative_to(sealed_dir.resolve()):
        raise SplitError("the split record must be committed, so it cannot be in the sealed folder")
    targets = {}
    for name in sources:
        targets[dev_dir / f"{name}_dev.jsonl"] = (name, split.dev)
        targets[sealed_dir / f"{name}_test.jsonl"] = (name, split.test)
    existing = [str(p) for p in (*targets, record_path) if p.exists()]
    if existing:
        raise SplitError(f"refusing to overwrite {existing}")

    for path, (name, side) in targets.items():
        _write_new(
            path,
            "".join(json.dumps(sources[name][i]) + "\n" for i in side if i in sources[name]),
        )
    record = {
        "seed": seed,
        "draws": split.draws,
        "dev_ids": list(split.dev),
        "n_dev": len(split.dev),
        "n_test": len(split.test),
        "n_heldout": sum(e.heldout for e in entries),
        "dev_quota": split.dev_quota,
        "sha256": {p.name: file_sha256(p) for p in targets},
    }
    _write_new(record_path, json.dumps(record, indent=2, sort_keys=True) + "\n")
    return split


def _write_new(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # "x" refuses to overwrite; newline="" keeps \n on Windows so hashes match everywhere.
    with path.open("x", encoding="utf-8", newline="") as f:
        f.write(text)
