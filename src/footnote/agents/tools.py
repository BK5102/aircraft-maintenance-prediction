"""The tools each contestant gets (D18, rule 6), and the dispatcher behind them.

A bad call from the model comes back as {"error": ...} for it to read. An exception means our
own sandbox or table is broken, and it must stop the run rather than be scored as an answer.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from footnote.agents.harness import COMPARABILITY_TOOL, ToolSet
from footnote.agents.sandbox import ACCESSION, CLEAN_COLUMNS, TABLE, AgentDB, jsonable, run_sql
from footnote.schema import AGENT_CONTESTANTS, COMPANIES, METRICS, Period, SchemaError

ComparabilityLookup = Callable[[str], dict[str, Any]]

_LABEL_COLUMN = {"CY": "calendar_label", "FY": "fiscal_label"}
_COMPANY = {"type": "string", "enum": list(COMPANIES), "description": "Ticker."}


def _schema(name: str, description: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


RUN_SQL = _schema(
    "run_sql",
    f"Run one read-only DuckDB SELECT or WITH query on the table {TABLE}, which has one row per "
    "company, metric and quarter. Columns: "
    + ", ".join(f"{c} {t}" for c, t in CLEAN_COLUMNS.items())
    + ". accn is the SEC accession number of the filing that gives the value. calendar_label "
    "looks like CY2026Q2 and fiscal_label like FY2026Q4. derived is true when the quarter was "
    "computed as full year minus nine months, and derivation then names the source filings. "
    "Returns columns, rows and truncated. Common aggregate, window, number, text and date "
    "functions work; table functions, files, DESCRIBE and SHOW do not. Output is capped, so "
    "select only the columns you need.",
    {"sql": {"type": "string", "description": "One SELECT or WITH statement."}},
)
GET_FACT = _schema(
    "get_fact",
    "Get one reported quarterly figure. Returns the value, its unit, the SEC accession number to "
    "cite, the calendar and fiscal labels of the quarter, the us-gaap tag, and derived. When "
    "derived is true the quarter was computed as full year minus nine months: accession is the "
    "annual filing and derived_from lists every source filing.",
    {
        "company": _COMPANY,
        "metric": {"type": "string", "enum": list(METRICS)},
        "period": {
            "type": "string",
            "description": "A calendar quarter such as CY2026Q2, or a quarter of the company's "
            "own fiscal year such as FY2026Q4.",
        },
    },
)
GET_COMPARABILITY = _schema(
    COMPARABILITY_TOOL,
    "Get one company's disclosures on how it defines, presents and times its reported metrics, "
    "each with a filing citation.",
    {"company": _COMPANY},
)


def _choice(value: str, allowed: tuple[str, ...], what: str) -> str:
    """Match without regard to case: the API does not promise an enum value's capitals."""
    for option in allowed:
        if value.strip().lower() == option.lower():
            return option
    raise SchemaError(f"unknown {what} {value[:80]!r}; expected one of {', '.join(allowed)}")


def get_fact(db: AgentDB, company: str, metric: str, period: str) -> dict[str, Any]:
    """One figure with its citation.

    A derived fourth quarter is the annual figure minus nine months, so no single filing states
    it. `accession` is then the 10-K that gives the annual figure, and `derived_from` lists every
    source, the 10-K first. The scorer accepts any of them.
    """
    company, metric = _choice(company, COMPANIES, "company"), _choice(metric, METRICS, "metric")
    label = Period.parse(period.strip().upper())
    rows = db.con.execute(
        "SELECT value, unit, accn, calendar_label, fiscal_label, tag, derived, derivation "
        f"FROM {TABLE} WHERE company = ? AND metric = ? AND {_LABEL_COLUMN[label.kind]} = ?",
        [company, metric, str(label)],
    ).fetchall()
    if not rows:
        have = db.con.execute(
            f"SELECT calendar_label, fiscal_label FROM {TABLE} "
            "WHERE company = ? AND metric = ? ORDER BY period_end",
            [company, metric],
        ).fetchall()
        return {
            "error": f"no {metric} for {company} in {label}",
            "available_periods": [f"{cy} = {fy}" for cy, fy in have],
        }
    value, unit, accn, calendar, fiscal, tag, derived, derivation = rows[0]
    out = {
        "company": company,
        "metric": metric,
        "value": jsonable(value),
        "unit": unit,
        "accession": accn,
        "calendar_label": calendar,
        "fiscal_label": fiscal,
        "tag": tag,
        "derived": derived,
    }
    if derived:
        out["derived_from"] = list(dict.fromkeys([accn, *ACCESSION.findall(derivation)]))
    return out


def toolset(
    contestant: str, db: AgentDB, comparability: ComparabilityLookup | None = None
) -> ToolSet:
    """The contestant's tools. footnote needs the table lookup; the baseline must not get it."""
    if contestant not in AGENT_CONTESTANTS:
        raise ValueError(f"unknown contestant {contestant!r}; expected one of {AGENT_CONTESTANTS}")
    if (comparability is not None) != (contestant == "footnote"):
        raise ValueError("pass the comparability lookup to footnote, and only to footnote")

    schemas = [RUN_SQL, GET_FACT]
    handlers: dict[str, Callable[..., dict[str, Any]]] = {
        "run_sql": lambda sql: run_sql(db, sql),
        "get_fact": lambda **args: get_fact(db, **args),
    }
    if comparability is not None:
        schemas.append(GET_COMPARABILITY)
        handlers[COMPARABILITY_TOOL] = lambda company: comparability(
            _choice(company, COMPANIES, "company")
        )
    required = {s["name"]: s["input_schema"]["required"] for s in schemas}

    def call_tool(name: str, args: Any) -> dict[str, Any]:
        if not isinstance(name, str) or name not in handlers:
            return {"error": f"unknown tool; the tools are {', '.join(handlers)}"}
        want = required[name]
        if not isinstance(args, dict) or set(args) != set(want):
            return {"error": f"{name} takes exactly these arguments: {', '.join(want)}"}
        if bad := [k for k in want if not isinstance(args[k], str)]:
            return {"error": f"{name}: {', '.join(bad)} must be text"}
        try:
            return handlers[name](**args)
        except SchemaError as e:
            return {"error": str(e)}

    return ToolSet(schemas=tuple(schemas), call=call_tool)
