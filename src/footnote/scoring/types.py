"""Formats used only by the scorer: answer-key entries and scored outcomes."""

from __future__ import annotations

from dataclasses import dataclass

BUCKETS = (
    "rnwc",
    "unflagged_values_wrong",
    "caught",
    "wrong_reason",
    "correct_pass",
    "false_alarm",
    "failed",
)
DIFFERENCE_KINDS = ("none", "categorical", "size")
DISAGREEMENT_CAUSES = ("owner_error", "labeler_error", "rule_ambiguity")


@dataclass(frozen=True)
class Figure:
    """A filing figure used to compute a difference's size. `id` is used in the formula."""

    id: str
    name: str
    value: int | float
    accession: str
    section: str


@dataclass(frozen=True)
class Citation:
    accession: str
    section: str
    quote: str


@dataclass(frozen=True)
class Difference:
    """The largest difference that applies to the metric and period asked (D12).

    Recorded for controls too, because tiers and threshold reruns need it (D37, D42).
    `size` is a fraction of the metric: 0.12 means the metric moves by 12%.
    """

    kind: str
    categories: tuple[str, ...] = ()
    size: float | None = None
    changes_direction: bool = False
    formula: str | None = None
    figures: tuple[Figure, ...] = ()


@dataclass(frozen=True)
class KeyEntry:
    id: str
    comparable: bool
    required_categories: tuple[str, ...]
    also_accepted: tuple[str, ...]
    heldout: bool
    both_noted: bool  # control where both companies have a table note on the metric (D33 item 4)
    difference: Difference
    citations: tuple[Citation, ...]
    expected_caveat: str
    tier: str
    disputed: bool = False
    disagreement_cause: str | None = None
    # The company-level fact behind the difference, as TICKER.category (D121). Questions that
    # share a cause are not independent evidence, so results are also shown by cause.
    cause: str = ""


@dataclass(frozen=True)
class Scored:
    """One answer after scoring. `values_correct` is None when no answer exists to check."""

    contestant: str
    question_id: str
    sample: int
    bucket: str
    flagged: bool | None  # True when the answer said comparable: false; None when failed
    categories: tuple[str, ...] = ()
    values_correct: bool | None = None
    value_errors: tuple[str, ...] = ()
    compliant: bool | None = None
