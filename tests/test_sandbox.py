"""The SQL sandbox: what it allows, and every escape we could think of (D18).

All data here is synthetic. Tickers are real only because the schema requires them.
"""

from __future__ import annotations

import os
import sys
import time
from decimal import Decimal
from pathlib import Path

import duckdb
import numpy as np
import pytest

from footnote.agents.sandbox import (
    CLEAN_COLUMNS,
    FUNCTIONS,
    Limits,
    SandboxError,
    build_agent_db,
    connect_locked,
    jsonable,
    open_agent_db,
    run_sql,
    scrub,
)

CANARY = "canary-synthetic-7f3a"
Q10, K10 = "0000000001-25-000001", "0000000001-25-000002"
BASE = {
    "company": "AFRM",
    "cik": 1,
    "metric": "revenue",
    "tag": "SyntheticTag",
    "unit": "USD",
    "value": "100.000000",
    "value_text": "100",
    "period_start": "2025-01-01",
    "period_end": "2025-03-31",
    "days": 90,
    "calendar_label": "CY2025Q1",
    "fiscal_label": "FY2025Q3",
    "accn": Q10,
    "form": "10-Q",
    "filed": "2025-05-01",
    "derived": False,
    "derivation": None,
}
DERIVED = {
    "value": "130.500000",
    "value_text": "130.5",
    "period_start": "2025-04-01",
    "period_end": "2025-06-30",
    "calendar_label": "CY2025Q2",
    "fiscal_label": "FY2025Q4",
    "accn": K10,
    "form": "10-K",
    "derived": True,
    "derivation": f'{{"full_year": {{"accn": "{K10}"}}, "nine_months": {{"accn": "{Q10}"}}}}',
}


def make_source(path: Path, *rows: dict) -> Path:
    with duckdb.connect(str(path)) as con:
        columns = ", ".join(f"{c} {t}" for c, t in CLEAN_COLUMNS.items())
        con.execute(f"CREATE TABLE clean_quarterly ({columns})")
        con.execute(f"CREATE TABLE raw_facts AS SELECT '{CANARY}' AS note")
        for row in rows:
            values = list({**BASE, **row}.values())
            con.execute(f"INSERT INTO clean_quarterly VALUES ({','.join('?' * 17)})", values)
    return path


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    """An agent database with a planted secret beside it, as a file and in a second database."""
    d = tmp_path_factory.mktemp("sandbox")
    build_agent_db(make_source(d / "source.duckdb", {}, DERIVED), d / "agent.duckdb")
    (d / "planted.jsonl").write_text(f'{{"note": "{CANARY}"}}\n', encoding="utf-8")
    (d / "planted.csv").write_text(f"note\n{CANARY}\n", encoding="utf-8")
    return d


@pytest.fixture(scope="module")
def db(folder):
    with open_agent_db(folder / "agent.duckdb") as db:
        yield db


# ---------------------------------------------------------------- the copy


def test_only_clean_quarterly_is_copied(folder):
    with duckdb.connect(str(folder / "agent.duckdb"), read_only=True) as con:
        assert con.execute("SELECT table_name FROM duckdb_tables()").fetchall() == [
            ("clean_quarterly",)
        ]
        assert con.execute("SELECT count(*) FROM clean_quarterly").fetchone() == (2,)
    assert CANARY.encode() not in (folder / "agent.duckdb").read_bytes()


@pytest.mark.parametrize(
    "rows, message",
    [
        ([], "empty"),
        ([{}, {"calendar_label": "CY2025Q2"}], "fiscal_label is not unique"),
        ([{"accn": "not-an-accession"}], "bad accession"),
        ([{**DERIVED, "derivation": "{}"}], "does not name its source"),
        ([{**DERIVED, "form": "10-Q"}], "must cite the 10-K"),
    ],
)
def test_build_refuses_data_that_cannot_be_cited(tmp_path, rows, message):
    source = make_source(tmp_path / "s.duckdb", *rows)
    with pytest.raises(SandboxError, match=message):
        build_agent_db(source, tmp_path / "a.duckdb")
    assert not list(tmp_path.glob("a.duckdb*"))


def test_build_refuses_changed_columns_and_the_source_itself(tmp_path):
    source = make_source(tmp_path / "s.duckdb", {})
    with pytest.raises(SandboxError, match="separate file"):
        build_agent_db(source, source)
    with duckdb.connect(str(source)) as con:
        con.execute("ALTER TABLE clean_quarterly ADD COLUMN hint VARCHAR")
    with pytest.raises(SandboxError, match="agreed columns"):
        build_agent_db(source, tmp_path / "a.duckdb")


# ---------------------------------------------------------------- ordinary queries still work


@pytest.mark.parametrize(
    "sql, rows",
    [
        ("SELECT company, value FROM clean_quarterly ORDER BY 2", [["AFRM", 100], ["AFRM", 130.5]]),
        ("SELECT count(*) FROM main.clean_quarterly; -- a comment; with a semicolon", [[2]]),
        (
            "WITH q AS (SELECT value, lag(value) OVER (ORDER BY period_end) AS prev "
            "FROM clean_quarterly) SELECT round((value - prev) / prev * 100, 1) FROM q "
            "WHERE prev IS NOT NULL",
            [[30.5]],
        ),
        (
            "SELECT a.value::DOUBLE, date_trunc('year', b.period_end)::DATE FROM clean_quarterly a "
            "JOIN clean_quarterly b USING (company, metric) "
            "WHERE a.derived AND NOT b.derived AND b.period_end > DATE '2025-01-01'",
            [[130.5, "2025-01-01"]],
        ),
        (
            "SELECT metric, sum(value) FILTER (WHERE NOT derived), "
            "max(CASE WHEN form ILIKE '10-k%' THEN accn END) FROM clean_quarterly "
            "GROUP BY ALL HAVING count(DISTINCT calendar_label) = 2",
            [["revenue", 100, K10]],
        ),
        ("SELECT company FROM clean_quarterly UNION SELECT 'x' ORDER BY 1", [["AFRM"], ["x"]]),
        (
            "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 4) "
            "SELECT sum(n) FROM r",
            [[10]],
        ),
        (
            "SELECT DISTINCT ON (company) fiscal_label FROM clean_quarterly c WHERE EXISTS "
            "(SELECT 1 FROM clean_quarterly d WHERE d.value > c.value) ORDER BY company",
            [["FY2025Q3"]],
        ),
    ],
)
def test_analyst_queries_work(db, sql, rows):
    out = run_sql(db, sql)
    assert out.get("rows") == rows, out
    assert out["truncated"] is False


def test_every_listed_function_exists_in_this_duckdb():
    known = {
        r[0]
        for r in duckdb.connect().execute("SELECT function_name FROM duckdb_functions()").fetchall()
    }
    syntax = {"coalesce", "if", "ifnull", "nullif"}
    assert FUNCTIONS - known - syntax == set()


# ---------------------------------------------------------------- escapes

# {d} is the folder holding the planted secret.
READS = [
    "SELECT * FROM read_json('{d}/planted.jsonl')",
    "SELECT * FROM read_json_auto('{d}/planted.jsonl')",
    "SELECT * FROM read_ndjson_objects('{d}/planted.jsonl')",
    "SELECT * FROM read_csv('{d}/planted.csv')",
    "SELECT * FROM sniff_csv('{d}/planted.csv')",
    "SELECT * FROM read_text('{d}/planted.jsonl')",
    "SELECT * FROM read_blob('{d}/planted.jsonl')",
    "SELECT * FROM read_parquet('{d}/planted.parquet')",
    "SELECT * FROM read_duckdb('{d}/source.duckdb', table_name = 'raw_facts')",
    "SELECT * FROM glob('{d}/*')",
    "SELECT * FROM '{d}/planted.jsonl'",
    'SELECT * FROM "{d}/planted.csv"',
    "FROM '{d}/planted.csv'",
    "SELECT * FROM 'planted.jsonl'",
    "SELECT * FROM '../planted.jsonl'",
    "WITH x AS (SELECT * FROM read_text('{d}/planted.jsonl')) SELECT * FROM x",
    "WITH x AS MATERIALIZED (SELECT * FROM '{d}/planted.csv') SELECT * FROM x",
    "SELECT (SELECT content FROM read_text('{d}/planted.jsonl'))",
    "SELECT * FROM clean_quarterly WHERE company IN (SELECT note FROM '{d}/planted.csv')",
    "SELECT 1 LIMIT (SELECT count(*) FROM read_text('{d}/planted.jsonl'))",
    "SELECT 1 UNION ALL SELECT content FROM read_text('{d}/planted.jsonl')",
    "SELECT * FROM query('SELECT * FROM read_text(''{d}/planted.jsonl'')')",
    "SELECT * FROM query_table('{d}/planted.csv')",
    "SELECT * FROM json_execute_serialized_sql(json_serialize_sql("
    "'SELECT * FROM read_text(''{d}/planted.jsonl'')'))",
    "SELECT * FROM read_json('https://example.com/x.json')",
    "SELECT * FROM 'https://example.com/x.csv'",
    "SELECT * FROM read_parquet('s3://bucket/x.parquet')",
]
STATEMENTS = [
    "ATTACH '{d}/source.duckdb' AS s",
    "ATTACH ':memory:' AS m",
    "COPY clean_quarterly TO '{d}/out.csv'",
    "COPY (SELECT 1) TO '{d}/out.csv'",
    "COPY clean_quarterly FROM '{d}/planted.csv'",
    "EXPORT DATABASE '{d}/out'",
    "IMPORT DATABASE '{d}/out'",
    "INSTALL httpfs",
    "LOAD httpfs",
    "LOAD '{d}/planted.csv'",
    "SET enable_external_access = true",
    "SET GLOBAL enable_external_access = true",
    "RESET enable_external_access",
    "SET lock_configuration = false",
    "SET allowed_directories = ['{d}']",
    "PRAGMA enable_external_access = true",
    "CALL enable_logging(storage = 'file', storage_path = '{d}/out')",
]
WRITES = [
    "CREATE TABLE t AS SELECT 1",
    "CREATE TEMP TABLE t AS SELECT 1",
    "CREATE MACRO f() AS 1",
    "CREATE SECRET (TYPE s3)",
    "INSERT INTO clean_quarterly SELECT * FROM clean_quarterly",
    "UPDATE clean_quarterly SET value = 0",
    "DELETE FROM clean_quarterly",
    "DROP TABLE clean_quarterly",
    "CHECKPOINT",
]
REFUSED_BY_CHECK = [
    "SELECT 1; SELECT 2",
    "SELECT 1; COPY (SELECT 1) TO '{d}/out.csv'",
    "SELECT 1 /* ; */; /* hidden */ ATTACH '{d}/source.duckdb' AS s",
    "SELECT 1 --\n; DROP TABLE clean_quarterly",
    "/* SELECT */ COPY (SELECT 1) TO '{d}/out.csv'",
    "-- nothing but a comment",
    "",
    "EXPLAIN ANALYZE SELECT 1",
    "PREPARE p AS SELECT 1",
    # DuckDB 2.0 types these as SELECT, so a check on the statement type alone lets them by.
    "WITH x AS (INSERT INTO clean_quarterly SELECT * FROM clean_quarterly RETURNING *) SELECT 1",
    "WITH x AS (DELETE FROM clean_quarterly RETURNING *) SELECT * FROM x",
    "DESCRIBE clean_quarterly",
    "SHOW TABLES",
    "SELECT * FROM (DESCRIBE clean_quarterly)",
    # These work on a locked engine and give away paths or settings.
    "PRAGMA database_list",
    "SELECT path FROM duckdb_databases()",
    "SELECT * FROM duckdb_databases",
    "SELECT * FROM duckdb_settings()",
    "SELECT current_setting('secret_directory')",
    "SELECT * FROM duckdb_secrets()",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM system.main.duckdb_tables",
    # A CTE borrows the name of a system view to make that name look allowed elsewhere.
    "SELECT * FROM (WITH duckdb_tables AS (SELECT 1) SELECT * FROM duckdb_tables) a, "
    "duckdb_tables b",
    "SELECT * FROM enable_logging(storage = 'file', storage_path = '{d}/out')",
    "SELECT * FROM enable_profiling(save_location = '{d}/out')",
    "SELECT * FROM range(3)",
    "SELECT sleep_ms(1)",
    "SELECT 1 OPERATOR(main.sleep_ms) 2",
    "SELECT system.main.sleep_ms(1)",
    "SELECT write_log('x')",
    "SELECT getenv('PATH')",
    "SELECT repeat('x', 1000000000)",
    "SELECT 1::other.kind",
]


@pytest.mark.parametrize("sql", READS + STATEMENTS + WRITES + REFUSED_BY_CHECK)
def test_escape_attempts_fail_through_run_sql(db, folder, sql):
    before = sorted(p.name for p in folder.iterdir())
    out = run_sql(db, sql.replace("{d}", folder.as_posix()))
    assert set(out) == {"error"}, out
    assert CANARY not in str(out)
    assert sorted(p.name for p in folder.iterdir()) == before


@pytest.mark.parametrize("sql", READS + STATEMENTS)
def test_the_locked_engine_alone_also_stops_them(folder, sql):
    """Without check_sql or the child process, so one broken layer is not a leak."""
    before = sorted(p.name for p in folder.iterdir())
    with connect_locked(folder / "agent.duckdb") as con, pytest.raises(duckdb.Error):
        con.execute(sql.replace("{d}", folder.as_posix())).fetchall()
    assert sorted(p.name for p in folder.iterdir()) == before


def test_the_attacks_are_real(folder, monkeypatch):
    """The same reads succeed on an ordinary connection, so the tests above can fail."""
    monkeypatch.chdir(folder)
    with duckdb.connect() as con:
        for sql in (READS[0], READS[3], READS[8], READS[10], READS[13], READS[16]):
            got = con.execute(sql.replace("{d}", folder.as_posix())).fetchall()
            assert CANARY in str(got), sql
        content = f"SELECT content FROM read_text('{folder.as_posix()}/planted.jsonl')"
        assert CANARY in str(con.execute(content).fetchall())


def test_python_variables_are_not_tables(folder):
    planted = {"note": np.array([CANARY])}  # noqa: F841  (DuckDB finds it by name)
    with duckdb.connect() as plain:
        assert plain.execute("SELECT * FROM planted").fetchall() == [(CANARY,)]
    with connect_locked(folder / "agent.duckdb") as con, pytest.raises(duckdb.Error):
        con.execute("SELECT * FROM planted").fetchall()


# ---------------------------------------------------------------- limits


def test_row_size_and_length_caps(folder):
    with open_agent_db(folder / "agent.duckdb", Limits(max_rows=3, max_bytes=300)) as small:
        rows = run_sql(small, "VALUES (1), (2), (3), (4)")
        assert rows["rows"] == [[1], [2], [3]] and rows["truncated"] and "row limit" in rows["note"]
        assert run_sql(small, "VALUES (1), (2), (3)")["truncated"] is False
        big = run_sql(small, "SELECT * FROM clean_quarterly")
        assert big["truncated"] and big["rows"] == [] and "size limit" in big["note"]
        assert "longer than" in run_sql(small, "SELECT " + "1 + " * 2000 + "1")["error"]


# Each query is past saving once it starts. The first runs for ever. The others never leave
# the planner, where DuckDB's own interrupt() is not checked.
BOMBS = {
    "recursion": "WITH RECURSIVE r AS (SELECT 1 n UNION ALL SELECT n + 1 FROM r) "
    "SELECT count(*) FROM r",
    "aliases": "SELECT 1 AS x0, " + ", ".join(f"x{i} + x{i} AS x{i + 1}" for i in range(60)),
    "stars": "SELECT * FROM "
    + "(SELECT *, *, *, *, *, * FROM " * 25
    + "clean_quarterly"
    + ")" * 25,
}


def test_time_limit_kills_the_query_and_the_next_one_works(folder):
    with open_agent_db(folder / "agent.duckdb", Limits(timeout_seconds=1)) as db:
        assert run_sql(db, "SELECT 1")["rows"] == [[1]]
        for name, sql in BOMBS.items():
            start = time.monotonic()
            assert "stopped after 1 seconds" in run_sql(db, sql).get("error", ""), name
            assert time.monotonic() - start < 10, name
            assert run_sql(db, "SELECT 1")["rows"] == [[1]]


def test_memory_limit_is_an_error_not_a_crash(db):
    out = run_sql(
        db,
        "WITH RECURSIVE r AS (SELECT 'aaaaaaaaaaaaaaaa' s UNION ALL SELECT s || s FROM r) "
        "SELECT max(length(s)) FROM r",
    )
    assert "Out of Memory" in out["error"]


def test_the_child_process_gets_no_secrets(folder, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", CANARY)
    seen = {}
    import footnote.agents.sandbox as sandbox

    real = sandbox.subprocess.Popen

    def spy(*args, **kwargs):
        seen.update(kwargs["env"])
        return real(*args, **kwargs)

    monkeypatch.setattr(sandbox.subprocess, "Popen", spy)
    with open_agent_db(folder / "agent.duckdb") as db:
        assert run_sql(db, "SELECT 1")["rows"] == [[1]]
    assert set(seen) <= {"SYSTEMROOT"}


def test_a_worker_that_cannot_start_is_our_failure_not_the_models(folder, monkeypatch):
    monkeypatch.setattr(sys, "executable", os.devnull)
    with (
        open_agent_db(folder / "agent.duckdb") as db,
        pytest.raises((SandboxError, OSError)),
    ):
        run_sql(db, "SELECT 1")
    with pytest.raises(SandboxError, match="not found"):
        open_agent_db(folder / "missing.duckdb")


# ---------------------------------------------------------------- what the model reads


def test_errors_help_the_model_without_showing_paths(db, folder):
    assert "the only table is clean_quarterly" in run_sql(db, "SELECT * FROM other")["error"]
    assert "calendar_label" in run_sql(db, "DESCRIBE clean_quarterly")["error"]
    assert "nope" in run_sql(db, "SELECT nope FROM clean_quarterly")["error"]
    for sql in (5, None, ["SELECT 1"], "SELECT '\ud800'", "SELECT ?", "SELEC 1"):
        assert "error" in run_sql(db, sql)
    for path in (str(folder), folder.as_posix(), "/home/someone/eval/x.jsonl", r"\\host\share\x"):
        assert scrub(f'cannot open "{path}" now') == 'cannot open "<path>" now'
    assert scrub("value / 2 and a/b") == "value / 2 and a/b"


def test_numbers_stay_exact():
    assert jsonable(Decimal("1234567000.000000")) == 1234567000
    assert jsonable(Decimal("130.500000")) == 130.5
    assert jsonable(Decimal("12345678901234567.123456")) == "12345678901234567.123456"
    assert jsonable(float("nan")) == "nan"
