"""Tests for value checking, on a synthetic in-memory database with invented figures."""

from __future__ import annotations

import json

import duckdb
import pytest

from footnote.ingest import RAW_FACTS_DDL
from footnote.schema import Answer, Question
from footnote.scoring.value import check_values

Q2_10Q, Q2_AMENDED = "0000000001-25-000002", "0000000001-25-000005"
NINE_MONTHS, ANNUAL = "0000000001-25-000003", "0000000001-26-000001"
PYPL_10Q = "0000000002-25-000002"
QUESTION = Question("q1", "Synthetic", ("AFRM", "PYPL"), ("revenue",), ("CY2025Q2",))

CLEAN_DDL = """CREATE TABLE clean_quarterly (
    company VARCHAR, cik INTEGER, metric VARCHAR, tag VARCHAR, unit VARCHAR,
    value DECIMAL(38,6), value_text VARCHAR, period_start DATE, period_end DATE, days INTEGER,
    calendar_label VARCHAR, fiscal_label VARCHAR, accn VARCHAR, form VARCHAR, filed DATE,
    derived BOOLEAN, derivation VARCHAR)"""


@pytest.fixture
def con():
    con = duckdb.connect()
    con.execute(RAW_FACTS_DDL)
    con.execute(CLEAN_DDL)

    def raw(cik, start, end, text, accn):
        con.execute(
            "INSERT INTO raw_facts VALUES (?, 'Synthetic', 'us-gaap', 'Revenues', 'USD', ?, ?, ?, "
            "?, ?, 2025, 'FY', '10-Q', '2025-08-01', NULL, 'synthetic', 'x', '2025-08-01')",
            [cik, start, end, text, text, accn],
        )

    def clean(company, cik, text, start, end, cal, fiscal, accn, derivation=None):
        con.execute(
            "INSERT INTO clean_quarterly VALUES (?, ?, 'revenue', 'Revenues', 'USD', ?, ?, ?, ?, "
            "91, ?, ?, ?, '10-Q', '2025-08-01', ?, ?)",
            [company, cik, text, text, start, end, cal, fiscal, accn]
            + [derivation is not None, derivation],
        )

    q2, q4 = ("2025-04-01", "2025-06-30"), ("2025-10-01", "2025-12-31")
    raw(1, *q2, "1000", Q2_10Q)
    raw(1, *q2, "1005", Q2_AMENDED)  # restated later
    raw(1, "2025-01-01", "2025-06-30", "1900", Q2_10Q)  # year to date, same filing
    raw(1, "2025-01-01", "2025-09-30", "2900", NINE_MONTHS)
    raw(1, "2025-01-01", "2025-12-31", "4000", ANNUAL)
    raw(2, *q2, "8000.5", PYPL_10Q)
    clean("AFRM", 1, "1000", *q2, "CY2025Q2", "FY2025Q4", Q2_10Q)
    derivation = json.dumps(
        {
            "method": "full_year_minus_nine_months",
            "full_year": {"accn": ANNUAL, "value": "4000"},
            "nine_months": {
                "accn": NINE_MONTHS,
                "value": "2900",
                "earlier_values": [{"accn": Q2_AMENDED, "value": "2800"}],
            },
        }
    )
    clean("AFRM", 1, "1100", *q4, "CY2025Q4", "FY2026Q2", ANNUAL, derivation)
    clean("PYPL", 2, "8000.5", *q2, "CY2025Q2", "FY2025Q2", PYPL_10Q)
    return con


def fact(company="AFRM", value=1000, accession=Q2_10Q, period="CY2025Q2", id="f1"):
    return {
        "id": id,
        "company": company,
        "metric": "revenue",
        "period": period,
        "value": value,
        "accession": accession,
    }


PYPL = fact("PYPL", 8000.5, PYPL_10Q, id="f2")


def errors(con, *facts, derived=()):
    d = [dict(zip(("label", "formula", "value", "unit"), x, strict=True)) for x in derived]
    answer = Answer.from_dict(
        {
            "answer": "x",
            "facts": list(facts),
            "derived": d,
            "comparable": True,
            "caveat_categories": [],
            "caveat_text": "",
        }
    )
    return check_values(answer, QUESTION, con)


@pytest.mark.parametrize(
    "good",
    [
        fact(),
        fact(value=1000.0),
        fact(period="FY2025Q4"),  # the same quarter under its fiscal label
        fact(value=1005, accession=Q2_AMENDED),  # a later filing really reports this value
        fact(value=1100, accession=ANNUAL, period="CY2025Q4"),  # derived, cites the 10-K
        fact(value=1100, accession=NINE_MONTHS, period="FY2026Q2"),  # derived, cites the other
    ],
)
def test_accepts_figures_a_filing_supports(con, good):
    assert errors(con, good, PYPL) == ()


@pytest.mark.parametrize(
    "bad,message",
    [
        (fact(value=1), "is not in the data; the data has 1000"),
        (fact(value=1000.01), "is not in the data"),
        (fact(value=-1000), "is not in the data"),
        (fact(value=1900), "is not in the data"),  # the year-to-date figure
        (fact(accession=PYPL_10Q), "does not report 1000"),
        (fact(accession=""), "does not report 1000"),
        (fact(value=1005), "does not report 1005"),  # restated value, original accession
        (fact(period="CY2025Q1"), "no such quarter"),
        (fact(period="FY2025Q2"), "no such quarter"),  # right number, wrong label
        (fact(value=1100, accession=Q2_10Q, period="CY2025Q4"), "does not report 1100"),
        (fact(value=1100, accession=Q2_AMENDED, period="CY2025Q4"), "does not report 1100"),
        (fact(value=4000, accession=ANNUAL, period="CY2025Q4"), "is not in the data"),
    ],
)
def test_rejects_figures_no_filing_supports(con, bad, message):
    (error,) = errors(con, bad, PYPL)
    assert message in error


def test_every_company_needs_a_fact(con):
    assert errors(con, fact()) == ("no fact cited for PYPL",)
    assert len(errors(con)) == 2
    con.execute("DELETE FROM clean_quarterly WHERE company = 'PYPL'")
    assert errors(con, fact()) == ("no fact cited for PYPL (the data has no such figure for it)",)


def test_every_error_is_returned(con):
    bad = errors(con, fact(value=1), derived=[("a", "f1 +", 1, "usd"), ("b", "f1", 9, "usd")])
    assert len(bad) == 4


@pytest.mark.parametrize(
    "formula,value,unit,ok",
    [
        ("f1 / f2 * 100", 12.4992, "percent", True),  # exact value is 12.49921880
        ("f1 / 8000 * 100", 12.6, "percent", True),  # 0.1 points away, inclusive
        ("f1 / 8000 * 100", 12.4, "percent", True),
        ("f1 / 8000 * 100", 12.61, "percent", False),
        ("f1 / 8000", 0.126, "ratio", True),
        ("f1 / 8000", 0.1261, "ratio", False),
        ("f1 * 2", 2010, "usd", True),  # 0.5% away, inclusive
        ("f1 * 2", 2010.1, "usd", False),
        ("-f1 * 2", -2010, "usd", True),
        ("f1 - f1", 0, "usd", True),
        ("f1 - f1", 0.01, "usd", False),
        ("f1 / 8000", 12.5, "percent", False),  # forgot to multiply by 100
        ("f1 / (f1 - f1)", 1, "ratio", False),
        ("f1 + f7", 1000, "usd", False),
        ("1000", 1000, "usd", False),  # no cited fact behind it
        ("__import__('os')", 1, "usd", False),
    ],
)
def test_derived_figures(con, formula, value, unit, ok):
    assert (errors(con, fact(), PYPL, derived=[("d", formula, value, unit)]) == ()) is ok
