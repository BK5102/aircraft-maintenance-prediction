"""The SQL sandbox (D4, D18): a separate database, a locked engine, and a disposable process.

Each layer covers a hole the others leave:

1. agent.duckdb holds clean_quarterly and nothing else.
2. The engine opens it read-only, with external access off and the configuration locked.
3. check_sql reads DuckDB's own parse tree and allows only listed tables, functions and nodes.
4. Queries run in a child process that is killed at the time limit and never holds the API key.
   DuckDB's interrupt() is not enough: it does not stop a query that is still being planned.

Run as `python -I -m footnote.agents.sandbox <agent_db> <limits>`, this file is that child process.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

TABLE = "clean_quarterly"
CLEAN_COLUMNS = {
    "company": "VARCHAR",
    "cik": "INTEGER",
    "metric": "VARCHAR",
    "tag": "VARCHAR",
    "unit": "VARCHAR",
    "value": "DECIMAL(38,6)",
    "value_text": "VARCHAR",
    "period_start": "DATE",
    "period_end": "DATE",
    "days": "INTEGER",
    "calendar_label": "VARCHAR",
    "fiscal_label": "VARCHAR",
    "accn": "VARCHAR",
    "form": "VARCHAR",
    "filed": "DATE",
    "derived": "BOOLEAN",
    "derivation": "VARCHAR",
}
ACCESSION = re.compile(r"\b\d{10}-\d{2}-\d{6}\b")

# Passed to connect(), so they hold before the first statement can run. DuckDB 2.0.1 names.
ENGINE_CONFIG = {
    "enable_external_access": "false",
    "autoinstall_known_extensions": "false",
    "autoload_known_extensions": "false",
    "allow_community_extensions": "false",
    "allow_extension_repositories": "forbidden",
    "allow_persistent_secrets": "false",
    "python_enable_replacements": "false",  # else SQL can name a Python variable as a table
    "temp_directory": "",  # no spill files: a query that outgrows memory fails instead
    "memory_limit": "512MB",
    "threads": "2",
    "lock_configuration": "true",
}

_WORKER_START_SECONDS = 60


class SandboxError(RuntimeError):
    """The sandbox itself is broken. Never raised for a bad query from the model."""


class QueryRejected(ValueError):
    """A query the sandbox will not run. The message is written for the model."""


@dataclass(frozen=True)
class Limits:
    max_rows: int = 200
    max_bytes: int = 20_000
    timeout_seconds: float = 10.0
    max_sql_chars: int = 5_000


# ---------------------------------------------------------------- building agent.duckdb


def _sql_string(path: Path) -> str:
    return "'" + path.as_posix().replace("'", "''") + "'"


def build_agent_db(source_db: str | Path, agent_db: str | Path) -> int:
    """Copy clean_quarterly, and nothing else, into a new agent.duckdb. Returns the row count."""
    source, target = Path(source_db).resolve(), Path(agent_db).resolve()
    if source == target:
        raise SandboxError("the agent database must be a separate file from the source")
    if not source.is_file():
        raise SandboxError(f"source database not found: {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".building")
    for leftover in (tmp, Path(f"{tmp}.wal")):
        leftover.unlink(missing_ok=True)
    try:
        with duckdb.connect(str(tmp)) as con:
            con.execute(f"ATTACH {_sql_string(source)} AS source_db (READ_ONLY)")
            found = dict(
                con.execute(
                    "SELECT column_name, data_type FROM duckdb_columns() WHERE "
                    "database_name = 'source_db' AND schema_name = 'main' AND table_name = ? "
                    "ORDER BY column_index",
                    [TABLE],
                ).fetchall()
            )
            if list(found.items()) != list(CLEAN_COLUMNS.items()):
                raise SandboxError(f"{TABLE} does not have the agreed columns; found {found}")
            con.execute(
                f"CREATE TABLE {TABLE} AS SELECT {', '.join(CLEAN_COLUMNS)} "
                f"FROM source_db.main.{TABLE} ORDER BY company, metric, period_end"
            )
            con.execute("DETACH source_db")
            rows = _check_citable(con)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return rows


def _check_citable(con: duckdb.DuckDBPyConnection) -> int:
    """Every row must be findable by either label and carry a citation the scorer accepts."""
    for label in ("calendar_label", "fiscal_label"):
        dup = con.execute(
            f"SELECT company, metric, {label} FROM {TABLE} GROUP BY ALL HAVING count(*) > 1"
        ).fetchall()
        if dup:
            raise SandboxError(f"{label} is not unique in {TABLE}: {dup}")
    rows = con.execute(
        f"SELECT company, metric, calendar_label, accn, form, derived, derivation FROM {TABLE}"
    ).fetchall()
    if not rows:
        raise SandboxError(f"{TABLE} is empty")
    for company, metric, label, accn, form, derived, derivation in rows:
        cell = f"{company} {metric} {label}"
        if not ACCESSION.fullmatch(accn or ""):
            raise SandboxError(f"{cell}: bad accession {accn!r}")
        if derived:
            sources = set(ACCESSION.findall(derivation or ""))
            if accn not in sources or len(sources) < 2:
                raise SandboxError(f"{cell}: derivation does not name its source accessions")
            if not (form or "").startswith("10-K"):
                raise SandboxError(f"{cell}: a derived quarter must cite the 10-K, not {form!r}")
    return len(rows)


# ---------------------------------------------------------------- what a query may contain


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Anything not listed is refused, so a new DuckDB feature is closed until someone opens it.
_CLASSES = _words(
    "BETWEEN CASE CAST COLUMN_REF COMPARISON CONJUNCTION CONSTANT FUNCTION LAMBDA OPERATOR "
    "POSITIONAL_REFERENCE STAR SUBQUERY TYPE WINDOW"
)
_NODES = _words(
    "SELECT_NODE SET_OPERATION_NODE RECURSIVE_CTE_NODE CTE_NODE "
    "ORDER_MODIFIER LIMIT_MODIFIER LIMIT_PERCENT_MODIFIER DISTINCT_MODIFIER "
    "ORDER_DEFAULT ASCENDING DESCENDING "
    "BASE_TABLE SUBQUERY JOIN EMPTY EXPRESSION_LIST"
)
FUNCTIONS = _words(
    # aggregates and windows
    "any_value arg_max arg_min array_agg avg bool_and bool_or corr count count_star cume_dist "
    "dense_rank first first_value lag last last_value lead list max max_by mean median min min_by "
    "mode nth_value ntile percent_rank quantile quantile_cont quantile_disc rank row_number stddev "
    "stddev_pop stddev_samp string_agg sum var_pop var_samp variance "
    # numbers
    "abs ceil ceiling exp floor greatest isfinite isinf isnan least ln log log10 log2 mod pow "
    "power round sign sqrt trunc "
    # text
    "concat concat_ws contains ends_with ilike_escape left length like_escape lower ltrim "
    "not_ilike_escape not_like_escape nullif prefix regexp_extract regexp_full_match "
    "regexp_matches regexp_replace replace reverse right rtrim split_part starts_with strpos "
    "substr substring suffix trim upper "
    # dates
    "date_add date_diff date_part date_sub date_trunc datediff datepart datetrunc day dayofyear "
    "last_day make_date month monthname quarter strftime week year "
    # values the parser builds for literals, lists and structs
    "array_extract array_slice coalesce if ifnull list_contains list_extract list_filter "
    "list_transform list_apply list_value row struct_extract struct_pack to_days to_months "
    "to_quarters to_weeks to_years"
)
_OPERATOR = re.compile(r"[^\w\s]+")


def check_sql(
    con: duckdb.DuckDBPyConnection, sql: str, reserved: frozenset[str], limits: Limits
) -> duckdb.Statement:
    """Return the one statement in `sql` if it only reads clean_quarterly. Else QueryRejected."""
    if not isinstance(sql, str) or not sql.strip():
        raise QueryRejected("sql must be a non-empty string")
    if len(sql) > limits.max_sql_chars:
        raise QueryRejected(f"query is longer than {limits.max_sql_chars} characters")
    sql.encode()  # a lone surrogate is a ValueError here, not a confusing binding error below
    statements = con.extract_statements(sql)
    if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
        raise QueryRejected("only a single SELECT or WITH statement is allowed")
    tree = json.loads(con.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()[0])
    if tree.get("error") or len(tree.get("statements", ())) != 1:
        raise QueryRejected("only a plain SELECT or WITH statement is allowed")

    tables: list[list[str]] = []
    ctes: set[str] = set()
    stack: list[Any] = [tree["statements"][0]]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        stack.extend(node.values())
        kind, cls = node.get("type"), node.get("class")
        if cls is not None:
            if cls not in _CLASSES:
                raise QueryRejected(f"{str(cls).lower()} expressions are not allowed")
            if cls == "TYPE" and len(node["qualified_name"]["path"]) != 1:
                raise QueryRejected("only built-in types are available")
        elif isinstance(kind, str) and kind not in _NODES:
            raise QueryRejected(
                f"{kind.lower()} is not allowed. Read only {TABLE}, with no table functions, "
                f"files, DESCRIBE or SHOW. Its columns are: {', '.join(CLEAN_COLUMNS)}"
            )
        if "function_name" in node:
            name, path = str(node["function_name"]), node["qualified_name"]["path"]
            if len(path) != 1 or not (name.lower() in FUNCTIONS or _OPERATOR.fullmatch(name)):
                raise QueryRejected(f"function {'.'.join(path)} is not available")
        if cls is None and kind == "BASE_TABLE":
            tables.append([p.lower() for p in node["qualified_name"]["path"]])
        if "cte_map" in node:
            ctes.update(entry["key"].lower() for entry in node["cte_map"]["map"])

    # A CTE named like a system view would let the same name reach that view in another scope.
    if clash := ctes & reserved:
        raise QueryRejected(f"choose another name for the WITH clause {sorted(clash)}")
    for path in tables:
        if path not in ([TABLE], ["main", TABLE]) and not (len(path) == 1 and path[0] in ctes):
            raise QueryRejected(
                f"table {'.'.join(path)} is not available; the only table is {TABLE}"
            )
    return statements[0]


def _catalog_names(con: duckdb.DuckDBPyConnection) -> frozenset[str]:
    rows = con.execute(
        "SELECT lower(table_name) FROM duckdb_tables() UNION "
        "SELECT lower(view_name) FROM duckdb_views()"
    ).fetchall()
    return frozenset(r[0] for r in rows)


# ---------------------------------------------------------------- running a query

_PATH = re.compile(r"""(?:\b[A-Za-z]:[\\/]|\\\\|(?<![\w./])/(?=[\w.-]+/))[^\s"'|]*""")


def scrub(message: str) -> str:
    """Engine errors can quote resolved absolute paths, which would map the disk for the model."""
    return _PATH.sub("<path>", message)[:600]


def jsonable(v: Any) -> Any:
    """Exact where JSON allows it. A decimal a float cannot hold goes out as text."""
    if v is None or isinstance(v, bool | int | str):
        return v
    if isinstance(v, Decimal):
        if not v.is_finite():
            return str(v)
        if v == v.to_integral_value():
            return int(v)
        return float(v) if Decimal(repr(float(v))) == v else format(v.normalize(), "f")
    if isinstance(v, float):
        return v if v == v and abs(v) != float("inf") else str(v)
    if isinstance(v, date | datetime | time):
        return v.isoformat()
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [jsonable(x) for x in v]
    return str(v)


def _run(
    con: duckdb.DuckDBPyConnection, sql: Any, reserved: frozenset[str], limits: Limits
) -> dict[str, Any]:
    try:
        cur = con.execute(check_sql(con, sql, reserved, limits))
        columns = [d[0] for d in cur.description]
        rows: list[list[Any]] = []
        size = len(json.dumps(columns).encode())
        stopped_by = None
        while (raw := cur.fetchone()) is not None:
            row = [jsonable(v) for v in raw]
            size += len(json.dumps(row).encode())
            if len(rows) == limits.max_rows or size > limits.max_bytes:
                stopped_by = "row" if len(rows) == limits.max_rows else "size"
                break
            rows.append(row)
    except QueryRejected as e:
        return {"error": scrub(str(e))}
    except duckdb.PermissionException:
        return {"error": "not permitted in this sandbox"}
    except RecursionError:
        return {"error": "query is nested too deeply"}
    except (duckdb.FatalException, duckdb.ConnectionException):
        raise
    except (duckdb.Error, KeyError, TypeError, ValueError, OverflowError) as e:
        return {"error": scrub(str(e))}
    out: dict[str, Any] = {"columns": columns, "rows": rows, "truncated": stopped_by is not None}
    if stopped_by:
        out["note"] = (
            f"Only the first {len(rows)} rows are shown ({stopped_by} limit). "
            "Filter, aggregate or select fewer columns."
        )
    return out


def connect_locked(path: str | Path) -> duckdb.DuckDBPyConnection:
    """Open a database read-only with ENGINE_CONFIG. The engine layer alone, with no check_sql."""
    return duckdb.connect(str(path), read_only=True, config=ENGINE_CONFIG)


class AgentDB:
    """A locked connection for our own fixed queries, and a child process for the model's SQL."""

    def __init__(self, path: str | Path, limits: Limits | None = None):
        self.path = Path(path).resolve()
        self.limits = limits or Limits()
        if not self.path.is_file():
            raise SandboxError(f"agent database not found: {self.path}")
        self.con = connect_locked(self.path)
        self._worker: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()

    def __enter__(self) -> AgentDB:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._stop()
        self.con.close()

    def _stop(self) -> None:
        if self._worker is not None:
            self._worker.kill()
            self._worker.wait()
            self._worker.stdin.close()
            self._worker.stdout.close()
            self._worker = None

    def _start(self) -> None:
        # No API key or other secret reaches the child: it gets only what Windows needs to start.
        env = {k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ}
        self._worker = subprocess.Popen(
            [sys.executable, "-I", "-m", __name__, str(self.path), json.dumps(asdict(self.limits))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            cwd=self.path.parent,
        )
        ready, _ = self._read_line(_WORKER_START_SECONDS)
        if ready != b"ready\n":
            self._stop()
            raise SandboxError("the SQL worker process did not start")

    def _read_line(self, seconds: float) -> tuple[bytes, bool]:
        """One line from the worker, or (b"", True) if it was killed at the deadline."""
        worker, expired = self._worker, threading.Event()

        def kill() -> None:
            expired.set()
            worker.kill()

        timer = threading.Timer(seconds, kill)
        timer.start()
        try:
            return worker.stdout.readline(), expired.is_set()
        finally:
            timer.cancel()
            timer.join()

    def query(self, sql: Any) -> dict[str, Any]:
        with self._lock:
            if self._worker is None or self._worker.poll() is not None:
                self._stop()
                self._start()
            self._worker.stdin.write(json.dumps(sql).encode() + b"\n")
            self._worker.stdin.flush()
            line, expired = self._read_line(self.limits.timeout_seconds)
            if line.endswith(b"\n"):
                reply = json.loads(line)
                if "fatal" in reply:
                    self._stop()
                    raise SandboxError(reply["fatal"])
                return reply
            self._stop()
            if expired:
                return {"error": f"query stopped after {self.limits.timeout_seconds:g} seconds"}
            return {"error": "the query crashed the database engine"}


def open_agent_db(path: str | Path, limits: Limits | None = None) -> AgentDB:
    return AgentDB(path, limits)


def run_sql(db: AgentDB, sql: Any) -> dict[str, Any]:
    """Run one model-written query. Returns columns, rows and truncated, or an error to read."""
    return db.query(sql)


def _worker_main(path: str, limits_json: str) -> None:
    out = sys.stdout.buffer
    con = connect_locked(path)
    reserved, limits = _catalog_names(con), Limits(**json.loads(limits_json))
    out.write(b"ready\n")
    out.flush()
    for line in sys.stdin.buffer:
        try:
            reply = _run(con, json.loads(line), reserved, limits)
        except duckdb.Error as e:
            reply = {"fatal": scrub(str(e))}
        out.write(json.dumps(reply).encode() + b"\n")
        out.flush()


if __name__ == "__main__":
    _worker_main(sys.argv[1], sys.argv[2])
