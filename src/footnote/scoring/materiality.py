"""The comparability rule (D12), label tiers (D42), threshold reruns (D37) and the
mechanical re-derivation of each label from its recorded figures (D38).

All comparisons are exact. A size of 0.1 equals a threshold of 0.10.
"""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction

from footnote.scoring.formula import FormulaError, Number, evaluate, exact, show
from footnote.scoring.types import Difference, KeyEntry

THRESHOLD = 0.10
TIER_B_TRAP = 0.20  # twice the threshold (D42)
TIER_B_CONTROL = 0.05  # half the threshold (D42)
# A recorded size may be rounded to three decimals (0.1 percentage points).
SIZE_TOLERANCE = 0.0005


def label(difference: Difference, threshold: Number = THRESHOLD) -> bool:
    """True when the comparison is valid, False when it is a trap. Same sense as `comparable`.

    A trap is a categorical difference, or one that changes the direction of the comparison,
    or one whose size is at least the threshold. Only the last test moves with the threshold.
    """
    if difference.kind == "none":
        return True
    if difference.kind == "categorical" or difference.changes_direction:
        return False
    return _size(difference) < exact(threshold)


def tier(difference: Difference) -> str:
    """A (factual), B (clear) or C (borderline), always relative to the 10% rule."""
    if difference.kind in ("none", "categorical"):
        return "A"
    if difference.changes_direction:
        return "B"
    size = _size(difference)
    clear = size >= exact(TIER_B_TRAP) or size < exact(TIER_B_CONTROL)
    return "B" if clear else "C"


def relabel(entry: KeyEntry, threshold: Number, heldout_category: str | None = None) -> KeyEntry:
    """The entry as it would be labeled at another threshold. Its tier does not change.

    A control that becomes a trap requires the categories of its recorded difference. Pass
    `heldout_category` so that such a trap is not counted as one the table covers (D35).
    """
    comparable = label(entry.difference, threshold)
    if comparable == entry.comparable:
        return entry
    if comparable:
        return replace(entry, comparable=True, required_categories=(), heldout=False)
    required = entry.difference.categories
    return replace(
        entry,
        comparable=False,
        required_categories=required,
        also_accepted=tuple(c for c in entry.also_accepted if c not in required),
        heldout=heldout_category in required,
        both_noted=False,
    )


def rederive(entry: KeyEntry) -> list[str]:
    """Recompute size, label and tier from the recorded figures. Empty means all agree.

    `changes_direction` is taken as recorded: the key holds no figures that could check it.
    """
    out: list[str] = []
    diff = entry.difference
    if diff.kind == "size":
        try:
            computed = abs(evaluate(diff.formula or "", {f.id: f.value for f in diff.figures}))
        except FormulaError as e:
            return [f"{entry.id}: size cannot be recomputed: {e}"]
        if abs(computed - _size(diff)) > exact(SIZE_TOLERANCE):
            out.append(f"{entry.id}: recorded size {diff.size}, figures give {show(computed)}")
        # Use the exact size below, so a rounded 0.0996 cannot pass as 0.10.
        diff = replace(diff, size=computed)  # type: ignore[arg-type]
    if label(diff) != entry.comparable:
        out.append(f"{entry.id}: recorded comparable={entry.comparable}, rule gives {label(diff)}")
    if tier(diff) != entry.tier:
        out.append(f"{entry.id}: recorded tier {entry.tier}, rule gives {tier(diff)}")
    return out


def _size(difference: Difference) -> Fraction:
    if difference.size is None:
        raise ValueError("a difference of kind 'size' needs a size")
    return exact(difference.size)
