"""Tests for the data checks, allowlist and reconciliation. All data is synthetic."""

from __future__ import annotations

import importlib.util
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
import yaml

from footnote.checks import (
    AllowEntry,
    CheckError,
    build_and_check,
    check_duplicate_quarter,
    check_reconciliation,
    data_questions,
    format_findings,
    format_proposals,
    load_allowlist,
    load_reconciliation,
    propose_reconciliation,
    reconciliation_template,
    rounding_unit,
    run_checks,
)
from footnote.clean import CleanError

_spec = importlib.util.spec_from_file_location(
    "clean_synthetic", Path(__file__).parent / "fixtures" / "clean_synthetic.py"
)
syn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(syn)

GOOD = AllowEntry(
    check="missing_metric",
    company="AAA",
    metric="operating_income",
    period="ALL",
    accession="0000000001-25-000001",
    section="Synthetic income statement",
    reason="Synthetic: the statement has no such line",
)


def failures(filer, allowlist=(), **tags):
    """(check, metric, period) for every problem found."""
    con = syn.database(filer)
    config = {"AAA": syn.company(filer.cik, filer.fye_month, **tags)}
    with pytest.raises(CheckError) as e:
        build_and_check(con, config, allowlist)
    assert all(str(p) in str(e.value) for p in e.value.problems)
    return [(p.check, p.metric, p.period) for p in e.value.problems]


def built(filer=None):
    con = syn.database(filer or syn.standard_filer())
    config = {"AAA": syn.company()}
    build_and_check(con, config)
    return con, config


# ------------------------------------------------------------- the checks


def test_clean_data_passes_and_reports_what_was_built():
    con = syn.database(syn.standard_filer(), syn.standard_filer(cik=2, fye_month=6))
    out = build_and_check(con, {"AAA": syn.company(), "BBB": syn.company(2, 6)})
    assert len(out) == 8
    assert all((b.reported, b.derived) == (6, 2) for b in out)


def test_absent_metric_is_one_problem():
    assert failures(syn.standard_filer(), operating_income=[]) == [
        ("missing_metric", "operating_income", "ALL")
    ]


def test_one_missing_quarter_is_named():
    filer = syn.standard_filer()
    filer.drop(tag="NetIncomeLoss", frame="CY2025Q1")
    assert failures(filer) == [("missing_metric", "net_income", "CY2025Q1")]


def test_revenue_swing_over_half():
    filer = syn.standard_filer()
    filer.edit(tag="Revenues", frame="CY2025Q2")[0]["value"] = "1800000"
    assert failures(filer) == [("revenue_swing", "revenue", "CY2025Q2")]


def test_swing_of_exactly_half_passes():
    filer = syn.standard_filer()
    filer.edit(tag="Revenues", frame="CY2025Q1")[0]["value"] = "1000000"
    filer.edit(tag="Revenues", frame="CY2025Q2")[0]["value"] = "1500000"
    built(filer)


def test_revenue_that_is_not_positive_is_reported():
    filer = syn.standard_filer()
    filer.edit(tag="Revenues", frame="CY2025Q1")[0]["value"] = "0"
    assert failures(filer) == [
        ("revenue_swing", "revenue", "CY2025Q1"),
        ("revenue_swing", "revenue", "CY2025Q2"),
    ]


def test_framed_fact_inside_the_sec_tolerance_but_not_ours():
    filer = syn.standard_filer()
    f = filer.edit(tag="NetIncomeLoss", frame="CY2025Q2")[0]
    f["start"] += timedelta(days=20)
    assert failures(filer) == [("quarter_duration", "net_income", "CY2025Q2")]


def test_duplicate_quarter_in_a_copied_table():
    con, _ = built()
    con.execute("CREATE TABLE copy AS SELECT * FROM clean_quarterly")
    con.execute("INSERT INTO copy SELECT * FROM clean_quarterly WHERE metric = 'revenue' LIMIT 1")
    con.execute("DROP TABLE clean_quarterly")
    con.execute("ALTER TABLE copy RENAME TO clean_quarterly")
    assert [p.metric for p in check_duplicate_quarter(con)] == ["revenue"]


def test_table_itself_refuses_a_duplicate():
    con, _ = built()
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO clean_quarterly SELECT * FROM clean_quarterly LIMIT 1")


def test_nine_months_that_disagree_with_the_quarters():
    filer = syn.standard_filer()
    filer.edit(tag="OperatingExpenses", frame="CY2024Q2")[0]["value"] = "4100000"
    assert failures(filer) == [("year_sum", "operating_expenses", "CY2024Q4")]


def test_rounding_differences_pass():
    filer = syn.standard_filer()
    f = filer.edit(tag="OperatingExpenses", frame="CY2024Q2")[0]
    f["value"] = str(int(f["value"]) + 2000)
    built(filer)


def test_reported_q4_that_disagrees_with_the_year():
    filer = syn.standard_filer()
    q4 = (filer.quarter_start(2024, 4), filer.quarter_end(2024, 4))
    filed = q4[1] + timedelta(days=50)
    filer.add("Revenues", *q4, 1171000, filer.accn(2024, 4), filed, form="10-K", frame="CY2024Q4")
    assert failures(filer) == [("year_sum", "revenue", "CY2024Q4")]


def test_one_sided_restatement_is_reported():
    filer = syn.standard_filer()
    year = filer.edit(tag="NetIncomeLoss", form="10-K")[1]
    accn = "0000000001-25-000009"
    filed = year["filed"] + timedelta(days=30)
    filer.add("NetIncomeLoss", year["start"], year["end"], int(year["value"]) + 90000, accn, filed)
    assert failures(filer) == [("derived_vintage", "net_income", "CY2024Q4")]


def test_every_problem_is_listed_together():
    filer = syn.standard_filer()
    filer.edit(tag="Revenues", frame="CY2025Q2")[0]["value"] = "1800000"
    filer.drop(tag="NetIncomeLoss", frame="CY2025Q1")
    got = failures(filer, operating_income=[])
    assert {g[0] for g in got} == {"missing_metric", "revenue_swing"}
    assert len(got) == 3


def test_failure_leaves_no_table_behind():
    con, _ = built()
    with pytest.raises(CheckError):
        build_and_check(con, {"AAA": syn.company(operating_income=[])})
    with pytest.raises(CleanError):
        build_and_check(con, {"AAA": syn.company(operating_income=["NoSuchTag"])})
    tables = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
    assert tables == ["raw_facts"]


def test_rounding_unit():
    assert rounding_unit([Decimal(1000), Decimal(25000)]) == 1000
    assert rounding_unit([Decimal(1000), Decimal(25001)]) == 1
    assert rounding_unit([Decimal(10) ** 9]) == 10**6
    assert rounding_unit([Decimal("1.5"), Decimal(1000)]) == 1
    assert rounding_unit([Decimal(0)]) == 1


# ------------------------------------------------------------- allowlist


def test_cited_entry_excuses_one_problem():
    con = syn.database(syn.standard_filer())
    config = {"AAA": syn.company(operating_income=[])}
    build_and_check(con, config, [GOOD])


def test_unused_entry_is_an_error():
    assert failures(syn.standard_filer(), [GOOD]) == [("allowlist", "operating_income", "ALL")]


@pytest.mark.parametrize(
    "change",
    [
        {"accession": ""},
        {"accession": "UNVERIFIED"},
        {"accession": "10-K 2024"},
        {"accession": "0000000002-25-000001"},  # another company's filing
        {"section": " "},
        {"reason": "TODO"},
        {"reason": None},
        {"company": "ZZZ"},
        {"check": "duplicate_quarter"},
        {"check": "reconciliation"},
        {"period": "CY2025Q1"},
    ],
)
def test_faulty_entry_is_an_error_and_excuses_nothing(change):
    got = failures(syn.standard_filer(), [replace(GOOD, **change)], operating_income=[])
    assert [g[0] for g in got] == ["missing_metric", "allowlist"]


def test_repeated_entry_is_an_error():
    got = failures(syn.standard_filer(), [GOOD, GOOD], operating_income=[])
    assert [g[0] for g in got] == ["allowlist"]


def test_load_allowlist(tmp_path):
    path = tmp_path / "allow.yaml"
    path.write_text("# none yet\n", encoding="utf-8")
    assert load_allowlist(path) == ()
    path.write_text(yaml.safe_dump([GOOD.__dict__]), encoding="utf-8")
    assert load_allowlist(path) == (GOOD,)
    path.write_text("- check: missing_metric\n  note: x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="entry 1: missing"):
        load_allowlist(path)


# ------------------------------------------------------------- reconciliation


def fill(con, tmp_path, edit=None):
    """Fill in the template as the owner would, then let `edit` spoil it."""
    proposals = propose_reconciliation(con)
    entries = yaml.safe_load(reconciliation_template(proposals))
    for p, e in zip(proposals, entries, strict=True):
        e.update(value=p.our_value, statement_line="Synthetic line", confirmed_by_owner=True)
        if p.derivation:
            e["earnings_release"] = "Synthetic release, quarterly table"
    if edit:
        edit(entries)
    path = tmp_path / "recon.yaml"
    path.write_text(yaml.safe_dump(entries), encoding="utf-8")
    return load_reconciliation(path)


def recon(tmp_path, edit=None):
    con, config = built()
    return [p.detail for p in check_reconciliation(con, config, fill(con, tmp_path, edit))]


def test_confirmed_matching_values_pass(tmp_path):
    con, config = built()
    run_checks(con, config, reconciliation=fill(con, tmp_path))


def test_untouched_template_fails(tmp_path):
    con, config = built()
    path = tmp_path / "recon.yaml"
    path.write_text(reconciliation_template(propose_reconciliation(con)), encoding="utf-8")
    entries = load_reconciliation(path)
    assert all(e.value is None for e in entries)
    with pytest.raises(CheckError, match="not confirmed by the owner"):
        run_checks(con, config, reconciliation=entries)


def test_unconfirmed_entry_fails(tmp_path):
    got = recon(tmp_path, lambda es: es[0].update(confirmed_by_owner=False))
    assert got == ["not confirmed by the owner"]  # the derived entry still covers the company


@pytest.mark.parametrize("flag", ["true", "yes please", 1, None])
def test_only_a_real_true_confirms(tmp_path, flag):
    assert "not confirmed by the owner" in recon(
        tmp_path, lambda es: es[0].update(confirmed_by_owner=flag)
    )


def test_mismatch_fails(tmp_path):
    got = recon(tmp_path, lambda es: es[0].update(value="1,091"))
    assert any("the filing has 1091" in g for g in got)


def test_wrong_accession_fails(tmp_path):
    got = recon(tmp_path, lambda es: es[0].update(accession="0000000001-25-000001"))
    assert any("does not match" in g for g in got)


def test_derived_quarter_needs_the_earnings_release(tmp_path):
    got = recon(tmp_path, lambda es: es[-1].update(earnings_release=""))
    assert any("which earnings release" in g for g in got)
    assert "no confirmed, matching derived quarter" in got


def test_derived_quarter_allows_one_unit_of_rounding(tmp_path):
    def shift(by):
        return lambda es: es[-1].update(value=int(es[-1]["value"]) + by)

    assert recon(tmp_path, shift(1000)) == []
    assert recon(tmp_path, shift(2000)) != []


def test_reported_quarter_allows_no_difference(tmp_path):
    got = recon(tmp_path, lambda es: es[0].update(value=int(es[0]["value"]) + 1))
    assert any("clean_quarterly has" in g for g in got)


def test_empty_file_fails(tmp_path):
    con, config = built()
    path = tmp_path / "recon.yaml"
    path.write_text("[]", encoding="utf-8")
    got = check_reconciliation(con, config, load_reconciliation(path))
    assert [p.company for p in got] == ["AAA", "any"]


def test_unreadable_value_is_an_error(tmp_path):
    con, _ = built()
    with pytest.raises(ValueError, match="is not a number"):
        fill(con, tmp_path, lambda es: es[0].update(value="about 5 million"))


def test_proposals_cover_each_company_and_one_derived():
    filers = [syn.standard_filer(cik=i) for i in range(1, 6)]
    con = syn.database(*filers)
    build_and_check(con, {f"C{i}": syn.company(i) for i in range(1, 6)})
    proposals = propose_reconciliation(con)
    assert len(proposals) == 6
    assert [p.company for p in proposals[:5]] == ["C1", "C2", "C3", "C4", "C5"]
    assert len({p.metric for p in proposals[:5]}) == 4
    assert proposals[5].derivation and proposals[5].metric == "revenue"
    assert all(p.derivation is None for p in proposals[:5])
    assert "Our value" in format_proposals(proposals)
    hidden = format_proposals(proposals, show_values=False)
    assert not any(p.our_value in hidden for p in proposals)


# ------------------------------------------------------------- questions about the snapshot


def test_data_questions_on_ordinary_data():
    con = syn.database(syn.standard_filer(fye_month=6))
    findings = data_questions(con, {"AAA": syn.company(1, 6)}, {"revenue": ["Revenues"]})
    answers = [f.answer.split(":")[0].split(";")[0] for f in findings]
    assert answers == ["Yes", "No sign of any", "Yes", "Yes", "No"]


def test_data_questions_notice_each_surprise():
    filer = syn.standard_filer()
    f = filer.edit(tag="Revenues", frame="CY2025Q1")[0]
    filer.add("Revenues", f["start"], f["end"], 7, f["accn"], f["filed"], frame="CY2025Q1")
    later = f["filed"] + timedelta(days=90)
    filer.add("Revenues", f["start"], f["end"], 8, filer.accn(2025, 2), later)
    q4 = (filer.quarter_start(2024, 4), filer.quarter_end(2024, 4))
    filer.add("Revenues", *q4, 1, filer.accn(2024, 4), f["filed"], form="10-K")
    con = syn.database(filer)
    findings = data_questions(con, {"AAA": syn.company(1, 6)}, {"revenue": ["Revenues"]})
    assert [f.answer.split(":")[0] for f in findings[:4]] == ["No", "Possibly", "No", "No"]
    q4_answer = data_questions(con, {"AAA": syn.company()}, {"revenue": ["Revenues"]})[-1]
    assert q4_answer.answer.startswith("Yes, for FY2024Q4")
    assert "FY2024Q4 Revenues in 10-K" in format_findings([q4_answer])


def test_data_questions_on_an_empty_database():
    findings = data_questions(syn.database(syn.SyntheticFiler(1)), {}, {})
    assert findings[0].answer == "No. Load the snapshot first"
