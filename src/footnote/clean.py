"""Build clean_quarterly from raw_facts: one value per company, metric and quarter (D4, D6, D7).

Every choice is made from a fact's own dates. The SEC's fy and fp fields describe the filing a
fact appeared in, so they are never read here.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import Any

import duckdb

from footnote.schema import METRICS, Period

TAXONOMY = "us-gaap"
UNIT = "USD"
WINDOW = 8

# Days counted inclusively. The SEC's own quarterly frame allows 91 +/- 30; D6 is stricter.
QUARTER_DAYS = (80, 100)
NINE_MONTH_DAYS = (260, 290)
YEAR_DAYS = (350, 380)

_QUARTER_FRAME = re.compile(r"^CY\d{4}Q[1-4]$")  # CY2026Q2I is a point in time, not a quarter

CLEAN_QUARTERLY_DDL = """
CREATE OR REPLACE TABLE clean_quarterly (
    company        VARCHAR       NOT NULL,
    cik            INTEGER       NOT NULL,
    metric         VARCHAR       NOT NULL,
    tag            VARCHAR       NOT NULL,
    unit           VARCHAR       NOT NULL,
    value          DECIMAL(38,6) NOT NULL,
    value_text     VARCHAR       NOT NULL,
    period_start   DATE          NOT NULL,
    period_end     DATE          NOT NULL,
    days           INTEGER       NOT NULL,
    calendar_label VARCHAR       NOT NULL,
    fiscal_label   VARCHAR       NOT NULL,
    accn           VARCHAR       NOT NULL,
    form           VARCHAR,
    filed          DATE          NOT NULL,
    derived        BOOLEAN       NOT NULL,
    derivation     VARCHAR,
    UNIQUE (company, metric, calendar_label),
    CHECK (derived = (derivation IS NOT NULL))
)
"""


class CleanError(RuntimeError):
    """clean_quarterly cannot be built. Lists every problem found, not just the first."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = tuple(problems)
        super().__init__(
            f"clean_quarterly was not built; {len(self.problems)} problem(s):\n- "
            + "\n- ".join(self.problems)
        )


# ---------------------------------------------------------------- period labels


def nearest_month_end(d: date) -> date:
    """Round to the nearest month end, so a 52/53-week year ending 3 January counts as December."""
    this_month_end = (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    last_month_end = d.replace(day=1) - timedelta(days=1)
    return last_month_end if d - last_month_end <= this_month_end - d else this_month_end


def fiscal_label(period_end: date, fiscal_year_end_month: int) -> str:
    """Fiscal quarter from the period end. A fiscal year is named for the year it ends in."""
    end = nearest_month_end(period_end)
    months_into_year = (end.month - fiscal_year_end_month) % 12 or 12
    if months_into_year % 3:
        raise ValueError(
            f"period ending {period_end} is not a fiscal quarter end when the fiscal year "
            f"ends in month {fiscal_year_end_month}"
        )
    year = end.year + (end.month > fiscal_year_end_month)
    return str(Period("FY", year, months_into_year // 3))


def calendar_label(period_start: date, period_end: date) -> str:
    """The calendar quarter holding the middle of the period."""
    middle = period_start + (period_end - period_start) / 2
    return str(Period("CY", middle.year, (middle.month + 2) // 3))


def recent_labels(latest: str, n: int = WINDOW) -> list[str]:
    """The n consecutive quarters ending at `latest`, oldest first."""
    p = Period.parse(latest)
    last = p.year * 4 + p.quarter - 1
    return [str(Period(p.kind, i // 4, i % 4 + 1)) for i in range(last - n + 1, last + 1)]


# ---------------------------------------------------------------- raw facts


@dataclass(frozen=True)
class RawFact:
    tag: str
    start: date
    end: date
    value_text: str
    accn: str
    form: str | None
    filed: date
    frame: str | None

    @property
    def value(self) -> Decimal:
        return Decimal(self.value_text)

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def load_duration_facts(
    con: duckdb.DuckDBPyConnection, cik: int, tags: Iterable[str]
) -> dict[str, list[RawFact]]:
    """US-dollar facts that cover a span of time, by tag."""
    out: dict[str, list[RawFact]] = {t: [] for t in tags}
    rows = con.execute(
        """
        SELECT DISTINCT tag, period_start, period_end, val_text, accn, form, filed, frame
        FROM raw_facts
        WHERE cik = ? AND taxonomy = ? AND unit = ? AND period_start IS NOT NULL
          AND filed IS NOT NULL AND list_contains(?, tag)
        ORDER BY ALL
        """,
        [cik, TAXONOMY, UNIT, list(out)],
    ).fetchall()
    for r in rows:
        out[r[0]].append(RawFact(*r))
    return out


@dataclass(frozen=True)
class Reported:
    """Every report of one figure (same tag, start and end), oldest filing first."""

    facts: tuple[RawFact, ...]

    @classmethod
    def of(cls, facts: Iterable[RawFact]) -> Reported:
        return cls(tuple(sorted(facts, key=lambda f: (f.filed, f.accn))))

    @property
    def current(self) -> RawFact:
        """The last filed report, the same rule the SEC uses for frames."""
        return self.facts[-1]

    @property
    def ambiguous(self) -> bool:
        """Two different values were filed on the last filing day."""
        last_day = {f.value for f in self.facts if f.filed == self.current.filed}
        return len(last_day) > 1

    @property
    def earlier_values(self) -> list[RawFact]:
        return [f for f in self.facts if f.value != self.current.value]

    @property
    def changed_on(self) -> date | None:
        """The filing date on which the current value replaced a different one."""
        if not self.earlier_values:
            return None
        last_old = self.facts.index(self.earlier_values[-1])
        return self.facts[last_old + 1].filed

    def as_source(self) -> dict[str, Any]:
        f = self.current
        return {
            "tag": f.tag,
            "period_start": f.start.isoformat(),
            "period_end": f.end.isoformat(),
            "value": f.value_text,
            "accn": f.accn,
            "form": f.form,
            "filed": f.filed.isoformat(),
            "restated": bool(self.earlier_values),
            "earlier_values": [
                {"value": e.value_text, "accn": e.accn, "filed": e.filed.isoformat()}
                for e in self.earlier_values
            ],
        }


# ---------------------------------------------------------------- quarters for one tag


@dataclass(frozen=True)
class Quarter:
    tag: str
    value: Decimal
    value_text: str
    start: date
    end: date
    calendar_label: str
    fiscal_label: str
    accn: str
    form: str | None
    filed: date
    derivation: dict[str, Any] | None = None

    @property
    def derived(self) -> bool:
        return self.derivation is not None

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


@dataclass(frozen=True)
class TagHistory:
    """All usable quarters of one tag, the full years behind them, and problems by quarter."""

    quarters: dict[str, Quarter]
    full_years: dict[str, Reported]  # keyed by the fiscal label of the year's fourth quarter
    problems: tuple[tuple[str, str], ...]


def _fiscal_or_none(end: date, fye_month: int) -> str | None:
    try:
        return fiscal_label(end, fye_month)
    except ValueError:
        return None


def _within(days: int, bounds: tuple[int, int]) -> bool:
    return bounds[0] <= days <= bounds[1]


def _derive_q4(
    year: Reported, nine: Reported, fye_month: int
) -> tuple[Quarter | None, str, list[str]]:
    start = nine.current.end + timedelta(days=1)
    end = year.current.end
    label = calendar_label(start, end)
    problems = [
        f"two different {name} values filed on {r.current.filed} for the period "
        f"{r.current.start} to {r.current.end}: "
        + ", ".join(f"{f.value_text} ({f.accn})" for f in r.facts if f.filed == r.current.filed)
        for name, r in (("full-year", year), ("nine-month", nine))
        if r.ambiguous
    ]
    if problems:
        return None, label, problems
    with localcontext() as ctx:
        ctx.prec = 50
        value = year.current.value - nine.current.value
    # A restatement before the first annual report is already inside the annual figure. One made
    # after it must have moved both sides, or the whole change lands in the derived quarter.
    nine_changed = nine.changed_on is not None and nine.changed_on > year.facts[0].filed
    year_changed = year.changed_on is not None
    return (
        Quarter(
            tag=year.current.tag,
            value=value,
            value_text=f"{value:f}",
            start=start,
            end=end,
            calendar_label=label,
            fiscal_label=fiscal_label(end, fye_month),
            accn=year.current.accn,
            form=year.current.form,
            filed=year.current.filed,
            derivation={
                "method": "full_year_minus_nine_months",
                "full_year": year.as_source(),
                "nine_months": nine.as_source(),
                "mixed_vintage": nine_changed != year_changed,
            },
        ),
        label,
        [],
    )


def tag_history(facts: Iterable[RawFact], fye_month: int) -> TagHistory:
    """Reported quarters from the frame field, plus a derived fourth quarter where none exists."""
    facts = list(facts)
    quarters: dict[str, Quarter] = {}
    problems: list[tuple[str, str]] = []
    spans: dict[tuple[date, date], list[RawFact]] = defaultdict(list)
    for f in facts:
        spans[f.start, f.end].append(f)
    reported = {span: Reported.of(fs) for span, fs in spans.items()}

    framed: dict[str, list[RawFact]] = defaultdict(list)
    for f in facts:
        if f.frame and _QUARTER_FRAME.match(f.frame):
            framed[f.frame].append(f)
    for label, fs in framed.items():
        f = fs[0]
        if len(fs) > 1:
            problems.append(
                (
                    label,
                    f"duplicate quarter: {len(fs)} facts carry frame {label}: "
                    + ", ".join(f"{x.value_text} ({x.accn})" for x in fs),
                )
            )
        if (from_dates := calendar_label(f.start, f.end)) != label:
            problems.append(
                (label, f"frame {label} but {f.start} to {f.end} falls in {from_dates} ({f.accn})")
            )
        reports = reported[f.start, f.end]
        last = reports.current
        if reports.ambiguous:
            problems.append((label, f"two different values filed on {last.filed} for {label}"))
        elif last.value != f.value:
            problems.append(
                (
                    label,
                    f"frame {label} holds {f.value_text} ({f.accn}) but a later filing "
                    f"reports {last.value_text} ({last.accn}); the SEC should frame the last filed",
                )
            )
        fiscal = _fiscal_or_none(f.end, fye_month)
        if fiscal is None:
            problems.append(
                (label, f"period end {f.end} is not a fiscal quarter end for month {fye_month}")
            )
            continue
        quarters[label] = Quarter(
            f.tag, f.value, f.value_text, f.start, f.end, label, fiscal, f.accn, f.form, f.filed
        )

    years: dict[str, list[Reported]] = defaultdict(list)
    nines: dict[date, list[Reported]] = defaultdict(list)
    for (start, end), r in reported.items():
        fiscal = _fiscal_or_none(end, fye_month)
        if fiscal is None:
            continue
        if _within(r.current.days, YEAR_DAYS) and fiscal.endswith("Q4"):
            years[fiscal].append(r)
        elif _within(r.current.days, NINE_MONTH_DAYS) and fiscal.endswith("Q3"):
            nines[start].append(r)

    full_years: dict[str, Reported] = {}
    for fiscal, candidates in years.items():
        # A year and its nine months must start on the same day, or the subtraction is not a quarter
        pairs = [(y, n) for y in candidates for n in nines.get(y.current.start, [])]
        if len(candidates) == 1:
            full_years[fiscal] = candidates[0]
        elif len({id(y) for y, _ in pairs}) == 1:
            full_years[fiscal] = pairs[0][0]
        reported_already = any(q.fiscal_label == fiscal for q in quarters.values())
        if reported_already or not pairs:
            continue
        if len(pairs) > 1:
            label = calendar_label(pairs[0][1].current.end, pairs[0][0].current.end)
            spans_text = ", ".join(
                f"{y.current.start} to {y.current.end} less nine months to {n.current.end}"
                for y, n in pairs
            )
            problems.append((label, f"more than one way to derive {fiscal}: {spans_text}"))
            continue
        quarter, label, found = _derive_q4(*pairs[0], fye_month)
        problems += [(label, p) for p in found]
        if label in quarters:
            problems.append((label, f"derived {fiscal} lands on a quarter already reported"))
        elif quarter:
            quarters[label] = quarter
    return TagHistory(quarters, full_years, tuple(problems))


# ---------------------------------------------------------------- build


def validate_companies(companies: Mapping[str, Mapping[str, Any]]) -> list[str]:
    problems = []
    if not companies:
        problems.append("no companies configured")
    for ticker, c in companies.items():
        cik, month, tags = c.get("cik"), c.get("fiscal_year_end_month"), c.get("tags")
        if type(cik) is not int:
            problems.append(f"{ticker}: cik is not set")
        if type(month) is not int or not 1 <= month <= 12:
            problems.append(f"{ticker}: fiscal_year_end_month must be 1 to 12, got {month!r}")
        if not isinstance(tags, Mapping) or set(tags) != set(METRICS):
            problems.append(
                f"{ticker}: tags must list exactly {', '.join(METRICS)}; "
                "use an empty list for a line the company does not report"
            )
        elif any(not isinstance(t, list | tuple) or len(set(t)) != len(t) for t in tags.values()):
            problems.append(f"{ticker}: each metric needs a list of distinct tags")
    return problems


def annual_end_months(facts: Iterable[RawFact]) -> Counter[int]:
    """Months in which the periods reported in annual filings end: evidence for the year end."""
    return Counter(
        nearest_month_end(f.end).month
        for f in facts
        if (f.form or "").startswith("10-K") and _within(f.days, YEAR_DAYS)
    )


def _choose_tag(
    histories: dict[str, TagHistory], order: Iterable[str], window: list[str]
) -> tuple[str, list[str], list[str]]:
    """First tag in order that covers the window, else the one covering most of it.

    Also returns the quarters it lacks, and the other tags that could have filled them.
    """
    order = list(order)
    covered = {t: [w for w in window if w in histories[t].quarters] for t in order}
    tag = max(order, key=lambda t: (len(covered[t]), -order.index(t)))
    missing = [w for w in window if w not in covered[tag]]
    fillers = [t for t in order if t != tag and set(covered[t]) & set(missing)]
    return tag, missing, fillers


@dataclass(frozen=True)
class BuiltMetric:
    """What was built for one company and metric, for the build log."""

    company: str
    metric: str
    tag: str | None
    reported: int
    derived: int
    first: str | None
    last: str | None


def _build_company(
    con: duckdb.DuckDBPyConnection, ticker: str, c: Mapping[str, Any]
) -> tuple[list[tuple], list[BuiltMetric], list[str]]:
    month = c["fiscal_year_end_month"]
    all_tags = list(dict.fromkeys(t for tags in c["tags"].values() for t in tags))
    facts = load_duration_facts(con, c["cik"], all_tags)
    ends = annual_end_months(f for fs in facts.values() for f in fs)
    if ends and ends.most_common(1)[0][0] != month:
        return (
            [],
            [],
            [
                f"{ticker}: fiscal_year_end_month is {month} but annual filings report years "
                f"ending in month {ends.most_common(1)[0][0]}"
            ],
        )
    histories = {t: tag_history(fs, month) for t, fs in facts.items()}
    labels = [w for h in histories.values() for w in h.quarters]
    if not labels:
        return [], [], [f"{ticker}: no quarterly facts in raw_facts for any configured tag"]
    window = recent_labels(max(labels))

    rows, built, problems = [], [], []
    for metric, order in c["tags"].items():
        if not order:
            built.append(BuiltMetric(ticker, metric, None, 0, 0, None, None))
            continue
        tag, missing, fillers = _choose_tag(histories, order, window)
        if fillers:
            problems.append(
                f"{ticker} {metric}: tags would be mixed. {tag} lacks {', '.join(missing)}, "
                f"which {', '.join(fillers)} could fill. Choose one tag (D7)"
            )
        h = histories[tag]
        problems += [f"{ticker} {metric} {w}: {tag}: {p}" for w, p in h.problems if w in window]
        chosen = [h.quarters[w] for w in window if w in h.quarters]
        if not chosen:
            problems.append(
                f"{ticker} {metric}: no configured tag ({', '.join(order)}) has a quarter in "
                f"{window[0]} to {window[-1]}. If the line does not exist, configure an empty list"
            )
            continue
        for q in chosen:
            rows.append(
                (
                    ticker, c["cik"], metric, q.tag, UNIT, f"{q.value:f}", q.value_text,
                    q.start, q.end, q.days, q.calendar_label, q.fiscal_label,
                    q.accn, q.form, q.filed, q.derived,
                    json.dumps(q.derivation, sort_keys=True) if q.derived else None,
                )
            )  # fmt: skip
        n_derived = sum(q.derived for q in chosen)
        built.append(
            BuiltMetric(
                ticker, metric, tag, len(chosen) - n_derived, n_derived,
                chosen[0].calendar_label, chosen[-1].calendar_label,
            )
        )  # fmt: skip
    return rows, built, problems


def build_clean_quarterly(
    con: duckdb.DuckDBPyConnection, companies: Mapping[str, Mapping[str, Any]]
) -> list[BuiltMetric]:
    """Rebuild clean_quarterly from raw_facts. Raises CleanError and writes nothing on a problem.

    `companies` maps ticker to {cik, fiscal_year_end_month, tags: {metric: [ordered tags]}}.
    Use checks.build_and_check, which also runs the data checks, outside tests.
    """
    problems = validate_companies(companies)
    if problems:
        raise CleanError(problems)
    rows: list[tuple] = []
    built: list[BuiltMetric] = []
    for ticker, c in companies.items():
        r, b, p = _build_company(con, ticker, c)
        rows += r
        built += b
        problems += p
    if problems:
        raise CleanError(problems)
    con.execute(CLEAN_QUARTERLY_DDL)
    con.executemany(
        f"INSERT INTO clean_quarterly VALUES ({', '.join('?' * 17)})",
        sorted(rows, key=lambda r: (r[0], r[2], r[7])),
    )
    return built


# ---------------------------------------------------------------- tag profile


@dataclass(frozen=True)
class TagProfile:
    """What one candidate tag offers for one company. Evidence for the owner's tag map."""

    company: str
    metric: str
    tag: str
    facts: int
    reported_quarters: int
    derived_quarters: int
    first: str | None
    last: str | None
    window_reported: int
    window_derived: int
    window_missing: tuple[str, ...]
    latest_value: str | None
    problems: tuple[str, ...]


def profile_tags(
    con: duckdb.DuckDBPyConnection,
    companies: Mapping[str, Mapping[str, Any]],
    candidates: Mapping[str, Iterable[str]],
) -> list[TagProfile]:
    """Which candidate standard tags exist per company, and how well each covers the window.

    `companies` needs only cik and fiscal_year_end_month. `candidates` maps metric to tags.
    """
    out = []
    for ticker, c in companies.items():
        tags = list(dict.fromkeys(t for ts in candidates.values() for t in ts))
        facts = load_duration_facts(con, c["cik"], tags)
        histories = {t: tag_history(fs, c["fiscal_year_end_month"]) for t, fs in facts.items()}
        labels = [w for h in histories.values() for w in h.quarters]
        window = recent_labels(max(labels)) if labels else []
        for metric, metric_tags in candidates.items():
            for tag in metric_tags:
                qs = histories[tag].quarters
                in_window = [qs[w] for w in window if w in qs]
                out.append(
                    TagProfile(
                        company=ticker,
                        metric=metric,
                        tag=tag,
                        facts=len(facts[tag]),
                        reported_quarters=sum(not q.derived for q in qs.values()),
                        derived_quarters=sum(q.derived for q in qs.values()),
                        first=min(qs, default=None),
                        last=max(qs, default=None),
                        window_reported=sum(not q.derived for q in in_window),
                        window_derived=sum(q.derived for q in in_window),
                        window_missing=tuple(w for w in window if w not in qs),
                        latest_value=qs[max(qs)].value_text if qs else None,
                        problems=tuple(
                            f"{w}: {p}" for w, p in histories[tag].problems if w in window
                        ),
                    )
                )
    return out


def format_profile(profiles: Iterable[TagProfile]) -> str:
    """A plain table, one line per company, metric and candidate tag."""
    lines = [
        "company metric               tag | last 8 quarters: reported + needs deriving | "
        "all quarters | range | latest value"
    ]
    for p in profiles:
        head = f"{p.company:<7} {p.metric:<20} {p.tag}"
        if not p.first:
            why = f"{p.facts} facts, no usable quarter" if p.facts else "tag not used"
            lines.append(f"{head} | {why}")
            continue
        lines.append(
            f"{head} | {p.window_reported} + {p.window_derived} of {WINDOW}"
            f" | {p.reported_quarters + p.derived_quarters} | {p.first} to {p.last}"
            f" | {p.latest_value}"
        )
        if p.window_missing:
            lines.append(f"        missing: {', '.join(p.window_missing)}")
        lines += [f"        problem: {x}" for x in p.problems]
    return "\n".join(lines)
