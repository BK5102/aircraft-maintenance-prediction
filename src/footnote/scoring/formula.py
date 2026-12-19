"""A small arithmetic parser for agent and answer-key formulas (CLAUDE.md rule 16).

Grammar: expr = term (("+" | "-") term)*; term = unary (("*" | "/") unary)*;
unary = "-" unary | atom; atom = number | name | "(" expr ")".
There are no powers, calls or exponents, so a short formula cannot build a huge number.
Python's eval, exec and ast are not used: ast.parse can crash on deeply nested input.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal
from fractions import Fraction

MAX_LENGTH = 500
MAX_DEPTH = 32

_TOKEN = re.compile(
    r"\s*(?:(?P<num>[0-9]+(?:\.[0-9]+)?|\.[0-9]+)|(?P<name>[A-Za-z][A-Za-z0-9_]*)|(?P<op>[-+*/()]))"
)

Number = int | float | Decimal | Fraction


class FormulaError(ValueError):
    """The formula is malformed, too large, names an unknown value, or divides by zero."""


def exact(value: Number) -> Fraction:
    """The decimal number as written. 0.1 becomes 1/10, not the nearest binary float."""
    if isinstance(value, float):
        value = Decimal(repr(value))
    if isinstance(value, Decimal) and not value.is_finite():
        raise FormulaError(f"not a finite number: {value}")
    return Fraction(value)


def show(value: Fraction) -> str:
    """A short decimal rendering for error messages. Never used for comparisons."""
    return f"{Decimal(value.numerator) / Decimal(value.denominator):.10g}"


def _tokens(formula: str) -> list[tuple[str, str]]:
    if not isinstance(formula, str) or not formula.strip():
        raise FormulaError("formula is empty")
    if len(formula) > MAX_LENGTH:
        raise FormulaError(f"formula is longer than {MAX_LENGTH} characters")
    text, pos, out = formula.rstrip(), 0, []
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            rest = text[pos:].lstrip()
            raise FormulaError(f"unexpected character {rest[0]!r} in formula {formula!r}")
        out.append((m.lastgroup or "", m[m.lastgroup or 0]))
        pos = m.end()
    return out


def names(formula: str) -> set[str]:
    """Every name the formula refers to."""
    return {text for kind, text in _tokens(formula) if kind == "name"}


def evaluate(formula: str, values: Mapping[str, Number]) -> Fraction:
    """Compute the formula exactly. Raises FormulaError on anything outside the grammar."""
    tokens = [*_tokens(formula), ("end", "end of formula")]
    pos = 0

    def take() -> tuple[str, str]:
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def peek(*ops: str) -> bool:
        return tokens[pos][0] == "op" and tokens[pos][1] in ops

    def expr(depth: int) -> Fraction:
        left = term(depth)
        while peek("+", "-"):
            op, right = take()[1], term(depth)
            left = left + right if op == "+" else left - right
        return left

    def term(depth: int) -> Fraction:
        left = unary(depth)
        while peek("*", "/"):
            op, right = take()[1], unary(depth)
            if op == "/" and right == 0:
                raise FormulaError(f"division by zero in formula {formula!r}")
            left = left * right if op == "*" else left / right
        return left

    def unary(depth: int) -> Fraction:
        if depth > MAX_DEPTH:
            raise FormulaError(f"formula is nested deeper than {MAX_DEPTH} levels")
        if peek("-"):
            take()
            return -unary(depth + 1)
        kind, text = take()
        if kind == "num":
            return Fraction(text)
        if kind == "name":
            if text not in values:
                raise FormulaError(f"formula {formula!r} uses unknown value {text!r}")
            return exact(values[text])
        if text == "(":
            inner = expr(depth + 1)
            if not peek(")"):
                raise FormulaError(f"missing ')' in formula {formula!r}")
            take()
            return inner
        raise FormulaError(f"unexpected {text!r} in formula {formula!r}")

    result = expr(0)
    if tokens[pos][0] != "end":
        raise FormulaError(f"unexpected {tokens[pos][1]!r} in formula {formula!r}")
    return result
