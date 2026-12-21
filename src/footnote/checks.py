"""Data checks that stop the build, cited allowlists, and reconciliation by hand (D8, D9).

Every check returns all the problems it finds, and run_checks raises them together, so the owner
sees the full list once instead of fixing one error at a time.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import duckdb
import yaml

from footnote.clean import (
    QUARTER_DAYS,
    UNIT,
    YEAR_DAYS,
    BuiltMetric,
    TagHistory,
    annual_end_months,
    build_clean_quarterly,
    fiscal_label,
    load_duration_facts,
    recent_labels,
    tag_history,
)
from footnote.schema import METRICS

MAX_REVENUE_SWING = Decimal("0.5")
ALL_PERIODS = "ALL"

# A duplicate or a reconciliation mismatch is an error in our data, so neither can be excused.
ALLOWLISTABLE = (
    "missing_metric",
    "revenue_swing",
    "quarter_duration",
    "year_sum",
    "derived_vintage",
)

_ACCESSION = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_PLACEHOLDER = re.compile(r"\b(unverified|todo|tbd|fixme|placeholder)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Problem:
    check: str
    company: str
    metric: str
    period: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.check}] {self.company} {self.metric} {self.period}: {self.detail}"

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.check, self.company, self.metric, self.period)


class CheckError(RuntimeError):
    """One or more data checks failed. Lists every problem."""

    def __init__(self, problems: Iterable[Problem]) -> None:
        self.problems = tuple(problems)
        super().__init__(
            f"{len(self.problems)} data check problem(s):\n- "
            + "\n- ".join(str(p) for p in self.problems)
        )


# ---------------------------------------------------------------- allowlist


@dataclass(frozen=True)
class AllowEntry:
    """One excused oddity, with the filing that explains it.

    `period` is a calendar label, or ALL for a line the company never reports.
    """

    check: str
    company: str
    metric: str
    period: str
    accession: str
    section: str
    reason: str

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.check, self.company, self.metric, self.period)


def _read_yaml_list(path: str | Path, what: str) -> list[dict[str, Any]]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    doc = [] if doc is None else doc
    if not isinstance(doc, list) or any(not isinstance(d, dict) for d in doc):
        raise ValueError(f"{what} file {path} must be a YAML list of entries")
    return doc


def _blank(v: Any) -> bool:
    return not isinstance(v, str) or not v.strip() or bool(_PLACEHOLDER.search(v))


def load_allowlist(path: str | Path) -> tuple[AllowEntry, ...]:
    """Read allowlist entries. A missing or extra field is an error."""
    names = {f.name for f in fields(AllowEntry)}
    entries, errors = [], []
    for i, d in enumerate(_read_yaml_list(path, "allowlist"), 1):
        if set(d) != names:
            missing, extra = sorted(names - set(d)), sorted(set(d) - names)
            errors.append(f"entry {i}: missing {missing}, unexpected {extra}")
        else:
            entries.append(AllowEntry(**d))
    if errors:
        raise ValueError(f"bad allowlist {path}: " + "; ".join(errors))
    return tuple(entries)


def _entry_problem(e: AllowEntry, detail: str) -> Problem:
    return Problem("allowlist", str(e.company), str(e.metric), str(e.period), detail)


def _check_entry(
    con: duckdb.DuckDBPyConnection, companies: Mapping[str, Mapping[str, Any]], e: AllowEntry
) -> list[str]:
    blank = [f.name for f in fields(AllowEntry) if _blank(getattr(e, f.name))]
    if blank:
        return [f"empty or placeholder field: {', '.join(blank)}"]
    out = []
    if e.check not in ALLOWLISTABLE:
        out.append(f"check {e.check!r} cannot be excused")
    if e.company not in companies:
        out.append("unknown company")
    elif not _ACCESSION.match(e.accession):
        out.append(f"{e.accession!r} is not an accession number")
    elif not con.execute(
        "SELECT count(*) FROM raw_facts WHERE cik = ? AND accn = ?",
        [companies[e.company]["cik"], e.accession],
    ).fetchone()[0]:
        out.append(f"{e.accession} is not one of this company's filings in raw_facts")
    return out


def apply_allowlist(
    con: duckdb.DuckDBPyConnection,
    companies: Mapping[str, Mapping[str, Any]],
    allowlist: Iterable[AllowEntry],
    found: Iterable[Problem],
) -> list[Problem]:
    """Problems left after the allowlist, plus problems with the allowlist itself.

    An entry excuses something only if it is complete, cites a filing this company really has in
    the snapshot, and matches a problem that was found.
    """
    found = list(found)
    raised = {p.key for p in found}
    excused: set[tuple[str, str, str, str]] = set()
    entry_problems = []
    for e in allowlist:
        faults = _check_entry(con, companies, e)
        if not faults and e.key in excused:
            faults = [f"listed twice for {e.check}"]
        elif not faults and e.key not in raised:
            faults = [f"unused: {e.check} found nothing here, so remove the entry"]
        if faults:
            entry_problems += [_entry_problem(e, f) for f in faults]
        else:
            excused.add(e.key)
    return [p for p in found if p.key not in excused] + entry_problems


# ---------------------------------------------------------------- the checks


def check_missing_metric(
    con: duckdb.DuckDBPyConnection, companies: Mapping[str, Mapping[str, Any]]
) -> list[Problem]:
    """Every company needs every metric in each of its 8 most recent quarters."""
    have: dict[tuple[str, str], set[str]] = {}
    for c, m, w in con.execute(
        "SELECT company, metric, calendar_label FROM clean_quarterly"
    ).fetchall():
        have.setdefault((c, m), set()).add(w)
    out = []
    for c in companies:
        labels = set().union(*(v for (company, _), v in have.items() if company == c))
        window = recent_labels(max(labels)) if labels else []
        for m in METRICS:
            missing = [w for w in window if w not in have.get((c, m), ())]
            if len(missing) == len(window):
                out.append(Problem("missing_metric", c, m, ALL_PERIODS, "no value in any quarter"))
            else:
                out += [Problem("missing_metric", c, m, w, "no value") for w in missing]
    return out


def check_duplicate_quarter(con: duckdb.DuckDBPyConnection) -> list[Problem]:
    """The table's UNIQUE constraint also blocks this; the check covers a copied table."""
    rows = con.execute(
        """
        SELECT company, metric, calendar_label, count(*), string_agg(accn, ', ' ORDER BY accn)
        FROM clean_quarterly GROUP BY ALL HAVING count(*) > 1 ORDER BY ALL
        """
    ).fetchall()
    return [Problem("duplicate_quarter", c, m, w, f"{n} rows: {a}") for c, m, w, n, a in rows]


def check_revenue_swing(
    con: duckdb.DuckDBPyConnection, limit: Decimal = MAX_REVENUE_SWING
) -> list[Problem]:
    """Revenue that moves by more than half in one quarter is usually a data error."""
    by_company: dict[str, dict[str, Decimal]] = {}
    for c, w, v in con.execute(
        "SELECT company, calendar_label, value FROM clean_quarterly WHERE metric = 'revenue'"
    ).fetchall():
        by_company.setdefault(c, {})[w] = v
    out = []
    for c, values in sorted(by_company.items()):
        for w in sorted(values):
            previous = recent_labels(w, 2)[0]
            if previous not in values:
                continue
            before, now = values[previous], values[w]
            if before <= 0:
                detail = f"revenue in {previous} is {before:f}, so no change can be computed"
            elif abs(now - before) > limit * before:
                detail = f"{before:f} to {now:f} ({(now - before) / before:+.1%})"
            else:
                continue
            out.append(Problem("revenue_swing", c, "revenue", w, detail))
    return out


def check_quarter_duration(con: duckdb.DuckDBPyConnection) -> list[Problem]:
    """Days are recomputed from the dates, so a wrong stored day count cannot hide a problem."""
    rows = con.execute(
        """
        SELECT company, metric, calendar_label, period_start, period_end,
               date_diff('day', period_start, period_end) + 1 AS n, days, accn
        FROM clean_quarterly WHERE n NOT BETWEEN ? AND ? OR n <> days ORDER BY ALL
        """,
        list(QUARTER_DAYS),
    ).fetchall()
    return [
        Problem("quarter_duration", c, m, w, f"{s} to {e} is {n} days, stored as {d} ({a})")
        for c, m, w, s, e, n, d, a in rows
    ]


def rounding_unit(values: Iterable[Decimal]) -> Decimal:
    """The unit the figures are rounded to: 1000 when every one ends in three zeros."""
    values = [v for v in values if v]
    if not values or any(v != v.to_integral_value() for v in values):
        return Decimal(1)
    digits = [str(abs(int(v))) for v in values]
    return Decimal(10) ** min(6, *(len(d) - len(d.rstrip("0")) for d in digits))


def check_year_sum(
    con: duckdb.DuckDBPyConnection, companies: Mapping[str, Mapping[str, Any]]
) -> list[Problem]:
    """Four quarters must add up to the full year, within the filing's own rounding.

    For a derived Q4 this tests the nine-month figure against the three reported quarters.
    For a reported Q4 it tests the quarter itself.
    """
    histories: dict[tuple[str, str], TagHistory] = {}
    out = []
    for c, m, tag, w, fiscal in con.execute(
        """
        SELECT company, metric, tag, calendar_label, fiscal_label FROM clean_quarterly
        WHERE fiscal_label LIKE '%Q4' ORDER BY ALL
        """
    ).fetchall():
        if (c, tag) not in histories:
            facts = load_duration_facts(con, companies[c]["cik"], [tag])[tag]
            histories[c, tag] = tag_history(facts, companies[c]["fiscal_year_end_month"])
        h = histories[c, tag]
        by_fiscal = {q.fiscal_label: q.value for q in h.quarters.values()}
        absent = [x for x in recent_labels(fiscal, 4) if x not in by_fiscal]
        if absent or fiscal not in h.full_years:
            what = ", ".join(absent) or "the full-year figure"
            out.append(Problem("year_sum", c, m, w, f"cannot check {fiscal}: no {what}"))
            continue
        year = h.full_years[fiscal].current
        parts = [by_fiscal[x] for x in recent_labels(fiscal, 4)]
        # Five figures each rounded to the nearest unit can differ by up to 2.5 units
        if abs(sum(parts) - year.value) > 2 * rounding_unit([*parts, year.value]):
            detail = (
                f"quarters {' + '.join(f'{p:f}' for p in parts)} = {sum(parts):f}, "
                f"full year {year.value_text} ({year.accn})"
            )
            out.append(Problem("year_sum", c, m, w, detail))
    return out


def check_derived_vintage(con: duckdb.DuckDBPyConnection) -> list[Problem]:
    """A restatement of only one side of the subtraction lands entirely in the derived quarter."""
    out = []
    for c, m, w, text in con.execute(
        """
        SELECT company, metric, calendar_label, derivation FROM clean_quarterly
        WHERE derived ORDER BY ALL
        """
    ).fetchall():
        d = json.loads(text)
        if not d["mixed_vintage"]:
            continue
        sides = []
        for name in ("full_year", "nine_months"):
            s = d[name]
            was = ", ".join(e["value"] for e in s["earlier_values"])
            change = f"was {was}" if was else "never restated"
            sides.append(f"{name} {s['value']} ({s['accn']}, filed {s['filed']}, {change})")
        detail = "only one side was restated: " + "; ".join(sides)
        out.append(Problem("derived_vintage", c, m, w, detail))
    return out


def run_checks(
    con: duckdb.DuckDBPyConnection,
    companies: Mapping[str, Mapping[str, Any]],
    allowlist: Iterable[AllowEntry] = (),
    reconciliation: Iterable[ReconEntry] | None = None,
) -> None:
    """Run every check and raise CheckError with the whole list.

    Reconciliation runs only when its entries are passed, because the owner can fill them in only
    after the table exists.
    """
    found = [
        *check_missing_metric(con, companies),
        *check_duplicate_quarter(con),
        *check_revenue_swing(con),
        *check_quarter_duration(con),
        *check_year_sum(con, companies),
        *check_derived_vintage(con),
    ]
    problems = apply_allowlist(con, companies, allowlist, found)
    if reconciliation is not None:
        problems += check_reconciliation(con, companies, reconciliation)
    if problems:
        raise CheckError(problems)


def build_and_check(
    con: duckdb.DuckDBPyConnection,
    companies: Mapping[str, Mapping[str, Any]],
    allowlist: Iterable[AllowEntry] = (),
) -> list[BuiltMetric]:
    """Build clean_quarterly and keep it only if every check passes.

    On any failure the table is removed, so nothing later can read unchecked or stale values.
    raw_facts is untouched and the table can always be rebuilt from it.
    """
    con.execute("BEGIN")
    try:
        built = build_clean_quarterly(con, companies)
        run_checks(con, companies, allowlist)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        con.execute("DROP TABLE IF EXISTS clean_quarterly")
        raise
    return built


# ---------------------------------------------------------------- reconciliation


@dataclass(frozen=True)
class ReconEntry:
    """One figure the owner read in a filing.

    For a derived quarter the filing has no printed figure, so `value` is the company's own
    fourth-quarter figure from its earnings release and `earnings_release` says where it is.
    """

    company: str
    metric: str
    period: str
    value: Decimal | None
    accession: str
    statement_line: str
    confirmed_by_owner: bool
    earnings_release: str | None = None


def load_reconciliation(path: str | Path) -> tuple[ReconEntry, ...]:
    """Read the owner's file. Values may be numbers or text; an unreadable one is an error."""
    names = {f.name for f in fields(ReconEntry)}
    required = names - {"earnings_release"}
    entries, errors = [], []
    for i, d in enumerate(_read_yaml_list(path, "reconciliation"), 1):
        if not required <= set(d) <= names:
            missing, extra = sorted(required - set(d)), sorted(set(d) - names)
            errors.append(f"entry {i}: missing {missing}, unexpected {extra}")
            continue
        value = d["value"]
        if value is not None:
            try:
                value = Decimal(str(value).replace(",", ""))
            except InvalidOperation:
                value = Decimal("NaN")
            if not value.is_finite():
                errors.append(f"entry {i}: value {d['value']!r} is not a number")
                continue
        entries.append(ReconEntry(**{**d, "value": value}))
    if errors:
        raise ValueError(f"bad reconciliation file {path}: " + "; ".join(errors))
    return tuple(entries)


def _check_recon_entry(con: duckdb.DuckDBPyConnection, e: ReconEntry) -> tuple[str | None, bool]:
    """Return (what is wrong or None, whether the row is derived)."""
    if e.confirmed_by_owner is not True:
        return "not confirmed by the owner", False
    if e.value is None or _blank(e.statement_line) or _blank(e.accession):
        return "needs a value, an accession and a statement line", False
    row = con.execute(
        """
        SELECT value_text, accn, derived, derivation FROM clean_quarterly
        WHERE company = ? AND metric = ? AND calendar_label = ?
        """,
        [str(e.company), str(e.metric), str(e.period)],
    ).fetchone()
    if row is None:
        return "no such row in clean_quarterly", False
    ours, accn, derived, derivation = Decimal(row[0]), *row[1:]
    if derived and _blank(e.earnings_release):
        return "derived quarter: say which earnings release the value comes from", derived
    if e.accession != accn:
        return f"accession {e.accession} does not match {accn}", derived
    tolerance = Decimal(0)
    if derived:
        d = json.loads(derivation)
        sources = [Decimal(d[k]["value"]) for k in ("full_year", "nine_months")]
        # Three figures each rounded to the nearest unit can differ by up to 1.5 units
        tolerance = rounding_unit([*sources, e.value])
    if abs(ours - e.value) > tolerance:
        return f"clean_quarterly has {ours:f}, the filing has {e.value:f}", derived
    return None, derived


def check_reconciliation(
    con: duckdb.DuckDBPyConnection,
    companies: Mapping[str, Mapping[str, Any]],
    entries: Iterable[ReconEntry],
) -> list[Problem]:
    """Compare the owner's figures with clean_quarterly.

    Fails on an unconfirmed entry, a mismatch, a company with no confirmed value, or no confirmed
    derived quarter.
    """
    out = []
    covered: set[str] = set()
    derived_covered = False
    seen = set()
    for e in entries:
        key = (str(e.company), str(e.metric), str(e.period))
        fault, derived = _check_recon_entry(con, e)
        if fault is None and key in seen:
            fault = "listed twice"
        seen.add(key)
        if fault:
            out.append(Problem("reconciliation", *key, fault))
        else:
            covered.add(e.company)
            derived_covered = derived_covered or derived
    out += [
        Problem("reconciliation", c, "any", ALL_PERIODS, "no confirmed, matching value")
        for c in companies
        if c not in covered
    ]
    any_derived = con.execute("SELECT count(*) FROM clean_quarterly WHERE derived").fetchone()[0]
    if any_derived and not derived_covered:
        detail = "no confirmed, matching derived quarter"
        out.append(Problem("reconciliation", "any", "any", ALL_PERIODS, detail))
    return out


@dataclass(frozen=True)
class Proposal:
    """One value for the owner to check by hand, and where to look."""

    company: str
    metric: str
    period: str
    fiscal_period: str
    period_start: str
    period_end: str
    tag: str
    accession: str
    form: str | None
    filing_url: str
    our_value: str
    derivation: dict[str, Any] | None


def propose_reconciliation(con: duckdb.DuckDBPyConnection) -> list[Proposal]:
    """One recent reported value per company, rotating the metric, plus one derived Q4.

    The choice is fixed by the table's contents, so nobody picks the easy ones.
    """
    rows = con.execute(
        """
        SELECT company, metric, calendar_label, fiscal_label, period_start, period_end, tag, accn,
               form, cik, value_text, derivation
        FROM clean_quarterly ORDER BY calendar_label DESC, company, metric
        """
    ).fetchall()
    chosen = []
    for i, company in enumerate(sorted({r[0] for r in rows})):
        rotation = [METRICS[(i + j) % len(METRICS)] for j in range(len(METRICS))]
        mine = [r for r in rows if r[0] == company and r[11] is None]
        chosen += sorted(mine, key=lambda r, order=rotation: order.index(r[1]))[:1]
    derived = [r for r in rows if r[11] is not None]
    chosen += sorted(derived, key=lambda r: r[1] != "revenue")[:1]
    return [
        Proposal(
            company=r[0],
            metric=r[1],
            period=r[2],
            fiscal_period=r[3],
            period_start=r[4].isoformat(),
            period_end=r[5].isoformat(),
            tag=r[6],
            accession=r[7],
            form=r[8],
            filing_url=f"https://www.sec.gov/Archives/edgar/data/{r[9]}/{r[7].replace('-', '')}/",
            our_value=r[10],
            derivation=json.loads(r[11]) if r[11] else None,
        )
        for r in chosen
    ]


def format_proposals(proposals: Iterable[Proposal], show_values: bool = True) -> str:
    """Instructions for the owner. Hide the values to read each filing without being led."""
    lines = []
    for i, p in enumerate(proposals, 1):
        lines += [
            f"{i}. {p.company} {p.metric}, {p.period} ({p.fiscal_period})",
            f"   Period: {p.period_start} to {p.period_end}. Tag: {p.tag}",
            f"   Filing: {p.form} {p.accession} {p.filing_url}",
        ]
        if p.derivation:
            year, nine = p.derivation["full_year"], p.derivation["nine_months"]
            lines += [
                "   Derived: full year minus nine months. Check the result against the company's",
                "   own fourth-quarter figure in its earnings release (8-K exhibit).",
                f"   Full year in {year['accn']}, nine months in {nine['accn']}",
            ]
            if show_values:
                lines.append(f"   {year['value']} minus {nine['value']}")
        if show_values:
            lines.append(f"   Our value: {p.our_value} {UNIT}")
    return "\n".join(lines)


def reconciliation_template(proposals: Iterable[Proposal]) -> str:
    """YAML for the owner to fill in. Values are left empty so each is typed from the filing."""
    entries = []
    for p in proposals:
        e = {
            "company": p.company,
            "metric": p.metric,
            "period": p.period,
            "value": None,
            "accession": p.accession,
            "statement_line": "",
            "confirmed_by_owner": False,
        }
        if p.derivation:
            e["earnings_release"] = ""
        entries.append(e)
    head = (
        "# Open each filing, type the figure in whole dollars, name the statement line,\n"
        "# then set confirmed_by_owner to true.\n"
    )
    return head + yaml.safe_dump(entries, sort_keys=False)


# ---------------------------------------------------------------- what the snapshot contains


@dataclass(frozen=True)
class Finding:
    question: str
    answer: str
    examples: tuple[str, ...] = ()


def _snapshot_findings(con: duckdb.DuckDBPyConnection) -> list[Finding]:
    framed = con.execute("SELECT count(*) FROM raw_facts WHERE frame IS NOT NULL").fetchone()[0]
    if not framed:
        return [Finding("Does raw_facts hold any framed facts?", "No. Load the snapshot first")]
    repeats = con.execute(
        """
        SELECT cik, tag, unit, frame, count(*) AS n FROM raw_facts WHERE frame IS NOT NULL
        GROUP BY cik, taxonomy, tag, unit, frame HAVING n > 1 ORDER BY ALL
        """
    ).fetchall()
    conflicts = con.execute(
        """
        SELECT cik, tag, unit, period_start, period_end, accn, count(DISTINCT val_text) AS n
        FROM raw_facts GROUP BY cik, taxonomy, tag, unit, period_start, period_end, accn
        HAVING n > 1 ORDER BY ALL
        """
    ).fetchall()
    late = con.execute(
        """
        WITH last AS (
            SELECT cik, taxonomy, tag, unit, period_start, period_end, max(filed) AS filed
            FROM raw_facts GROUP BY ALL
        )
        SELECT f.cik, f.tag, f.frame, f.accn, f.filed, l.filed
        FROM raw_facts f JOIN last l
          ON f.cik = l.cik AND f.taxonomy = l.taxonomy AND f.tag = l.tag AND f.unit = l.unit
         AND f.period_start IS NOT DISTINCT FROM l.period_start AND f.period_end = l.period_end
        WHERE f.frame IS NOT NULL AND l.filed > f.filed ORDER BY ALL
        """
    ).fetchall()
    return [
        Finding(
            "Is there at most one fact per company, tag, unit and frame?",
            f"{'No' if repeats else 'Yes'}: {len(repeats)} repeats in {framed} framed facts",
            tuple(f"cik {c} {t} {u} {f}: {n} facts" for c, t, u, f, n in repeats[:5]),
        ),
        Finding(
            "Are segment facts present?",
            # The file has no segment field, so a leaked segment fact shows up only as a conflict
            f"Possibly: {len(conflicts)} figures have two values in one filing"
            if conflicts
            else "No sign of any: no filing gives two values for one tag, unit and period",
            tuple(f"cik {r[0]} {r[1]} {r[2]} {r[3]} to {r[4]} ({r[5]})" for r in conflicts[:5]),
        ),
        Finding(
            "Is the framed fact always the last filed one for its dates?",
            f"{'No' if late else 'Yes'}: {len(late)} framed facts have a later report",
            tuple(f"cik {c} {t} {f}: {a}, filed {x}, later {y}" for c, t, f, a, x, y in late[:5]),
        ),
    ]


def data_questions(
    con: duckdb.DuckDBPyConnection,
    companies: Mapping[str, Mapping[str, Any]],
    candidates: Mapping[str, Iterable[str]],
) -> list[Finding]:
    """Answer the open questions in PLAN.md Part 6 from raw_facts itself."""
    out = _snapshot_findings(con)
    tags = list(dict.fromkeys(t for ts in candidates.values() for t in ts))
    for ticker, c in companies.items():
        month = c["fiscal_year_end_month"]
        facts = [f for fs in load_duration_facts(con, c["cik"], tags).values() for f in fs]
        ends = annual_end_months(facts).most_common()
        counts = ", ".join(f"month {k} ({n} facts)" for k, n in ends)
        answer = "No annual facts to check"
        if ends:
            answer = f"{'Yes' if ends[0][0] == month else 'No'}: 10-K years end in {counts}"
        out.append(Finding(f"{ticker}: does the fiscal year end in month {month}?", answer))

        q4: set[tuple[str, str, str, str]] = set()
        years = set()
        for f in facts:
            try:
                fiscal = fiscal_label(f.end, month)
            except ValueError:
                continue
            if fiscal.endswith("Q4") and QUARTER_DAYS[0] <= f.days <= QUARTER_DAYS[1]:
                q4.add((fiscal, f.tag, str(f.form), f.accn))
            elif fiscal.endswith("Q4") and YEAR_DAYS[0] <= f.days <= YEAR_DAYS[1]:
                years.add(fiscal)
        found = sorted({x[0] for x in q4})
        out.append(
            Finding(
                f"{ticker}: is a discrete fourth quarter reported?",
                f"{'Yes, for ' + ', '.join(found) if found else 'No'}; "
                f"{len(years)} fiscal years have a full-year figure",
                tuple(f"{a} {t} in {form} {accn}" for a, t, form, accn in sorted(q4)[:5]),
            )
        )
    return out


def format_findings(findings: Iterable[Finding]) -> str:
    lines = []
    for f in findings:
        lines += [f.question, f"  {f.answer}", *(f"    {e}" for e in f.examples)]
    return "\n".join(lines)
