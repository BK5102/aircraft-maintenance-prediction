"""Tests for the arithmetic parser that stands in for eval (CLAUDE.md rule 16)."""

from __future__ import annotations

from fractions import Fraction

import pytest

from footnote.scoring.formula import MAX_DEPTH, MAX_LENGTH, FormulaError, evaluate, exact, names

V = {"f1": 120, "f2": 100, "f3": 0, "f4": 0.1}


@pytest.mark.parametrize(
    "formula,expected",
    [
        ("(f1 - f2) / f2 * 100", 20),
        ("2 + 3 * 4", 14),
        ("10 - 4 - 3", 3),
        ("100 / 10 / 5", 2),
        ("-f1 + f2", -20),
        ("f1 * -2", -240),
        ("--f1", 120),
        ("-(f1 - f2)", -20),
        ("f1/f2", Fraction(6, 5)),
        (".5 * f2", 50),
        ("  f1\t+\n1 ", 121),
        ("f4 + f4 + f4 - 0.3", 0),  # not zero in binary floats
    ],
)
def test_evaluates_exactly(formula, expected):
    assert evaluate(formula, V) == expected


@pytest.mark.parametrize(
    "formula",
    [
        "",
        "   ",
        "f1 +",
        "(f1",
        "f1)",
        "f1 f2",
        "2f1",
        "()",
        "+f1",
        "f1 ** 2",
        "f1 // f2",
        "f1 % f2",
        "1e9",
        "1,000",
        "1.",
        "f1.real",
        "f1 if f1 else f2",
        "[f1]",
        "'a'",
        "__import__('os').system('echo hi')",
        "abs(f1)",
        "lambda: 1",
        "f1 = 2",
        "\u0661 + 1",  # a non-ASCII digit
    ],
)
def test_rejects_anything_outside_the_grammar(formula):
    with pytest.raises(FormulaError):
        evaluate(formula, V)


def test_unknown_name_is_reported():
    with pytest.raises(FormulaError, match="unknown value 'f9'"):
        evaluate("f1 + f9", V)


@pytest.mark.parametrize("formula", ["f1 / f3", "f1 / 0", "f1 / (f2 - 100)"])
def test_division_by_zero_is_a_formula_error(formula):
    with pytest.raises(FormulaError, match="division by zero"):
        evaluate(formula, V)


def test_length_and_depth_are_bounded():
    with pytest.raises(FormulaError, match="longer"):
        evaluate("1+" * MAX_LENGTH + "1", V)
    deepest = "(" * MAX_DEPTH + "f1" + ")" * MAX_DEPTH
    assert evaluate(deepest, V) == 120
    for formula in (f"({deepest})", "-" * (MAX_DEPTH + 1) + "f1"):
        with pytest.raises(FormulaError, match="nested"):
            evaluate(formula, V)


def test_names_and_exact():
    assert names("(f1 - f2) / f2 * 100") == {"f1", "f2"}
    assert names("1 + 2") == set()
    assert exact(0.1) == Fraction(1, 10)
    with pytest.raises(FormulaError):
        exact(__import__("decimal").Decimal("NaN"))


def test_extreme_but_legal_input_stays_fast_and_printable():
    from footnote.scoring.formula import show

    big = evaluate("*".join(["f1"] * 160), {"f1": 1.5e308})
    assert show(big).startswith("1.4")  # 1.5 ** 160 = 1.49e28
