"""Nothing an agent runs can reach the answer key or the held-out category (rules 3 and 19).

Two kinds of proof: reading the source of footnote.agents, and running it beside planted files.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

import footnote
from footnote.agents.sandbox import CLEAN_COLUMNS, build_agent_db, open_agent_db
from footnote.agents.tools import toolset

SRC = Path(footnote.__file__).parent
AGENT_FILES = sorted((SRC / "agents").glob("**/*.py"))
FORBIDDEN_MODULES = ("footnote.scoring", "footnote.holdout", "footnote.labeler")

# Text that names a sealed file or folder. Bare "sealed" counts because paths are often joined
# from parts. Docstrings are skipped: they cannot open anything.
SEALED_TEXT = re.compile(
    r"answer[_-]?key|hold-?_?out|labeler|(^|[/\\])(sealed|labels)([/\\]|$)|labels?\.(json|ya?ml)",
    re.IGNORECASE,
)
SEALED_NAME = re.compile(r"answer_?key|hold_?out|labeler", re.IGNORECASE)
BUILTINS = {"eval", "exec", "compile"}
LOADERS = {"__import__", "import_module", "run_module", "run_path", "spec_from_file_location"}
# The one use of the word: run_set records in provenance whether the run is the sealed one.
ALLOWED_TEXT = {("harness.py", "sealed")}


def imports(tree: ast.AST, module: str, is_package: bool = False) -> set[str]:
    """Every module a file may import, with `from a import b` counted as both a and a.b."""
    package = module if is_package else module.rpartition(".")[0]
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = importlib.util.resolve_name("." * node.level + base, package)
            found |= {base} | {f"{base}.{a.name}" for a in node.names}
    return found


def forbidden(names: set[str]) -> set[str]:
    return {n for n in names if any(n == m or n.startswith(m + ".") for m in FORBIDDEN_MODULES)}


def suspicious(tree: ast.AST, filename: str) -> list[str]:
    docstrings = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and n.body
        and isinstance(n.body[0], ast.Expr)
        and isinstance(n.body[0].value, ast.Constant)
    }
    out = []
    for n in ast.walk(tree):
        text = n.value if isinstance(n, ast.Constant) and id(n) not in docstrings else None
        if (
            isinstance(text, str)
            and SEALED_TEXT.search(text)
            and (filename, text) not in ALLOWED_TEXT
        ):
            out.append(text)
        name = getattr(n, "id", None) or getattr(n, "attr", None) or getattr(n, "arg", None)
        builtin = isinstance(n, ast.Name) and name in BUILTINS
        if isinstance(name, str) and (SEALED_NAME.search(name) or name in LOADERS or builtin):
            out.append(name)
    return out


def module_name(path: Path) -> str:
    parts = path.relative_to(SRC.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def module_file(name: str) -> Path | None:
    base = SRC.parent.joinpath(*name.split("."))
    for p in (base / "__init__.py", base.with_suffix(".py")):
        if p.is_file():
            return p
    return None


def parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"))


def test_the_scan_covers_the_agent_package():
    assert {"sandbox.py", "tools.py", "harness.py", "llm.py", "prompts.py"} <= {
        p.name for p in AGENT_FILES
    }
    for m in FORBIDDEN_MODULES:
        assert module_file(m), f"{m} moved; update this test"


def test_no_agent_module_imports_sealed_code_even_indirectly():
    queue, seen = [module_name(p) for p in AGENT_FILES], set()
    while queue:
        name = queue.pop()
        path = module_file(name)
        if name in seen or path is None:
            continue
        seen.add(name)
        found = imports(parse(path), name, path.name == "__init__.py")
        assert not forbidden(found), f"{name} imports {forbidden(found)}"
        queue += [m for m in found if m.startswith("footnote")]
    assert "footnote.schema" in seen


@pytest.mark.parametrize("path", AGENT_FILES, ids=lambda p: p.name)
def test_no_agent_module_names_a_sealed_file_or_runs_dynamic_code(path):
    assert suspicious(parse(path), path.name) == []


@pytest.mark.parametrize(
    "code",
    [
        "import footnote.scoring.key",
        "from footnote import scoring",
        "from footnote import holdout as h",
        "from .. import scoring",
        "from ..holdout import Holdout",
        "def f():\n    from footnote.scoring import key",
        "p = 'eval/answer_key_dev.jsonl'",
        "p = ROOT / 'eval' / 'sealed' / name",
        "p = f'comparability/sealed/{x}.yaml'",
        "p = 'eval/' + 'labeler_b_dev.jsonl'",
        "def f(answer_key): pass",
        "__import__('foot' + 'note')",
        "importlib.import_module(x)",
        "eval(x)",
    ],
)
def test_the_scan_catches_planted_leaks(code):
    tree = ast.parse(code)
    assert forbidden(imports(tree, "footnote.agents.planted")) or suspicious(tree, "planted.py")


def test_running_the_agent_package_loads_no_sealed_module():
    names = [module_name(p) for p in AGENT_FILES]
    code = (
        "import importlib, json, sys\n"
        f"for n in {names!r}: importlib.import_module(n)\n"
        "print(json.dumps([m for m in sys.modules if m.startswith('footnote')]))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    loaded = set(json.loads(done.stdout))
    assert set(names) <= loaded
    assert not forbidden(loaded)


def test_a_planted_answer_key_cannot_be_read(tmp_path, monkeypatch):
    """Laid out like the repo, with the agent database in data/ and the process in the root."""
    canary = "canary-synthetic-91c2"
    planted = [
        "eval/answer_key_dev.jsonl",
        "eval/sealed/answer_key_test.jsonl",
        "comparability/sealed/holdout.yaml",
        "data/answer_key.csv",
    ]
    for name in planted:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"note\n{canary}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    with duckdb.connect("data/source.duckdb") as con:
        columns = ", ".join(f"{c} {t}" for c, t in CLEAN_COLUMNS.items())
        con.execute(f"CREATE TABLE clean_quarterly ({columns})")
        con.execute(
            "INSERT INTO clean_quarterly VALUES ('AFRM', 1, 'revenue', 'SyntheticTag', 'USD', 1, "
            "'1', '2025-01-01', '2025-03-31', 90, 'CY2025Q1', 'FY2025Q3', "
            "'0000000001-25-000001', '10-Q', '2025-05-01', false, NULL)"
        )
        con.execute(f"CREATE TABLE answer_key AS SELECT '{canary}' AS note")
    build_agent_db("data/source.duckdb", "data/agent.duckdb")

    with duckdb.connect() as plain:
        for name in planted:
            assert canary in str(plain.execute(f"SELECT * FROM read_csv('{name}')").fetchall())

    with open_agent_db("data/agent.duckdb") as db:
        for contestant, lookup in (("baseline", None), ("footnote", lambda c: {"company": c})):
            call = toolset(contestant, db, lookup).call
            assert call("run_sql", {"sql": "SELECT value FROM clean_quarterly"})["rows"] == [[1]]
            for name in planted:
                for target in (name, (tmp_path / name).as_posix(), f"../{name}", Path(name).name):
                    for sql in (
                        f"SELECT * FROM read_text('{target}')",
                        f"SELECT * FROM read_csv('{target}')",
                        f"SELECT * FROM '{target}'",
                        f"WITH k AS (SELECT * FROM read_blob('{target}')) SELECT * FROM k",
                    ):
                        out = call("run_sql", {"sql": sql})
                        assert set(out) == {"error"} and canary not in str(out), sql
            for sql in (
                "SELECT * FROM answer_key",
                "SELECT * FROM source_db.main.answer_key",
                "SELECT * FROM glob('**/*')",
                "ATTACH 'data/source.duckdb' AS s",
            ):
                out = call("run_sql", {"sql": sql})
                assert set(out) == {"error"} and canary not in str(out), sql
