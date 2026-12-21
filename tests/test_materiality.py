"""Tests for the D12 rule, D42 tiers, D37 reruns and the D38 re-derivation."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from footnote.scoring.key import load_answer_key
from footnote.scoring.materiality import label, rederive, relabel, tier
from footnote.scoring.types import Difference

KEY = Path(__file__).parent / "fixtures" / "key_synthetic.jsonl"


@pytest.fixture
def key():
    return {e.id: e for e in load_answer_key(KEY)}


def sized(size, direction=False):
    return Difference("size", ("revenue_basis",), size, direction)


@pytest.mark.parametrize(
    "difference,comparable,expected_tier",
    [
        (Difference("none"), True, "A"),
        (Difference("categorical", ("fiscal_calendar",)), False, "A"),
        (sized(0), True, "B"),  # a listed difference with no effect is not "no difference"
        (sized(0.0499), True, "B"),
        (sized(0.05), True, "C"),
        (sized(0.0999), True, "C"),
        (sized(0.1), False, "C"),  # exactly 10% is a trap
        (sized(0.1999), False, "C"),
        (sized(0.2), False, "B"),
        (sized(1.5), False, "B"),
        (sized(0.01, True), False, "B"),
        (sized(0.15, True), False, "B"),
    ],
)
def test_label_and_tier_boundaries(difference, comparable, expected_tier):
    assert label(difference) is comparable
    assert tier(difference) == expected_tier


@pytest.mark.parametrize("threshold", [0.05, 0.1, 0.2])
def test_only_size_depends_on_the_threshold(threshold):
    assert label(Difference("none"), threshold) is True
    assert label(Difference("categorical", ("fiscal_calendar",)), threshold) is False
    assert label(sized(0.01, True), threshold) is False
    assert label(sized(threshold), threshold) is False


def test_raising_the_threshold_never_creates_a_trap():
    for size in (i / 1000 for i in range(400)):
        labels = [label(sized(size), t) for t in (0.05, 0.1, 0.2)]
        assert labels == sorted(labels)


def test_relabel_at_the_primary_threshold_changes_nothing(key):
    assert all(relabel(e, 0.10) == e for e in key.values())


def test_a_borderline_trap_becomes_a_control_at_20_percent(key):
    new = relabel(key["syn-trap-borderline"], 0.20)
    assert new.comparable and new.required_categories == () and new.tier == "C"


def test_a_7_percent_control_becomes_a_trap_at_5_percent(key):
    new = relabel(key["syn-control-borderline"], 0.05)
    assert not new.comparable
    assert new.required_categories == ("revenue_composition",)
    assert new.also_accepted == ("revenue_basis",)
    assert not new.both_noted and new.tier == "C"


def test_a_control_that_becomes_a_held_out_trap_is_marked_held_out(key):
    control = next(e for e in key.values() if e.comparable and relabel(e, 0.05) != e)
    category = control.difference.categories[0]
    assert relabel(control, 0.05, heldout_category=category).heldout is True
    assert relabel(control, 0.05, heldout_category="some_other_category").heldout is False
    assert relabel(control, 0.05).heldout is False


def test_relabel_sweep_over_the_fixture(key):
    traps = {t: {i for i, e in key.items() if not relabel(e, t).comparable} for t in (0.05, 0.2)}
    always = {"syn-trap-categorical", "syn-trap-large", "syn-trap-direction"}
    assert traps[0.2] == always
    assert traps[0.05] == always | {"syn-trap-borderline", "syn-control-borderline"}


def test_rederive_accepts_the_fixture(key):
    assert [m for e in key.values() for m in rederive(e)] == []


def test_rederive_returns_every_mismatch(key):
    e = key["syn-trap-large"]
    figures = (replace(e.difference.figures[0], value=70), e.difference.figures[1])
    broken = replace(e, difference=replace(e.difference, figures=figures))
    out = rederive(broken)
    assert len(out) == 3
    assert "recorded size 0.4, figures give 0.07" in out[0]
    assert "comparable=False" in out[1] and "tier B" in out[2]


def test_a_size_rounded_up_across_the_line_is_caught(key):
    e = key["syn-trap-borderline"]
    figures = (replace(e.difference.figures[0], value=99.6), e.difference.figures[1])
    rounded = replace(e, difference=replace(e.difference, size=0.1, figures=figures))
    assert label(rounded.difference) is False  # the recorded 0.1 passes as a trap
    assert any("rule gives True" in m for m in rederive(rounded))  # the figures do not


def test_rederive_reports_sign_free_size_and_bad_formulas(key):
    e = key["syn-trap-large"]
    negative = replace(e, difference=replace(e.difference, formula="-g1 / g2"))
    assert rederive(negative) == []
    for formula in ("g1 / g9", "g1 / (g2 - 1000)", "g1 +"):
        bad = replace(e, difference=replace(e.difference, formula=formula))
        assert "cannot be recomputed" in rederive(bad)[0]


def test_rederive_flags_a_label_that_breaks_the_rule(key):
    wrong = replace(key["syn-control-none"], comparable=False)
    assert len(rederive(wrong)) == 1
