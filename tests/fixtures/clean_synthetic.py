"""Synthetic raw_facts for the cleaning and check tests. Every company and value is invented.

SyntheticFiler writes the facts a real filer would: three 10-Qs (quarter and year to date) and one
10-K (full year) per fiscal year, and puts the SEC's frame on quarters only. Real tickers are never
used here.
"""

from __future__ import annotations

from datetime import date, timedelta

import duckdb

from footnote.ingest import RAW_FACTS_DDL
from footnote.schema import METRICS

TAGS = {
    "revenue": "Revenues",
    "operating_income": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
    "operating_expenses": "OperatingExpenses",
}


def month_end(year: int, month: int) -> date:
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def calendar_frame(start: date, end: date) -> str:
    middle = start + (end - start) / 2
    return f"CY{middle.year}Q{(middle.month + 2) // 3}"


class SyntheticFiler:
    """One invented company. `value(tag, n)` gives the figure for the n-th quarter."""

    def __init__(self, cik: int, fye_month: int = 12, first_year: int = 2023) -> None:
        self.cik = cik
        self.fye_month = fye_month
        self.first_year = first_year
        self.facts: list[dict] = []

    def accn(self, year: int, quarter: int) -> str:
        return f"{self.cik:010d}-{year % 100:02d}-{quarter:06d}"

    def quarter_end(self, fiscal_year: int, quarter: int) -> date:
        months = self.fye_month - 3 * (4 - quarter)
        return (
            month_end(fiscal_year, months)
            if months > 0
            else month_end(fiscal_year - 1, months + 12)
        )

    def quarter_start(self, fiscal_year: int, quarter: int) -> date:
        before = (fiscal_year, quarter - 1) if quarter > 1 else (fiscal_year - 1, 4)
        return self.quarter_end(*before) + timedelta(days=1)

    def add(
        self,
        tag: str,
        start: date,
        end: date,
        value: int | str,
        accn: str,
        filed: date,
        form: str = "10-Q",
        frame: str | None = None,
        fy: int = 1999,
        fp: str = "Q1",
    ) -> None:
        """fy and fp default to nonsense, so a test fails if the code ever reads them."""
        self.facts.append(
            {
                "tag": tag,
                "start": start,
                "end": end,
                "value": str(value),
                "accn": accn,
                "fy": fy,
                "fp": fp,
                "form": form,
                "filed": filed,
                "frame": frame,
            }
        )

    def add_year(self, tag: str, fiscal_year: int, values: list[int], quarters: int = 4) -> None:
        """File `quarters` quarters of a year the usual way. Q4 appears only inside the year."""
        start = self.quarter_start(fiscal_year, 1)
        for q in range(1, min(quarters, 3) + 1):
            end = self.quarter_end(fiscal_year, q)
            q_start = self.quarter_start(fiscal_year, q)
            accn, filed = self.accn(fiscal_year, q), end + timedelta(days=35)
            frame = calendar_frame(q_start, end)
            self.add(tag, q_start, end, values[q - 1], accn, filed, frame=frame)
            if q > 1:
                self.add(tag, start, end, sum(values[:q]), accn, filed)
        if quarters == 4:
            end = self.quarter_end(fiscal_year, 4)
            accn, filed = self.accn(fiscal_year, 4), end + timedelta(days=50)
            self.add(tag, start, end, sum(values), accn, filed, form="10-K")

    def edit(self, **match) -> list[dict]:
        """Facts whose fields equal `match`, for a test to change in place."""
        return [f for f in self.facts if all(f[k] == v for k, v in match.items())]

    def drop(self, **match) -> None:
        gone = self.edit(**match)
        assert gone, f"nothing matches {match}"
        self.facts = [f for f in self.facts if f not in gone]


def standard_filer(
    cik: int = 1, fye_month: int = 12, years: int = 3, last_quarters: int = 2
) -> SyntheticFiler:
    """A filer with every metric, steady growth, and `last_quarters` quarters in its last year."""
    filer = SyntheticFiler(cik, fye_month)
    for i, metric in enumerate(METRICS):
        for y in range(years):
            values = [(1000 * (i + 1) + 10 * (4 * y + q) + 1) * 1000 for q in range(4)]
            quarters = last_quarters if y == years - 1 else 4
            filer.add_year(TAGS[metric], filer.first_year + y, values, quarters)
    return filer


def company(cik: int = 1, fye_month: int = 12, **tags: list[str]) -> dict:
    """Config for one synthetic company. Pass a metric to override its tags."""
    return {
        "cik": cik,
        "fiscal_year_end_month": fye_month,
        "tags": {m: tags.get(m, [TAGS[m]]) for m in METRICS},
    }


def database(*filers: SyntheticFiler) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute(RAW_FACTS_DDL)
    rows = [
        [
            f.cik, "SYNTHETIC TEST CO", "us-gaap", x["tag"], x.get("unit", "USD"),
            x["start"], x["end"], x["value"], x["value"], x["accn"], x["fy"], x["fp"],
            x["form"], x["filed"], x["frame"], "synthetic", "0" * 64,
        ]
        for f in filers
        for x in f.facts
    ]  # fmt: skip
    # One column at a time: row-by-row inserts make the suite several times slower
    columns = [list(c) for c in zip(*rows, strict=True)]
    if columns:
        picks = ", ".join(["unnest(?)"] * len(columns))
        con.execute(
            f"INSERT INTO raw_facts SELECT {picks}, TIMESTAMP '2026-01-01'",
            columns,
        )
    return con
