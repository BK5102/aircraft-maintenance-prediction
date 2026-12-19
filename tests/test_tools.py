"""The agents' tools. Synthetic data with invented values."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import duckdb
import pytest

from footnote.agents.harness import check_fair_tools
from footnote.agents.sandbox import CLEAN_COLUMNS, SandboxError, build_agent_db, open_agent_db
from footnote.agents.tools import toolset
from footnote.clean import build_clean_quarterly
from footnote.schema import METRICS, Fact
from footnote.scoring.value import check_fact

Q10, K10 = "0000000001-25-000001", "0000000001-25-000002"
ROWS = f"""
('AFRM', 1, 'revenue', 'SyntheticTag', 'USD', 100, '100', '2025-01-01', '2025-03-31', 90,
 'CY2025Q1', 'FY2025Q3', '{Q10}', '10-Q', '2025-05-01', false, NULL),
('AFRM', 1, 'revenue', 'SyntheticTag', 'USD', 130.5, '130.5', '2025-04-01', '2025-06-30', 91,
 'CY2025Q2', 'FY2025Q4', '{K10}', '10-K', '2025-08-01', true,
 '{{"full_year": {{"accn": "{K10}"}}, "nine_months": {{"accn": "{Q10}"}}}}')
"""


def lookup(company: str) -> dict:
    return {"company": company, "fields": {"synthetic": True}}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    d = tmp_path_factory.mktemp("tools")
    with duckdb.connect(str(d / "s.duckdb")) as con:
        columns = ", ".join(f"{c} {t}" for c, t in CLEAN_COLUMNS.items())
        con.execute(f"CREATE TABLE clean_quarterly ({columns})")
        con.execute(f"INSERT INTO clean_quarterly VALUES {ROWS}")
    build_agent_db(d / "s.duckdb", d / "agent.duckdb")
    with open_agent_db(d / "agent.duckdb") as db:
        yield db


@pytest.fixture(scope="module")
def footnote(db):
    return toolset("footnote", db, lookup)


def fact(tools, period, company="AFRM", metric="revenue"):
    return tools.call("get_fact", {"company": company, "metric": metric, "period": period})


def test_get_fact_takes_either_label_and_returns_both(footnote):
    out = fact(footnote, "CY2025Q1")
    assert out == fact(footnote, "FY2025Q3") == fact(footnote, " cy2025q1 ", "afrm", "Revenue")
    assert out == {
        "company": "AFRM",
        "metric": "revenue",
        "value": 100,
        "unit": "USD",
        "accession": Q10,
        "calendar_label": "CY2025Q1",
        "fiscal_label": "FY2025Q3",
        "tag": "SyntheticTag",
        "derived": False,
    }


def test_a_derived_quarter_cites_the_10k_and_lists_every_source(footnote):
    out = fact(footnote, "FY2025Q4")
    assert out["derived"] is True and out["value"] == 130.5
    assert out["accession"] == K10
    assert out["derived_from"] == [K10, Q10]


def test_a_missing_quarter_says_what_exists(footnote):
    out = fact(footnote, "CY2019Q1")
    assert "no revenue for AFRM" in out["error"]
    assert out["available_periods"] == ["CY2025Q1 = FY2025Q3", "CY2025Q2 = FY2025Q4"]
    assert fact(footnote, "CY2025Q1", "SOFI")["available_periods"] == []


@pytest.mark.parametrize(
    "name, args",
    [
        ("get_fact", {"company": "AFRM"}),
        ("get_fact", {"company": "AFRM", "metric": "revenue", "period": "Q1 2025"}),
        ("get_fact", {"company": "AFRM", "metric": "gmv", "period": "CY2025Q1"}),
        ("get_fact", {"company": "x' OR 1=1 --", "metric": "revenue", "period": "CY2025Q1"}),
        ("get_fact", {"company": 1, "metric": None, "period": []}),
        ("get_fact", {"company": "AFRM", "metric": "revenue", "period": "CY2025Q1", "db": "x"}),
        ("run_sql", {}),
        ("run_sql", {"sql": 3}),
        ("run_sql", None),
        ("run_sql", "SELECT 1"),
        ("run_sql", {"sql": "SELECT * FROM read_text('x')"}),
        ("get_comparability", {"company": "AAPL"}),
        ("shell", {"cmd": "dir"}),
        (None, {}),
        (["run_sql"], {}),
    ],
)
def test_bad_model_input_is_an_error_to_read_never_an_exception(footnote, name, args):
    out = footnote.call(name, args)
    assert out["error"]
    json.dumps(out)


def test_a_broken_table_or_sandbox_stops_the_run(db, monkeypatch):
    """A missing table entry must not be scored as an answer the agent gave unaided."""

    def broken(company):
        raise KeyError(company)

    with pytest.raises(KeyError):
        toolset("footnote", db, broken).call("get_comparability", {"company": "SOFI"})

    def dead(sql):
        raise SandboxError("synthetic")

    monkeypatch.setattr(db, "query", dead)
    with pytest.raises(SandboxError):
        toolset("baseline", db).call("run_sql", {"sql": "SELECT 1"})


def test_the_contestants_differ_by_exactly_one_tool(db, footnote):
    baseline = toolset("baseline", db)
    check_fair_tools({"baseline": baseline, "footnote": footnote})
    assert list(footnote.schemas[: len(baseline.schemas)]) == list(baseline.schemas)
    assert footnote.names() - baseline.names() == {"get_comparability"}
    assert "comparab" not in json.dumps(baseline.schemas).lower()
    reply = baseline.call("get_comparability", {"company": "SOFI"})
    assert "comparab" not in json.dumps(reply)
    assert footnote.call("get_comparability", {"company": "sofi"}) == lookup("SOFI")


def test_the_baseline_cannot_be_handed_the_table(db):
    for args in (("baseline", db, lookup), ("footnote", db), ("table_rule", db)):
        with pytest.raises(ValueError):
            toolset(*args)


def test_schemas_fit_strict_mode(footnote):
    """Limits from the Claude API structured outputs schema rules, checked 2026-12-18."""
    for s in footnote.schemas:
        assert s["strict"] is True
        schema = s["input_schema"]
        assert schema["additionalProperties"] is False
        assert schema["required"] == list(schema["properties"])
        for p in schema["properties"].values():
            assert set(p) <= {"type", "enum", "description"}


def test_every_citation_from_the_real_pipeline_is_one_the_scorer_accepts(tmp_path):
    """Synthetic filings through clean.py, the copy, get_fact, and back into the scorer."""
    spec = importlib.util.spec_from_file_location(
        "clean_synthetic", Path(__file__).parent / "fixtures" / "clean_synthetic.py"
    )
    synthetic = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(synthetic)
    filer = synthetic.standard_filer(fye_month=6)
    full = synthetic.database(filer)
    build_clean_quarterly(full, {"AFRM": synthetic.company(filer.cik, 6)})
    full.execute(f"ATTACH '{(tmp_path / 's.duckdb').as_posix()}' AS s")
    full.execute("CREATE TABLE s.clean_quarterly AS SELECT * FROM clean_quarterly")
    full.execute("DETACH s")
    build_agent_db(tmp_path / "s.duckdb", tmp_path / "agent.duckdb")

    with open_agent_db(tmp_path / "agent.duckdb") as db:
        tools = toolset("baseline", db)
        labels = tools.call("run_sql", {"sql": "SELECT fiscal_label, derived FROM clean_quarterly"})
        assert {derived for _, derived in labels["rows"]} == {True, False}
        for label, derived in labels["rows"]:
            for metric in METRICS:
                out = fact(tools, label, metric=metric)
                citations = out.get("derived_from", [out["accession"]])
                assert len(citations) == (2 if derived else 1) and citations[0] == out["accession"]
                for accession in citations:
                    cited = Fact("f1", "AFRM", metric, label, out["value"], accession)
                    assert check_fact(cited, full) is None
