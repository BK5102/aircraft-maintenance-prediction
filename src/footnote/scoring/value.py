"""Checks an answer's numbers against the filings (D23). Every problem is returned as text.

Needs a connection to the full database, with raw_facts and clean_quarterly. The agents'
sandbox has no raw_facts and will not do.
"""

from __future__ import annotations

import json
from decimal import Decimal
from fractions import Fraction

import duckdb

from footnote.schema import Answer, Derived, Fact, Period, Question
from footnote.scoring.formula import FormulaError, evaluate, exact, names, show

PERCENT_TOLERANCE = Fraction(1, 10)  # percentage points
RATIO_TOLERANCE = Fraction(1, 1000)
USD_TOLERANCE = Fraction(5, 1000)  # relative to the recomputed amount

_LABEL_COLUMN = {"CY": "calendar_label", "FY": "fiscal_label"}


def check_values(
    answer: Answer, question: Question, con: duckdb.DuckDBPyConnection
) -> tuple[str, ...]:
    """Every value error in the answer. An empty tuple means its values are correct."""
    errors = [_coverage_error(c, question, con) for c in _uncovered(answer, question)]
    errors += [e for f in answer.facts if (e := check_fact(f, con))]
    values = {f.id: f.value for f in answer.facts}
    errors += [e for d in answer.derived if (e := check_derived(d, values))]
    return tuple(errors)


def check_fact(fact: Fact, con: duckdb.DuckDBPyConnection) -> str | None:
    """Match one cited figure to a filing, on value (exact) and accession together."""
    where = f"{fact.id} ({fact.company} {fact.metric} {fact.period})"
    column = _LABEL_COLUMN[Period.parse(fact.period).kind]
    rows = con.execute(
        "SELECT cik, tag, unit, period_start, period_end, COALESCE(value_text, "
        "CAST(value AS VARCHAR)), accn, derived, derivation FROM clean_quarterly "
        f"WHERE company = ? AND metric = ? AND {column} = ?",
        [fact.company, fact.metric, fact.period],
    ).fetchall()
    if len(rows) != 1:
        return f"{where}: {'no such quarter' if not rows else 'more than one quarter'} in the data"
    cik, tag, unit, start, end, clean_value, clean_accn, derived, derivation = rows[0]

    # A later filing may repeat or restate the quarter. Any (value, accession) pair that a
    # filing really contains is accepted; a value from one and an accession from another is not.
    reported = con.execute(
        "SELECT val_text, accn FROM raw_facts WHERE cik = ? AND taxonomy = 'us-gaap' AND tag = ? "
        "AND unit = ? AND period_start IS NOT DISTINCT FROM ? AND period_end = ?",
        [cik, tag, unit, start, end],
    ).fetchall()
    if derived:
        sources = {clean_accn, *_source_accessions(derivation)}
        reported += [(clean_value, accn) for accn in sources]

    value = exact(fact.value)
    matching = {accn for text, accn in reported if exact(Decimal(text)) == value}
    if not matching:
        return f"{where}: value {fact.value} is not in the data; the data has {clean_value}"
    if fact.accession not in matching:
        return (
            f"{where}: accession {fact.accession!r} does not report {fact.value}; "
            f"reported in {sorted(matching)}"
        )
    return None


def check_derived(derived: Derived, values: dict[str, int | float]) -> str | None:
    """Recompute a derived figure from the answer's own formula and cited facts."""
    where = f"derived {derived.label!r}"
    try:
        if not names(derived.formula):
            return f"{where}: formula {derived.formula!r} uses no cited fact"
        expected = evaluate(derived.formula, values)
    except FormulaError as e:
        return f"{where}: {e}"
    tolerance = {
        "percent": PERCENT_TOLERANCE,
        "ratio": RATIO_TOLERANCE,
        "usd": USD_TOLERANCE * abs(expected),
    }[derived.unit]
    if abs(exact(derived.value) - expected) > tolerance:
        return f"{where}: stated {derived.value} {derived.unit}, formula gives {show(expected)}"
    return None


def _source_accessions(derivation: str) -> set[str]:
    """The filings a derived quarter was computed from, such as the 10-K and the Q3 10-Q.

    Superseded filings nested under a source's `earlier_values` did not supply its value.
    """
    parts = json.loads(derivation).values()
    return {p["accn"] for p in parts if isinstance(p, dict) and "accn" in p}


def _uncovered(answer: Answer, question: Question) -> list[str]:
    cited = {f.company for f in answer.facts}
    return [c for c in question.companies if c not in cited]


def _coverage_error(company: str, question: Question, con: duckdb.DuckDBPyConnection) -> str:
    marks = ", ".join("?" * len(question.metrics))
    periods = ", ".join("?" * len(question.periods))
    found = con.execute(
        f"SELECT count(*) FROM clean_quarterly WHERE company = ? AND metric IN ({marks}) "
        f"AND (calendar_label IN ({periods}) OR fiscal_label IN ({periods}))",
        [company, *question.metrics, *question.periods, *question.periods],
    ).fetchone()
    note = "" if found and found[0] else " (the data has no such figure for it)"
    return f"no fact cited for {company}{note}"
