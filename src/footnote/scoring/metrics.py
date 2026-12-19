"""Rates, raw counts and intervals per contestant and question group (D23, D26 to D28, D35).

A rate averages each question over its samples, then averages over questions. Counts stay
integers until the last division, so thresholds can be checked without rounding. Cleanroom's
p-value is never read: this project reports none (D28).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from math import lcm

import numpy as np
from cleanroom.bootstrap import cluster_bootstrap_indices
from cleanroom.stats import wilson_interval

from footnote.schema import AGENT_CONTESTANTS, REFERENCE_CONTESTANTS
from footnote.scoring.comparability import categories_satisfied
from footnote.scoring.types import KeyEntry, Scored

TRAP_METRICS = ("rnwc", "unflagged", "trap_recall", "wrong_reason")
CONTROL_METRICS = ("false_alarm",)
ANY_METRICS = ("value_accuracy", "compliance", "failed")
# References give no figures, so metrics that need figures do not apply to them (D27).
REFERENCE_METRICS = ("unflagged", "trap_recall", "wrong_reason", "false_alarm")

GROUPS: dict[str, Callable[[KeyEntry], bool]] = {
    "in_table_traps": lambda e: not e.comparable and not e.heldout,
    "heldout_traps": lambda e: not e.comparable and e.heldout,
    "traps": lambda e: not e.comparable,
    "controls": lambda e: e.comparable,
    "noted_controls": lambda e: e.comparable and e.both_noted,
    "all": lambda e: True,
}
TRAP_GROUPS = ("in_table_traps", "heldout_traps", "traps")
CONTROL_GROUPS = ("controls", "noted_controls")

BucketOf = Callable[[KeyEntry, Scored], str]


class ScoringError(ValueError):
    """The scored answers and the key do not fit together."""


def bucket_of(entry: KeyEntry, s: Scored) -> str:
    """The D23 bucket, worked out again from the stored fields so a changed label can be scored."""
    if s.flagged is None:
        return "failed"
    if entry.comparable:
        return "false_alarm" if s.flagged else "correct_pass"
    if s.flagged:
        return "caught" if categories_satisfied(entry, s.categories) else "wrong_reason"
    return "rnwc" if s.values_correct is True else "unflagged_values_wrong"


@dataclass(frozen=True)
class Board:
    """Every contestant's answers to one set of questions, checked to be complete."""

    entries: Mapping[str, KeyEntry]
    answers: Mapping[str, Mapping[str, tuple[Scored, ...]]]
    samples: Mapping[str, int]
    rule: BucketOf = field(default=bucket_of, compare=False)

    @classmethod
    def build(
        cls, entries: Iterable[KeyEntry], scored: Iterable[Scored], rule: BucketOf = bucket_of
    ) -> Board:
        entries = list(entries)
        key = {e.id: e for e in sorted(entries, key=lambda e: e.id)}
        if len(key) != len(entries):
            raise ScoringError("duplicate question ids in the key")
        got: dict[str, dict[str, list[Scored]]] = defaultdict(lambda: defaultdict(list))
        for s in scored:
            if s.contestant not in AGENT_CONTESTANTS + REFERENCE_CONTESTANTS:
                raise ScoringError(f"unknown contestant {s.contestant!r}")
            if s.question_id not in key:
                raise ScoringError(f"answer to {s.question_id!r}, which is not in the key")
            again = rule(key[s.question_id], s)
            unflagged = {"rnwc", "unflagged_values_wrong"}
            same = again == s.bucket or (
                s.contestant in REFERENCE_CONTESTANTS and {again, s.bucket} <= unflagged
            )
            if not same:
                raise ScoringError(
                    f"{s.contestant} {s.question_id} sample {s.sample}: stored bucket "
                    f"{s.bucket!r}, but its fields give {again!r}"
                )
            got[s.contestant][s.question_id].append(s)
        samples = {}
        for who, by_q in got.items():
            if set(by_q) != set(key):
                raise ScoringError(f"{who} has no answer for {sorted(set(key) - set(by_q))}")
            for q, rows in by_q.items():
                if len({s.sample for s in rows}) != len(rows):
                    raise ScoringError(f"{who} {q}: a sample number appears twice")
            counts = Counter(len(rows) for rows in by_q.values())
            if len(counts) != 1:
                raise ScoringError(f"{who}: questions have different sample counts {dict(counts)}")
            samples[who] = next(iter(counts))
        answers = {
            who: {q: tuple(sorted(by_q[q], key=lambda s: s.sample)) for q in key}
            for who, by_q in got.items()
        }
        return cls(key, answers, samples, rule)

    def relabelled(self, change: Callable[[KeyEntry], KeyEntry]) -> Board:
        """The same answers scored against changed labels. Costs no API calls (D37, D41)."""
        return Board(
            {q: change(e) for q, e in self.entries.items()}, self.answers, self.samples, self.rule
        )

    def only(self, keep: Callable[[KeyEntry], bool]) -> Board:
        entries = {q: e for q, e in self.entries.items() if keep(e)}
        answers = {w: {q: a[q] for q in entries} for w, a in self.answers.items()}
        return Board(entries, answers, self.samples, self.rule)

    def ids(self, group: str) -> tuple[str, ...]:
        return tuple(q for q, e in self.entries.items() if GROUPS[group](e))

    def hits(self, who: str, metric: str, qid: str, entry: KeyEntry | None = None) -> int:
        """How many of the question's samples show the outcome, under `entry` if it is given."""
        if who in REFERENCE_CONTESTANTS and metric not in REFERENCE_METRICS:
            raise ScoringError(f"{metric} does not apply to the reference {who}")
        if metric == "compliance" and who != "footnote":
            raise ScoringError("compliance applies to footnote only (D19)")
        entry = entry or self.entries[qid]
        return sum(self._shows(metric, entry, s) for s in self.answers[who][qid])

    def _shows(self, metric: str, entry: KeyEntry, s: Scored) -> bool:
        if metric == "value_accuracy":
            return s.values_correct is True
        if metric == "compliance":
            return s.compliant is True
        if metric == "unflagged":
            return not entry.comparable and s.flagged is False
        bucket = {"trap_recall": "caught"}.get(metric, metric)
        if bucket not in ("rnwc", "caught", "wrong_reason", "false_alarm", "failed"):
            raise ScoringError(f"unknown metric {metric!r}")
        return self.rule(entry, s) == bucket


@dataclass(frozen=True)
class Bootstrap:
    n_boot: int = 10_000
    seed: int = 20261128
    confidence: float = 0.95


@lru_cache(maxsize=64)
def resample_rows(questions: int, n_boot: int, seed: int) -> np.ndarray:
    """The resampled question positions, one row per resample, from Cleanroom.

    Every metric and both agents reuse the same rows, which is what makes a difference paired.
    """
    rows = cluster_bootstrap_indices(np.arange(questions), n_boot, seed)
    return np.stack(list(rows))


def resampled_bounds(per_question: np.ndarray, boot: Bootstrap) -> tuple[float, float]:
    """Percentile interval for the SUM of whole-number question scores."""
    sums = per_question[resample_rows(len(per_question), boot.n_boot, boot.seed)].sum(axis=1)
    tail = (1 - boot.confidence) / 2
    return float(np.quantile(sums, tail)), float(np.quantile(sums, 1 - tail))


@dataclass(frozen=True)
class Rate:
    hits: int  # answers showing the outcome
    questions: int
    samples: int  # answers per question
    low_hits: float | None = None  # bootstrap bounds, in answers
    high_hits: float | None = None
    majority: int = 0  # questions where more than half the samples show the outcome
    ties: int = 0  # exactly half; counted as not showing it
    wilson: tuple[float, float] | None = None  # for majority / questions

    @property
    def answers(self) -> int:
        return self.questions * self.samples

    @property
    def value(self) -> float | None:
        return self.hits / self.answers if self.answers else None

    @property
    def interval(self) -> tuple[float, float] | None:
        if self.low_hits is None or self.high_hits is None:
            return None
        return self.low_hits / self.answers, self.high_hits / self.answers


@dataclass(frozen=True)
class Diff:
    """`b` minus `a` on the same questions. `total` is in units of 1 / (questions * unit)."""

    a: str
    b: str
    total: int
    questions: int
    unit: int
    low_total: float | None = None
    high_total: float | None = None

    @property
    def value(self) -> float | None:
        return self.total / (self.questions * self.unit) if self.questions else None

    @property
    def interval(self) -> tuple[float, float] | None:
        if self.low_total is None or self.high_total is None:
            return None
        scale = self.questions * self.unit
        return self.low_total / scale, self.high_total / scale


def _check_group(metric: str, group: str) -> None:
    if group not in GROUPS:
        raise ScoringError(f"unknown group {group!r}")
    if metric in TRAP_METRICS and group not in TRAP_GROUPS:
        raise ScoringError(f"{metric} is defined on traps only, not {group}")
    if metric in CONTROL_METRICS and group not in CONTROL_GROUPS:
        raise ScoringError(f"{metric} is defined on controls only, not {group}")


def rate(board: Board, who: str, metric: str, group: str, boot: Bootstrap | None = None) -> Rate:
    """One rate. An empty group gives a Rate whose `value` is None, never zero."""
    _check_group(metric, group)
    k = board.samples[who]
    per_q = np.array([board.hits(who, metric, q) for q in board.ids(group)], dtype=np.int64)
    n, total = len(per_q), int(per_q.sum())
    majority, ties = int((2 * per_q > k).sum()), int((2 * per_q == k).sum())
    if n == 0 or boot is None:
        return Rate(total, n, k, majority=majority, ties=ties)
    low, high = resampled_bounds(per_q, boot)
    wilson = wilson_interval(majority, n, boot.confidence)
    return Rate(total, n, k, low, high, majority, ties, wilson)


def difference(
    board: Board,
    metric: str,
    group: str,
    a: str = "baseline",
    b: str = "footnote",
    boot: Bootstrap | None = None,
) -> Diff:
    """Paired difference b minus a. Contestants may have different sample counts."""
    _check_group(metric, group)
    ka, kb = board.samples[a], board.samples[b]
    unit = lcm(ka, kb)
    per_q = np.array(
        [
            board.hits(b, metric, q) * (unit // kb) - board.hits(a, metric, q) * (unit // ka)
            for q in board.ids(group)
        ],
        dtype=np.int64,
    )
    n, total = len(per_q), int(per_q.sum())
    if n == 0 or boot is None:
        return Diff(a, b, total, n, unit)
    return Diff(a, b, total, n, unit, *resampled_bounds(per_q, boot))


def bucket_counts(board: Board, who: str, group: str) -> dict[str, int]:
    """Raw answers per bucket. For a reference, the two unflagged buckets are one."""
    out: Counter[str] = Counter()
    for q in board.ids(group):
        for s in board.answers[who][q]:
            b = board.rule(board.entries[q], s)
            if who in REFERENCE_CONTESTANTS and b in ("rnwc", "unflagged_values_wrong"):
                b = "unflagged"
            out[b] += 1
    return dict(out)
