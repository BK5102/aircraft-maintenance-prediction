"""How few wrong labels would overturn each conclusion (D41). Exact up to the cap.

Every conclusion depends only on sums over questions, so a label change matters only through
what it adds to those sums. Two sets of changes that add up to the same totals are the same
set as far as the conclusion is concerned. The search walks the questions once and keeps each
distinct total it can reach with 1, 2, ... changes, instead of listing every combination.
Nothing is skipped: tests compare it with a plain listing of every combination.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, replace
from math import lcm

from footnote.schema import CATEGORIES
from footnote.scoring.hypotheses import (
    all_hold,
    h1_holds,
    h2_alarms_hold,
    h2_rnwc_holds,
    h2_values_hold,
    h3_holds,
)
from footnote.scoring.metrics import GROUPS, Board
from footnote.scoring.types import KeyEntry

MAX_CHANGES = 6
EXPERT_TRIGGER = 2  # D43, trigger 3

Totals = tuple[int, ...]


@dataclass(frozen=True)
class Conclusion:
    """`adds` is one question's share of the totals under a label; `verdict` reads the totals.

    A verdict of None means a group is empty, so there is no conclusion to reverse.
    `parts` is set when the conclusion is that all the parts hold. It only speeds the search up.
    """

    name: str
    adds: Callable[[str, KeyEntry], Totals]
    verdict: Callable[[Totals], object]
    parts: tuple[Conclusion, ...] = ()


@dataclass(frozen=True)
class Fragility:
    name: str
    verdict: object  # the conclusion as it stands; None when it cannot be judged
    changes: int | None  # None when no reversal was found within `searched`
    searched: int
    example: tuple[str, ...] = ()  # one smallest set of question ids
    involved: tuple[str, ...] = ()  # every question that is in at least one smallest set

    def __str__(self) -> str:
        if self.verdict is None:
            return "not evaluable"
        return f"more than {self.searched}" if self.changes is None else str(self.changes)


def heldout_category(board: Board) -> str | None:
    """The one category every held-out trap requires, or None if there are no held-out traps."""
    sets = [set(e.required_categories) for e in board.entries.values() if e.heldout]
    if not sets:
        return None
    shared = set.intersection(*sets)
    if len(shared) != 1:
        raise ValueError(f"held-out traps should share exactly one category, found {shared}")
    return shared.pop()


def alternative_labels(entry: KeyEntry, heldout: str | None) -> Iterator[KeyEntry]:
    """Every label one change away: the other answer, or one required category edited.

    An edit swaps, adds or drops one category. A trap belongs to the held-out group when the
    held-out category is put into its required list, and leaves it when that category is
    taken out. Also-accepted categories were settled for the old label, so they are cleared.
    """

    def trap(required: tuple[str, ...]) -> KeyEntry:
        before, after = heldout in entry.required_categories, heldout in required
        held = entry.heldout if before == after else after
        return replace(
            entry,
            comparable=False,
            required_categories=required,
            also_accepted=(),
            heldout=held,
            both_noted=False,
        )

    if entry.comparable:
        for c in CATEGORIES:
            yield trap((c,))
        return
    yield replace(entry, comparable=True, required_categories=(), also_accepted=(), heldout=False)
    old = entry.required_categories
    rest = [c for c in CATEGORIES if c not in old]
    for i in range(len(old)):
        kept = old[:i] + old[i + 1 :]
        if kept:
            yield trap(kept)
        for new in rest:
            yield trap(tuple(sorted((*kept, new))))
    for new in rest:
        yield trap(tuple(sorted((*old, new))))


def _minus(a: Totals, b: Totals) -> Totals:
    return tuple(x - y for x, y in zip(a, b, strict=True))


def _plus(a: Totals, b: Totals) -> Totals:
    return tuple(x + y for x, y in zip(a, b, strict=True))


def fragility(
    board: Board,
    conclusion: Conclusion,
    max_changes: int = MAX_CHANGES,
    allowed: Collection[str] | None = None,
) -> Fragility:
    """The smallest number of label changes that reverses `conclusion`, up to `max_changes`.

    `allowed` limits which questions may change, for example to tier C only (D43).
    """
    ids = list(board.entries)
    if not ids:
        return Fragility(conclusion.name, None, None, max_changes)
    held = heldout_category(board)
    shares = {q: conclusion.adds(q, e) for q, e in board.entries.items()}
    start = tuple(map(sum, zip(*shares.values(), strict=True)))
    now = conclusion.verdict(start)
    if now is None:
        return Fragility(conclusion.name, None, None, max_changes)

    # To make every part hold, each failing part must flip, so none can cost more than the whole.
    first = 1
    if conclusion.parts and now is False:
        for part in conclusion.parts:
            f = fragility(board, part, max_changes, allowed)
            if f.verdict is False:
                if f.changes is None:
                    return Fragility(conclusion.name, now, None, max_changes)
                first = max(first, f.changes)

    # A change that adds nothing can always be left out of a smallest set.
    none = (0,) * len(start)
    moves: list[tuple[int, list[Totals]]] = []
    for i, q in enumerate(ids):
        if allowed is not None and q not in allowed:
            continue
        effects = {
            _minus(conclusion.adds(q, alt), shares[q])
            for alt in alternative_labels(board.entries[q], held)
        } - {none}
        if effects:
            moves.append((i, sorted(effects)))

    for cap in range(first, max_changes + 1):
        # reach[k]: totals reachable with exactly k changed questions, each with one example
        # set and the union of all sets that lead there (as bits).
        reach: list[dict[Totals, tuple[tuple[int, ...], int]]] = [{} for _ in range(cap + 1)]
        reach[0][start] = ((), 0)
        for i, effects in moves:
            for k in range(cap, 0, -1):
                layer = reach[k]
                for totals, (example, bits) in reach[k - 1].items():
                    for e in effects:
                        new = _plus(totals, e)
                        seen = layer.get(new)
                        if seen is None:
                            layer[new] = ((*example, i), bits | 1 << i)
                        else:
                            layer[new] = (seen[0], seen[1] | bits | 1 << i)
        hits = [
            found
            for totals, found in reach[cap].items()
            if conclusion.verdict(totals) not in (None, now)
        ]
        if hits:
            example = min(h[0] for h in hits)
            bits = 0
            for h in hits:
                bits |= h[1]
            return Fragility(
                conclusion.name,
                now,
                cap,
                max_changes,
                tuple(ids[i] for i in example),
                tuple(q for i, q in enumerate(ids) if bits >> i & 1),
            )
    return Fragility(conclusion.name, now, None, max_changes)


def _gap(board: Board, metric: str, q: str, e: KeyEntry) -> int:
    """Baseline minus footnote, in answers."""
    return board.hits("baseline", metric, q, e) - board.hits("footnote", metric, q, e)


def direction(name: str, board: Board, metric: str, group: str, a: str, b: str) -> Conclusion:
    """Which of two contestants has the higher rate. Used where there is no hypothesis (D33)."""
    ka, kb = board.samples[a], board.samples[b]
    unit = lcm(ka, kb)

    def adds(q: str, e: KeyEntry) -> Totals:
        if not GROUPS[group](e):
            return 0, 0
        return 1, board.hits(b, metric, q, e) * (unit // kb) - board.hits(a, metric, q, e) * (
            unit // ka
        )

    def verdict(t: Totals) -> object:
        if t[0] == 0:
            return None
        return f"{b} higher" if t[1] > 0 else f"{a} higher" if t[1] < 0 else "equal"

    return Conclusion(name, adds, verdict)


def conclusions(board: Board) -> dict[str, Conclusion]:
    """H1, each condition of H2, H2 as a whole, and H3."""
    k = board.samples["baseline"]
    if board.samples["footnote"] != k:
        raise ValueError("the agents have different sample counts")

    def in_table(metric: str) -> Callable[[str, KeyEntry], Totals]:
        return lambda q, e: (
            (1, _gap(board, metric, q, e)) if GROUPS["in_table_traps"](e) else (0, 0)
        )

    def h1_adds(q: str, e: KeyEntry) -> Totals:
        return (0, 0) if e.comparable else (1, board.hits("baseline", "rnwc", q, e))

    def alarm_adds(q: str, e: KeyEntry) -> Totals:
        return (1, _gap(board, "false_alarm", q, e)) if e.comparable else (0, 0)

    def h3_adds(q: str, e: KeyEntry) -> Totals:
        held = GROUPS["heldout_traps"](e)
        return (1, _gap(board, "trap_recall", q, e)) if held else (0, 0)

    def c1(t: Totals) -> bool | None:
        return h2_rnwc_holds(t[1], 0, t[0], k)

    def c2(t: Totals) -> bool | None:
        return h2_values_hold(t[1], 0, t[0], k)

    def c3(t: Totals) -> bool | None:
        return h2_alarms_hold(t[1], 0, t[0], k)

    rnwc, values = in_table("rnwc"), in_table("value_accuracy")
    parts = (
        Conclusion("H2.1", rnwc, c1),
        Conclusion("H2.2", values, c2),
        Conclusion("H2.3", alarm_adds, c3),
    )
    return {
        "H1": Conclusion("H1", h1_adds, lambda t: h1_holds(t[1], t[0], k)),
        **{p.name: p for p in parts},
        "H2": Conclusion(
            "H2",
            lambda q, e: rnwc(q, e) + values(q, e) + alarm_adds(q, e),
            lambda t: all_hold(c1(t[0:2]), c2(t[2:4]), c3(t[4:6])),
            parts,
        ),
        "H3": Conclusion("H3", h3_adds, lambda t: h3_holds(t[1], 0, t[0])),
    }


def expert_review_due(board: Board, name: str) -> Fragility | None:
    """D43 trigger 3: would 2 or fewer wrong labels, all tier C, flip this conclusion?"""
    tier_c = {q for q, e in board.entries.items() if e.tier == "C"}
    f = fragility(board, conclusions(board)[name], EXPERT_TRIGGER, tier_c)
    return f if f.changes is not None else None
