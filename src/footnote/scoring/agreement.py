"""Agreement between the owner's first labels and the blind labeler's (D36, D38).

Agreement is measured on a frozen snapshot of the owner's labels, taken before the labeler
runs. Measuring it on the settled key would count every corrected label as an agreement.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from footnote.labeler.prompt import Label
from footnote.schema import CATEGORIES, read_jsonl
from footnote.scoring.types import DISAGREEMENT_CAUSES, Citation, KeyEntry

AMBIGUITY_LIMIT = 3  # D38: 3 or more disagreements traced to the rule block sealing


class AgreementError(ValueError):
    """Labels, settlements and the answer key do not fit together."""


# ---------------------------------------------------------------- the owner's first labels


@dataclass(frozen=True)
class OwnerLabel:
    id: str
    comparable: bool
    categories: tuple[str, ...]
    also_accepted: tuple[str, ...]


def snapshot_owner_labels(entries: Sequence[KeyEntry], path: str | Path) -> list[OwnerLabel]:
    """Freeze the owner's labels before the blind labeler runs. Refuses to overwrite."""
    labels = [
        OwnerLabel(e.id, e.comparable, e.required_categories, e.also_accepted) for e in entries
    ]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x", encoding="utf-8", newline="") as f:
        f.writelines(json.dumps(asdict(x), sort_keys=True) + "\n" for x in labels)
    return labels


def load_owner_labels(path: str | Path) -> list[OwnerLabel]:
    out = []
    for d in read_jsonl(path):
        cats = (*d["categories"], *d["also_accepted"])
        if not isinstance(d["comparable"], bool) or any(c not in CATEGORIES for c in cats):
            raise AgreementError(f"bad owner label {d.get('id')!r} in {path}")
        out.append(
            OwnerLabel(d["id"], d["comparable"], tuple(d["categories"]), tuple(d["also_accepted"]))
        )
    return out


def load_labels(path: str | Path) -> list[Label]:
    return [Label.from_dict(d) for d in read_jsonl(path)]


# ---------------------------------------------------------------- agreement on yes or no


@dataclass(frozen=True)
class FlagAgreement:
    """Two raters on one yes/no question. `kappa` is None when it is undefined.

    Counts are named (first rater, second rater); "yes" means comparable.
    """

    yes_yes: int
    yes_no: int
    no_yes: int
    no_no: int

    @property
    def n(self) -> int:
        return self.yes_yes + self.yes_no + self.no_yes + self.no_no

    @property
    def observed(self) -> Fraction | None:
        return Fraction(self.yes_yes + self.no_no, self.n) if self.n else None

    @property
    def expected(self) -> Fraction | None:
        """Agreement two raters with these totals would reach by chance."""
        if not self.n:
            return None
        a_yes, b_yes = self.yes_yes + self.yes_no, self.yes_yes + self.no_yes
        return Fraction(a_yes * b_yes + (self.n - a_yes) * (self.n - b_yes), self.n**2)

    @property
    def kappa(self) -> Fraction | None:
        po, pe = self.observed, self.expected
        if po is None or pe is None or pe == 1:
            return None
        return (po - pe) / (1 - pe)

    @property
    def kappa_note(self) -> str:
        if not self.n:
            return "undefined: no question has both labels"
        if self.expected == 1:
            return "undefined: both labelers gave every question the same one answer"
        return ""

    def to_dict(self) -> dict[str, Any]:
        def share(top: int, bottom: int) -> float | None:
            return top / bottom if bottom else None

        split = self.yes_no + self.no_yes
        return {
            **asdict(self),
            "n": self.n,
            "percent_agreement": _float(self.observed),
            "expected_by_chance": _float(self.expected),
            "kappa": _float(self.kappa),
            "kappa_note": self.kappa_note,
            # Byrt et al.: report prevalence and bias next to kappa.
            "prevalence_index": share(abs(self.yes_yes - self.no_no), self.n),
            "bias_index": share(abs(self.yes_no - self.no_yes), self.n),
            # Cicchetti and Feinstein: agreement on each answer separately.
            "agreement_on_comparable": share(2 * self.yes_yes, 2 * self.yes_yes + split),
            "agreement_on_not_comparable": share(2 * self.no_no, 2 * self.no_no + split),
        }


def flag_agreement(pairs: Sequence[tuple[bool, bool]]) -> FlagAgreement:
    c = Counter(pairs)
    return FlagAgreement(c[True, True], c[True, False], c[False, True], c[False, False])


def _float(x: Fraction | None) -> float | None:
    return None if x is None else float(x)


# ---------------------------------------------------------------- disagreements


@dataclass(frozen=True)
class Settlement:
    """How the owner settled one disagreement: the cause, a filing quote and a reason (D38)."""

    id: str
    cause: str
    evidence: Citation
    reason: str

    def __post_init__(self) -> None:
        if self.cause not in DISAGREEMENT_CAUSES:
            raise AgreementError(f"{self.id}: cause must be one of {DISAGREEMENT_CAUSES}")
        if not self.reason.strip() or not all(v.strip() for v in asdict(self.evidence).values()):
            raise AgreementError(f"{self.id}: a settlement needs a filing quote and a reason")

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Settlement:
        try:
            return cls(d["id"], d["cause"], Citation(**d["evidence"]), d["reason"])
        except (KeyError, TypeError) as err:
            raise AgreementError(f"malformed settlement: {err!r}") from err


@dataclass(frozen=True)
class Disagreement:
    id: str
    kind: str  # flag, categories or no_label
    owner: OwnerLabel
    labeler: Label | None
    settlement: Settlement | None


@dataclass(frozen=True)
class AgreementReport:
    flags: FlagAgreement
    n_questions: int
    n_unlabeled: int
    both_trap: int
    categories_exact: int
    categories_accepted: int
    disagreements: tuple[Disagreement, ...]
    undisputed: tuple[str, ...]
    round: int

    @property
    def causes(self) -> dict[str, int]:
        c = Counter(d.settlement.cause for d in self.disagreements if d.settlement)
        return {cause: c[cause] for cause in DISAGREEMENT_CAUSES}

    @property
    def unsettled(self) -> tuple[str, ...]:
        return tuple(d.id for d in self.disagreements if d.settlement is None)

    def blocks(self) -> list[str]:
        """Reasons the answer key may not be sealed yet. Empty means the gate is open."""
        out = []
        if self.unsettled:
            out.append(f"disagreements without a settlement: {list(self.unsettled)}")
        n = self.causes["rule_ambiguity"]
        if n >= AMBIGUITY_LIMIT:
            what = (
                "revise the D12 rule and relabel every question"
                if self.round == 1
                else "expert review is now triggered (D43, trigger 1)"
            )
            out.append(f"{n} disagreements trace to rule ambiguity in round {self.round}: {what}")
        return out

    def summary(self) -> dict[str, Any]:
        """Counts only. Names no question, so it is safe to commit."""

        def share(k: int, n: int) -> float | None:
            return k / n if n else None

        agreed = self.flags.yes_yes + self.flags.no_no
        return {
            "round": self.round,
            "n_questions": self.n_questions,
            "n_unlabeled": self.n_unlabeled,
            # A question the labeler failed on counts as not agreed here; kappa leaves it out.
            "percent_agreement_all_questions": share(agreed, self.n_questions),
            "flag": self.flags.to_dict(),
            "both_called_trap": self.both_trap,
            "categories_exact": share(self.categories_exact, self.both_trap),
            "categories_within_accepted": share(self.categories_accepted, self.both_trap),
            "n_disagreements": len(self.disagreements),
            "causes": self.causes,
            "n_unsettled": len(self.unsettled),
            "n_undisputed": len(self.undisputed),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "blocks": self.blocks(),
            "undisputed": list(self.undisputed),
            "disagreements": [asdict(d) for d in self.disagreements],
        }


def _by_id(items: Sequence[Any], what: str) -> dict[str, Any]:
    out = {x.id: x for x in items}
    if len(out) != len(items):
        raise AgreementError(f"{what} repeat an id")
    return out


def compare_labels(
    owner: Sequence[OwnerLabel],
    labeler: Sequence[Label],
    settlements: Sequence[Settlement] = (),
    round: int = 1,
) -> AgreementReport:
    """A question is undisputed only if the flag and the exact category set both match."""
    a, b = _by_id(owner, "owner labels"), _by_id(labeler, "labeler labels")
    s = _by_id(settlements, "settlements")
    if not a or set(b) - set(a):
        raise AgreementError(f"labels for unknown questions: {sorted(set(b) - set(a))}")
    if round < 1:
        raise AgreementError("round starts at 1")

    pairs, disagreements, undisputed = [], [], []
    both_trap = exact = accepted = 0
    for i, mine in sorted(a.items()):
        other = b.get(i)
        kind = "no_label" if other is None else None
        if other is not None:
            pairs.append((mine.comparable, other.comparable))
            named, need = set(other.categories), set(mine.categories)
            if mine.comparable != other.comparable:
                kind = "flag"
            elif not mine.comparable:
                both_trap += 1
                exact += named == need
                accepted += need <= named <= need | set(mine.also_accepted)
                kind = None if named == need else "categories"
        if kind is None:
            undisputed.append(i)
        else:
            disagreements.append(Disagreement(i, kind, mine, other, s.get(i)))
    stray = sorted(set(s) - {d.id for d in disagreements})
    if stray:
        raise AgreementError(f"settlements for questions without a disagreement: {stray}")
    return AgreementReport(
        flags=flag_agreement(pairs),
        n_questions=len(a),
        n_unlabeled=len(set(a) - set(b)),
        both_trap=both_trap,
        categories_exact=exact,
        categories_accepted=accepted,
        disagreements=tuple(disagreements),
        undisputed=tuple(undisputed),
        round=round,
    )


def key_mismatches(
    entries: Sequence[KeyEntry], owner: Sequence[OwnerLabel], report: Mapping[str, Any]
) -> list[str]:
    """Where the settled key does not follow from the first labels and the settlements.

    `report` is AgreementReport.to_dict(), as saved. A label may differ from the owner's first
    label only on a disputed question; anything else is a change nobody recorded.
    """
    log = {d["id"]: d for d in report["disagreements"]}
    first = _by_id(owner, "owner labels")
    out = []
    if set(first) != set(log) | set(report["undisputed"]):
        out.append("the agreement report and the owner's first labels cover different questions")
    if set(first) != {e.id for e in entries}:
        out.append("the answer key and the owner's first labels cover different questions")
    for e in entries:
        if e.id not in first:
            continue
        d = log.get(e.id)
        if e.disputed != (d is not None):
            out.append(f"{e.id}: disputed is {e.disputed}, the report says {d is not None}")
        cause = ((d or {}).get("settlement") or {}).get("cause")
        if e.disagreement_cause != cause:
            out.append(f"{e.id}: cause {e.disagreement_cause}, the report says {cause}")
        now = (e.comparable, set(e.required_categories))
        if d is None and now != (first[e.id].comparable, set(first[e.id].categories)):
            out.append(f"{e.id}: the label changed but no disagreement is recorded")
    return out


def write_report(report: AgreementReport, path: str | Path) -> None:
    """Save the full report. It names test labels, so it belongs in the sealed folder."""
    p = Path(path)
    if "sealed" not in p.resolve().parts:
        raise AgreementError("the agreement report names test labels; save it in a sealed/ folder")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x", encoding="utf-8", newline="") as f:
        json.dump(report.to_dict(), f, indent=2, sort_keys=True)
