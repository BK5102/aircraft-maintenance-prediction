"""The fast search is checked against listing every combination. Synthetic data only."""

from __future__ import annotations

import random
from itertools import combinations, product

import pytest

from footnote.scoring.fragility import (
    alternative_labels,
    conclusions,
    direction,
    expert_review_due,
    fragility,
)
from footnote.scoring.hypotheses import judge_h1, judge_h2, judge_h3
from footnote.scoring.metrics import difference
from tests.test_metrics import board, entry


def official(b):
    """The verdicts from the reporting path, which shares no totals with the search."""
    out = {v.name: v.supported for v in (judge_h1(b), *judge_h2(b), judge_h3(b))}
    d = difference(b, "trap_recall", "in_table_traps")
    out["recall"] = None if d.value is None else (d.total > 0) - (d.total < 0)
    return out


def rules(b):
    return conclusions(b) | {
        "recall": direction("recall", b, "trap_recall", "in_table_traps", "baseline", "footnote")
    }


def brute(b, cap):
    """Relabel the key in every possible way with up to `cap` changes and rescore from scratch."""
    start = official(b)
    found = {n: (None, set()) for n in start}
    options = {q: list(alternative_labels(e, "revenue_basis")) for q, e in b.entries.items()}
    for size in range(1, cap + 1):
        for ids in combinations(b.entries, size):
            for labels in product(*(options[q] for q in ids)):
                new = dict(zip(ids, labels, strict=True))
                after = official(b.relabelled(lambda e, new=new: new.get(e.id, e)))
                for n, v in after.items():
                    if start[n] is None or v is None or v == start[n]:
                        continue
                    if found[n][0] in (None, size):
                        found[n] = (size, found[n][1] | set(ids))
    return found


def random_board(seed):
    r = random.Random(seed)
    held = {"required_categories": ("revenue_basis",)}
    es = [entry("q1"), entry("q2", "held", **held), entry("q3", "control"), entry("q4", "control")]
    es.append(entry("q5", required_categories=("fiscal_calendar", "revenue_composition")))
    codes = {}
    for who in ("baseline", "footnote"):
        weights = [r.random() + 0.05 for _ in "RWCNF"]
        codes[who] = ["".join(r.choices("RWCNF", weights, k=2)) for _ in es]
    return board(es, **codes)


@pytest.mark.parametrize("seed", range(12))
def test_search_equals_listing_every_combination(seed):
    b = random_board(seed)
    expected, start = brute(b, 2), official(b)
    for name, rule in rules(b).items():
        f = fragility(b, rule, 2)
        if name == "recall":
            signs = {None: None, "footnote higher": 1, "baseline higher": -1, "equal": 0}
            assert signs[f.verdict] == start[name]
        else:
            assert f.verdict == start[name], name
        assert (f.changes, set(f.involved)) == expected[name], name
        assert len(f.example) == (f.changes or 0)


def test_the_example_really_reverses_the_conclusion():
    checked = 0
    for seed in range(12):
        b = random_board(seed)
        for name, rule in conclusions(b).items():
            f = fragility(b, rule, 2)
            if f.changes is None:
                continue
            options = [list(alternative_labels(b.entries[q], "revenue_basis")) for q in f.example]
            outcomes = set()
            for labels in product(*options):
                new = dict(zip(f.example, labels, strict=True))
                outcomes.add(official(b.relabelled(lambda e, new=new: new.get(e.id, e)))[name])
            assert (not f.verdict) in outcomes
            checked += 1
    assert checked > 10


def test_counts_by_hand_for_h1():
    # 4 of 10 traps show the error. Turning one such trap into a control gives 3 of 9, two give
    # 2 of 8, which is below 30%.
    es = [entry(f"q{i}") for i in range(10)]
    codes = ["R"] * 4 + ["C"] * 6
    b = board(es, baseline=codes, footnote=codes)
    f = fragility(b, conclusions(b)["H1"])
    assert (f.verdict, f.changes, f.involved) == (True, 2, ("q0", "q1", "q2", "q3"))
    assert str(f) == "2"


def test_a_passed_control_becomes_an_error_when_its_label_flips():
    # 2 of 7 is below 30%; a control answered "comparable" with right values makes it 3 of 8.
    es = [entry(f"q{i}") for i in range(7)] + [entry("q7", "control")]
    codes = ["R"] * 2 + ["C"] * 5 + ["R"]
    b = board(es, baseline=codes, footnote=codes)
    f = fragility(b, conclusions(b)["H1"])
    assert (f.verdict, f.changes) == (False, 1)
    assert "q7" in f.involved


def test_beyond_the_cap_is_reported_as_more_than_six():
    es = [entry(f"q{i:02d}") for i in range(20)]
    b = board(es, baseline=["RRR"] * 20, footnote=["CCC"] * 20)
    f = fragility(b, conclusions(b)["H2.1"])
    assert (f.changes, str(f), f.example) == (None, "more than 6", ())


def test_an_empty_group_has_no_conclusion_to_reverse():
    es = [entry("q1"), entry("q2", "control")]
    b = board(es, baseline=["R", "R"], footnote=["C", "R"])
    f = fragility(b, conclusions(b)["H3"])
    assert (f.verdict, str(f)) == (None, "not evaluable")


def test_full_size_search_stays_fast_and_expert_trigger_is_tier_c_only():
    r = random.Random(3)
    es = [entry(f"q{i:02d}", tier="A") for i in range(15)]
    es += [
        entry(f"q{i}", "held", required_categories=("revenue_basis",), tier="A")
        for i in range(15, 19)
    ]
    es += [entry(f"q{i}", "control", tier="C") for i in range(19, 26)]
    codes = {
        w: ["".join(r.choices("RWCN", weights, k=3)) for _ in es]
        for w, weights in (("baseline", (3, 1, 5, 1)), ("footnote", (5, 1, 4, 1)))
    }
    b = board(es, **codes)
    for name, rule in conclusions(b).items():
        assert fragility(b, rule).verdict == official(b)[name]

    flat = ["RRR"] * 26
    level = board(es, baseline=flat, footnote=["RRR"] * 24 + ["CCC", "CCC"])
    every = fragility(level, conclusions(level)["H2"])
    assert every.changes == 2  # flipping both controls into traps gives footnote its two questions
    assert expert_review_due(level, "H2").example == ("q24", "q25")
    tier_a = level.relabelled(lambda e: entry(e.id, "control", tier="A") if e.comparable else e)
    assert expert_review_due(tier_a, "H2") is None


def test_alternative_labels_move_questions_in_and_out_of_the_heldout_group():
    trap = entry("q1", also_accepted=("revenue_composition",))
    labels = list(alternative_labels(trap, "revenue_basis"))
    assert [x.comparable for x in labels].count(True) == 1
    assert all(x.heldout == ("revenue_basis" in x.required_categories) for x in labels)
    assert all(x.also_accepted == () for x in labels)
    assert trap.required_categories not in {x.required_categories for x in labels}
    held = entry("q2", "held", required_categories=("revenue_basis",))
    out = {x.required_categories: x.heldout for x in alternative_labels(held, "revenue_basis")}
    assert out[("fiscal_calendar",)] is False
    assert out[("fiscal_calendar", "revenue_basis")] is True
