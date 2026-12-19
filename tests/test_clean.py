"""Tests for clean_quarterly. All companies, accessions and values are synthetic."""

from __future__ import annotations

import importlib.util
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from footnote.clean import (
    CleanError,
    build_clean_quarterly,
    calendar_label,
    fiscal_label,
    format_profile,
    nearest_month_end,
    profile_tags,
    recent_labels,
)

_spec = importlib.util.spec_from_file_location(
    "clean_synthetic", Path(__file__).parent / "fixtures" / "clean_synthetic.py"
)
syn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(syn)


def build(filer, **tags):
    con = syn.database(filer)
    build_clean_quarterly(con, {"AAA": syn.company(filer.cik, filer.fye_month, **tags)})
    return con


def rows(con, metric="revenue", columns="calendar_label, value_text, derived"):
    return con.execute(
        f"SELECT {columns} FROM clean_quarterly WHERE metric = ? ORDER BY period_start", [metric]
    ).fetchall()


def derivation(con, label, metric="revenue"):
    text = con.execute(
        "SELECT derivation FROM clean_quarterly WHERE metric = ? AND calendar_label = ?",
        [metric, label],
    ).fetchone()[0]
    return json.loads(text) if text else None


# ------------------------------------------------------------- labels


@pytest.mark.parametrize(
    ("end", "month", "label"),
    [
        (date(2026, 3, 31), 12, "FY2026Q1"),
        (date(2025, 12, 31), 12, "FY2025Q4"),
        (date(2026, 6, 30), 6, "FY2026Q4"),
        (date(2026, 9, 30), 6, "FY2027Q1"),
        (date(2025, 12, 31), 6, "FY2026Q2"),
        (date(2026, 1, 3), 12, "FY2025Q4"),  # 53-week year that ends in January
        (date(2025, 12, 28), 12, "FY2025Q4"),
        (date(2025, 9, 27), 9, "FY2025Q4"),
        (date(2025, 10, 4), 9, "FY2025Q4"),
    ],
)
def test_fiscal_label_comes_from_the_period_end(end, month, label):
    assert fiscal_label(end, month) == label


def test_fiscal_label_refuses_a_date_that_is_not_a_quarter_end():
    with pytest.raises(ValueError, match="not a fiscal quarter end"):
        fiscal_label(date(2026, 4, 30), 12)


def test_nearest_month_end_handles_february_and_year_ends():
    assert nearest_month_end(date(2024, 2, 27)) == date(2024, 2, 29)
    assert nearest_month_end(date(2026, 1, 2)) == date(2025, 12, 31)
    assert nearest_month_end(date(2025, 12, 31)) == date(2025, 12, 31)


def test_calendar_label_uses_the_middle_of_the_period():
    assert calendar_label(date(2026, 4, 1), date(2026, 6, 30)) == "CY2026Q2"
    assert calendar_label(date(2025, 9, 28), date(2026, 1, 3)) == "CY2025Q4"


def test_recent_labels_cross_a_year():
    assert recent_labels("CY2026Q2", 4) == ["CY2025Q3", "CY2025Q4", "CY2026Q1", "CY2026Q2"]


# ------------------------------------------------------------- reported and derived quarters


def test_eight_quarters_with_q4_derived():
    con = build(syn.standard_filer())
    got = rows(con)
    assert [r[0] for r in got] == recent_labels("CY2025Q2", 8)
    assert [r[0] for r in got if r[2]] == ["CY2023Q4", "CY2024Q4"]
    assert dict((r[0], r[1]) for r in got)["CY2024Q4"] == "1071000"
    assert con.execute("SELECT count(*) FROM clean_quarterly").fetchone()[0] == 32


def test_columns_match_the_shared_contract():
    con = build(syn.standard_filer())
    got = [(r[0], r[1]) for r in con.execute("DESCRIBE clean_quarterly").fetchall()]
    assert got == [
        ("company", "VARCHAR"),
        ("cik", "INTEGER"),
        ("metric", "VARCHAR"),
        ("tag", "VARCHAR"),
        ("unit", "VARCHAR"),
        ("value", "DECIMAL(38,6)"),
        ("value_text", "VARCHAR"),
        ("period_start", "DATE"),
        ("period_end", "DATE"),
        ("days", "INTEGER"),
        ("calendar_label", "VARCHAR"),
        ("fiscal_label", "VARCHAR"),
        ("accn", "VARCHAR"),
        ("form", "VARCHAR"),
        ("filed", "DATE"),
        ("derived", "BOOLEAN"),
        ("derivation", "VARCHAR"),
    ]


def test_derivation_names_both_source_facts():
    filer = syn.standard_filer()
    con = build(filer)
    d = derivation(con, "CY2024Q4")
    assert d["method"] == "full_year_minus_nine_months"
    assert d["full_year"]["accn"] == filer.accn(2024, 4)
    assert d["nine_months"]["accn"] == filer.accn(2024, 3)
    assert d["full_year"]["period_start"] == d["nine_months"]["period_start"] == "2024-01-01"
    assert d["nine_months"]["period_end"] == "2024-09-30"
    assert not d["mixed_vintage"]
    assert derivation(con, "CY2024Q3") is None
    start, days = con.execute(
        "SELECT period_start, days FROM clean_quarterly "
        "WHERE metric = 'revenue' AND calendar_label = 'CY2024Q4'"
    ).fetchone()
    assert (start, days) == (date(2024, 10, 1), 92)


def test_june_year_end_derives_calendar_q2_without_an_annual_frame():
    filer = syn.standard_filer(fye_month=6)
    assert not [f for f in filer.facts if f["form"] == "10-K" and f["frame"]]
    con = build(filer)
    got = rows(con, columns="calendar_label, fiscal_label, derived")
    assert ("CY2024Q2", "FY2024Q4", True) in got
    assert ("CY2024Q3", "FY2025Q1", False) in got
    assert [g[0] for g in got if g[2]] == ["CY2023Q2", "CY2024Q2"]


def test_fy_and_fp_are_never_used():
    filer = syn.standard_filer()
    before = rows(build(filer), columns="*")
    for f in filer.facts:
        f["fy"], f["fp"] = 2031, "Q3"
    assert rows(build(filer), columns="*") == before


def test_reported_q4_wins_over_a_derived_one():
    filer = syn.standard_filer()
    q4 = (filer.quarter_start(2024, 4), filer.quarter_end(2024, 4))
    accn, filed = filer.accn(2024, 4), q4[1] + timedelta(days=50)
    filer.add("Revenues", *q4, 1071000, accn, filed, form="10-K", frame="CY2024Q4")
    con = build(filer)
    assert ("CY2024Q4", "1071000", False) in rows(con)
    assert derivation(con, "CY2024Q4") is None


def test_year_to_date_and_unframed_facts_are_not_used_as_quarters():
    filer = syn.standard_filer()
    old = filer.edit(tag="Revenues", frame="CY2024Q2")[0]
    filer.add(
        "Revenues", old["start"], old["end"], old["value"], "0000000001-23-000099", old["end"]
    )
    assert len(rows(build(filer))) == 8


def test_point_in_time_frames_are_ignored():
    filer = syn.standard_filer()
    f = filer.edit(tag="Revenues", frame="CY2025Q2")[0]
    f["frame"] = "CY2025Q2I"
    assert rows(build(filer, revenue=["Revenues"]))[-1][0] == "CY2025Q1"


def test_52_53_week_calendar():
    filer = syn.SyntheticFiler(1)
    ends = [date(2024, 3, 30), date(2024, 6, 29), date(2024, 9, 28), date(2025, 1, 4)]
    start = date(2023, 12, 31)
    for tag in syn.TAGS.values():
        q_start = start
        for q, end in enumerate(ends[:3], 1):
            accn, filed = filer.accn(2024, q), end + timedelta(days=30)
            frame = syn.calendar_frame(q_start, end)
            filer.add(tag, q_start, end, 100 * q, accn, filed, frame=frame)
            if q > 1:
                ytd = sum(100 * k for k in range(1, q + 1))
                filer.add(tag, start, end, ytd, accn, filed)
            q_start = end + timedelta(days=1)
        filer.add(tag, start, ends[3], 1000, filer.accn(2024, 4), date(2025, 2, 20), form="10-K")
    got = rows(build(filer), columns="calendar_label, fiscal_label, value_text, days, derived")
    assert got[-1] == ("CY2024Q4", "FY2024Q4", "400", 98, True)
    assert len(got) == 4


def test_exact_decimals_survive():
    filer = syn.standard_filer()
    year = filer.edit(tag="Revenues", form="10-K")[1]
    nine = [f for f in filer.edit(tag="Revenues", accn=filer.accn(2024, 3)) if not f["frame"]][0]
    year["value"], nine["value"] = "12345678901234567890.123456789", "0.000000001"
    con = build(filer)
    assert dict((r[0], r[1]) for r in rows(con))["CY2024Q4"] == "12345678901234567890.123456788"
    value = con.execute(
        "SELECT value FROM clean_quarterly WHERE metric = 'revenue' AND calendar_label = 'CY2024Q4'"
    ).fetchone()[0]
    assert value == Decimal("12345678901234567890.123457")


def test_rebuild_gives_the_same_table():
    con = syn.database(syn.standard_filer())
    config = {"AAA": syn.company()}
    build_clean_quarterly(con, config)
    first = con.execute("SELECT * FROM clean_quarterly").fetchall()
    build_clean_quarterly(con, config)
    assert con.execute("SELECT * FROM clean_quarterly").fetchall() == first


# ------------------------------------------------------------- amendments and restatements


def test_restated_quarter_takes_the_framed_value_and_its_accession():
    filer = syn.standard_filer()
    old = filer.edit(tag="Revenues", frame="CY2024Q2")[0]
    old["frame"] = None
    filer.add("Revenues", old["start"], old["end"], 1099000, filer.accn(2025, 2),
              date(2025, 8, 4), frame="CY2024Q2")  # fmt: skip
    con = build(filer)
    got = rows(con, columns="calendar_label, value_text, accn")
    assert ("CY2024Q2", "1099000", filer.accn(2025, 2)) in got


def test_frame_that_is_not_the_last_filed_value_stops_the_build():
    filer = syn.standard_filer()
    old = filer.edit(tag="Revenues", frame="CY2024Q2")[0]
    filer.add("Revenues", old["start"], old["end"], 5, filer.accn(2025, 2), date(2025, 8, 4))
    with pytest.raises(CleanError, match="SEC should frame the last filed"):
        build(filer)


def test_amended_annual_report_replaces_the_original_in_the_derivation():
    filer = syn.standard_filer()
    year = filer.edit(tag="Revenues", form="10-K")[1]
    filer.add("Revenues", year["start"], year["end"], int(year["value"]) + 7000,
              "0000000001-25-000009", date(2025, 4, 1), form="10-K/A")  # fmt: skip
    con = build(filer)
    d = derivation(con, "CY2024Q4")
    assert d["full_year"]["accn"] == "0000000001-25-000009"
    assert d["full_year"]["earlier_values"] == [
        {"value": year["value"], "accn": year["accn"], "filed": year["filed"].isoformat()}
    ]
    assert d["mixed_vintage"], "only the full year was restated"
    assert ("CY2024Q4", "1078000", True) in rows(con)


def _restate_nine_months(filer, filed):
    nine = [f for f in filer.edit(tag="Revenues", accn=filer.accn(2024, 3)) if not f["frame"]][0]
    filer.add("Revenues", nine["start"], nine["end"], int(nine["value"]) + 5000,
              "0000000001-25-000088", filed)  # fmt: skip
    return nine


def test_nine_months_restated_in_a_later_filing_is_recorded_and_flagged():
    filer = syn.standard_filer()
    nine = _restate_nine_months(filer, date(2025, 11, 5))
    d = derivation(build(filer), "CY2024Q4")
    assert d["nine_months"]["accn"] == "0000000001-25-000088"
    assert d["nine_months"]["restated"]
    assert d["nine_months"]["earlier_values"][0]["value"] == nine["value"]
    assert d["mixed_vintage"]


def test_nine_months_restated_before_the_annual_report_is_not_mixed():
    filer = syn.standard_filer()
    _restate_nine_months(filer, date(2025, 1, 10))
    d = derivation(build(filer), "CY2024Q4")
    assert d["nine_months"]["restated"]
    assert not d["mixed_vintage"]


def test_both_sides_restated_later_is_not_mixed():
    filer = syn.standard_filer()
    _restate_nine_months(filer, date(2025, 11, 5))
    year = filer.edit(tag="Revenues", form="10-K")[1]
    filer.add("Revenues", year["start"], year["end"], int(year["value"]) + 5000,
              "0000000001-26-000004", date(2026, 2, 19), form="10-K")  # fmt: skip
    con = build(filer)
    assert not derivation(con, "CY2024Q4")["mixed_vintage"]
    assert ("CY2024Q4", "1071000", True) in rows(con)


def test_two_annual_values_filed_the_same_day_stop_the_build():
    filer = syn.standard_filer()
    year = filer.edit(tag="Revenues", form="10-K")[1]
    filer.add("Revenues", year["start"], year["end"], 1, "0000000001-25-000077", year["filed"],
              form="10-K/A")  # fmt: skip
    with pytest.raises(CleanError, match="two different full-year values"):
        build(filer)


# ------------------------------------------------------------- failing loudly


def test_two_facts_with_one_frame_stop_the_build():
    filer = syn.standard_filer()
    f = filer.edit(tag="Revenues", frame="CY2024Q2")[0]
    filer.add("Revenues", f["start"] + timedelta(days=1), f["end"], 9, f["accn"], f["filed"],
              frame="CY2024Q2")  # fmt: skip
    with pytest.raises(CleanError, match="duplicate quarter: 2 facts carry frame CY2024Q2"):
        build(filer)


def test_frame_that_disagrees_with_the_dates_stops_the_build():
    filer = syn.standard_filer()
    filer.edit(tag="Revenues", frame="CY2024Q2")[0]["frame"] = "CY2024Q4"
    with pytest.raises(CleanError, match="frame CY2024Q4 but 2024-04-01 to 2024-06-30"):
        build(filer)


def test_mixed_tags_stop_the_build():
    filer = syn.standard_filer()
    for f in filer.edit(tag="Revenues"):
        if f["end"] >= date(2025, 1, 1):
            f["tag"] = "RevenuesOther"
    with pytest.raises(CleanError, match="tags would be mixed. Revenues lacks CY2025Q1, CY2025Q2"):
        build(filer, revenue=["Revenues", "RevenuesOther"])


def test_first_tag_in_order_with_full_coverage_is_used():
    filer = syn.standard_filer()
    for f in filer.edit(tag="Revenues"):
        filer.add("RevenuesOther", f["start"], f["end"], 1, f["accn"], f["filed"], f["form"],
                  f["frame"])  # fmt: skip
    con = build(filer, revenue=["RevenuesOther", "Revenues"])
    assert {r[0] for r in rows(con, columns="tag")} == {"RevenuesOther"}


def test_empty_tag_list_leaves_the_metric_out():
    con = build(syn.standard_filer(), operating_income=[])
    assert rows(con, "operating_income") == []


def test_configured_tag_with_no_data_stops_the_build():
    with pytest.raises(CleanError, match="configure an empty list"):
        build(syn.standard_filer(), operating_income=["NoSuchTag"])


def test_wrong_fiscal_year_end_stops_the_build():
    con = syn.database(syn.standard_filer(fye_month=6))
    with pytest.raises(CleanError, match="month is 12 but annual filings report years ending in"):
        build_clean_quarterly(con, {"AAA": syn.company(fye_month=12)})


def test_every_problem_is_listed_and_the_old_table_is_kept():
    good = syn.standard_filer()
    con = syn.database(good, syn.standard_filer(cik=2))
    build_clean_quarterly(con, {"AAA": syn.company()})
    bad = {
        "AAA": syn.company(operating_income=["NoSuchTag"]),
        "BBB": syn.company(2, fye_month=6),
    }
    with pytest.raises(CleanError) as e:
        build_clean_quarterly(con, bad)
    assert len(e.value.problems) == 2
    assert con.execute("SELECT count(*) FROM clean_quarterly").fetchone()[0] == 32


def test_config_errors_are_all_listed():
    with pytest.raises(CleanError) as e:
        build_clean_quarterly(
            syn.database(syn.standard_filer()),
            {"AAA": {"cik": None, "fiscal_year_end_month": 13, "tags": {"revenue": ["Revenues"]}}},
        )
    assert len(e.value.problems) == 3


# ------------------------------------------------------------- tag profile


def test_profile_shows_coverage_and_absent_tags():
    con = syn.database(syn.standard_filer())
    companies = {"AAA": {"cik": 1, "fiscal_year_end_month": 12}}
    profiles = profile_tags(con, companies, {"revenue": ["Revenues", "NoSuchTag"]})
    got, absent = profiles
    assert (got.window_reported, got.window_derived, got.window_missing) == (6, 2, ())
    assert (got.reported_quarters, got.derived_quarters) == (8, 2)
    assert (got.first, got.last, got.latest_value) == ("CY2023Q1", "CY2025Q2", "1091000")
    assert absent.facts == 0 and absent.first is None
    text = format_profile(profiles)
    assert "6 + 2 of 8" in text and "tag not used" in text
