"""The three reference contestants (D27). Every table and question here is synthetic."""

from __future__ import annotations

import pytest

from footnote.comparability import FIELDS, parse_table
from footnote.references import calendar_quarter, run_references, table_rule
from footnote.schema import CATEGORIES, METRICS, Answer, Question, RunRecord


# Synthetic content. The accessions, words and quotes are invented and describe no real filing.
def raw_table() -> dict:
    # field: (metrics it affects, {company: value})
    plan = {
        "revenue_basis": (["revenue"], {"XYZ": "full_ticket"}, "fee_only"),
        "presentation_format": (
            ["operating_income", "operating_expenses"],
            {"SOFI": "bank_layout"},
            "step_layout",
        ),
        "fiscal_year_end": (list(METRICS), {"AFRM": "06-30"}, "12-31"),
        "revenue_components": (
            ["revenue"],
            {"XYZ": ["token_sales", "ticket_fees"]},
            ["ticket_fees"],
        ),
        "non_operating_items": (["net_income"], {"AFRM": ["kite_gains"]}, ["none"]),
    }
    words = {
        "revenue_basis": ("full_ticket", "fee_only"),
        "presentation_format": ("bank_layout", "step_layout"),
        "revenue_components": ("token_sales", "ticket_fees"),
        "non_operating_items": ("kite_gains",),
    }
    companies: dict[str, dict] = {}
    for company in ("SOFI", "AFRM", "UPST", "XYZ", "PYPL"):
        companies[company] = {}
        for field, (affects, special, usual) in plan.items():
            value = special.get(company, usual)
            companies[company][field] = {
                "value": value,
                "description": "Invented.",
                "category": FIELDS[field],
                "affects": [] if value == ["none"] else affects,
                "citation": {
                    "accession": "0000000000-00-000000",
                    "section": "Invented",
                    "quote": "Invented.",
                },
            }
    vocabulary = {f: {w: "Invented." for w in ws} for f, ws in words.items()}
    return {"version": 1, "vocabulary": vocabulary, "companies": companies}


def ask(companies: str, metric: str, *periods: str) -> Question:
    return Question("t1", "Invented question.", tuple(companies.split()), (metric,), periods)


def rule(companies: str, metric: str, *periods: str) -> tuple[str, ...]:
    return table_rule(ask(companies, metric, *periods), parse_table(raw_table()))


@pytest.mark.parametrize(
    ("label", "end_month", "expected"),
    [
        ("CY2026Q2", 6, (2026, 2)),
        ("FY2026Q4", 12, (2026, 4)),
        ("FY2026Q1", 12, (2026, 1)),
        ("FY2026Q4", 6, (2026, 2)),
        ("FY2027Q1", 6, (2026, 3)),
        ("FY2027Q2", 6, (2026, 4)),
        ("FY2027Q3", 6, (2027, 1)),
        ("FY2026Q4", 9, (2026, 3)),
        ("FY2026Q1", 3, (2025, 2)),
    ],
)
def test_fiscal_labels_map_to_calendar_quarters(label, end_month, expected):
    assert calendar_quarter(label, end_month) == expected


def test_flags_only_categories_that_affect_the_metric():
    assert rule("XYZ PYPL", "revenue", "CY2026Q2") == ("revenue_basis", "revenue_composition")
    assert rule("XYZ PYPL", "net_income", "CY2026Q2") == ()
    assert rule("SOFI PYPL", "operating_income", "CY2026Q2") == ("presentation_format",)
    assert rule("UPST PYPL", "revenue", "CY2026Q2") == ()


def test_one_side_affecting_the_metric_is_enough():
    # UPST has "none" with an empty affects list; AFRM's item affects net income.
    assert rule("UPST AFRM", "net_income", "CY2026Q2") == ("non_operating_items",)


def test_different_year_ends_alone_do_not_flag_a_calendar_question():
    assert rule("AFRM PYPL", "revenue", "CY2026Q2") == ()
    assert rule("AFRM PYPL", "revenue", "FY2026Q2") == ("fiscal_calendar",)
    assert rule("UPST PYPL", "revenue", "FY2026Q2") == ()


def test_three_companies_flag_when_any_one_differs():
    assert rule("UPST PYPL XYZ", "revenue", "CY2026Q2") == ("revenue_basis", "revenue_composition")


def test_known_gap_labels_aligned_by_the_asker_are_still_flagged():
    # "AFRM in FY2026Q4 against PYPL in CY2026Q2" is one calendar quarter, but a question's
    # period list does not say which label belongs to which company.
    assert rule("AFRM PYPL", "revenue", "FY2026Q4", "CY2026Q2") == ("fiscal_calendar",)


@pytest.mark.parametrize("field", FIELDS)
def test_an_absent_field_is_never_named_by_the_table_rule(field):
    raw = raw_table()
    raw["vocabulary"].pop(field, None)
    for entries in raw["companies"].values():
        del entries[field]
    table = parse_table(raw)
    for metric in METRICS:
        q = ask("SOFI AFRM UPST XYZ PYPL", metric, "FY2026Q2")
        named = table_rule(q, table)
        assert FIELDS[field] not in named
        assert set(named) == set(table_rule(q, parse_table(raw_table()))) - {FIELDS[field]}


def test_records_are_valid_empty_of_numbers_and_the_same_every_time():
    questions = [ask("XYZ PYPL", "revenue", "CY2026Q2"), ask("UPST PYPL", "revenue", "CY2026Q2")]
    table = parse_table(raw_table())
    records = run_references(questions, table, "synthetic-run")
    assert records == run_references(questions, table, "synthetic-run")
    assert [r.contestant for r in records[:3]] == ["table_rule", "always_flag", "never_flag"]
    for r in records:
        assert RunRecord.from_dict(r.to_dict()) == r
        answer = Answer.from_dict(r.answer)
        assert (answer.facts, answer.derived) == ((), ())
        assert answer.comparable == (not answer.caveat_categories)
        assert (r.cost_usd, r.compliant, r.sample) == (0.0, None, 0)
    assert [r.answer["comparable"] for r in records] == [False, False, True, True, False, True]
    assert tuple(records[1].answer["caveat_categories"]) == CATEGORIES
