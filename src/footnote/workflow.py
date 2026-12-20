"""Joins the parts: config to data build, agents to run records, run records to a report.

This is owner-side code. It may read the answer key, so nothing under footnote.agents imports it.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

import duckdb
from cleanroom.provenance import config_hash, file_sha256, git_state, stamp
from dotenv import load_dotenv

from footnote.agents.harness import RunSettings, ToolSet, run_set
from footnote.agents.llm import LiveClient, ModelClient, Prices, SpendGuard
from footnote.agents.prompts import prompt_hashes, sha256_of
from footnote.agents.sandbox import Limits, open_agent_db
from footnote.agents.tools import toolset
from footnote.comparability import Table, entry_for_agent, load_table
from footnote.config import ROOT, repo_path
from footnote.references import run_references
from footnote.schema import (
    AGENT_CONTESTANTS,
    REFERENCE_CONTESTANTS,
    Question,
    RunRecord,
    read_jsonl,
)
from footnote.scoring.comparability import score_answer
from footnote.scoring.materiality import relabel
from footnote.scoring.metrics import Bootstrap
from footnote.scoring.report import Report, build_report
from footnote.scoring.types import KeyEntry, Scored
from footnote.sealing import SealPlan


class SetupError(RuntimeError):
    """A step was asked for before the owner's part of it was done."""


# ---------------------------------------------------------------- config


def companies(cfg: Mapping[str, Any], *, need_tags: bool = True) -> dict[str, dict[str, Any]]:
    """Ticker to {cik, fiscal_year_end_month, tags}, with every unset field reported at once."""
    fields = ["cik", "fiscal_year_end_month"] + (["tags"] if need_tags else [])
    unset = [f"{c['ticker']}.{f}" for c in cfg["companies"] for f in fields if c.get(f) is None]
    if unset:
        raise SetupError(f"not set in the config yet: {', '.join(unset)}")
    return {
        c["ticker"]: {
            "cik": int(c["cik"]),
            "fiscal_year_end_month": c["fiscal_year_end_month"],
            "tags": c.get("tags"),
        }
        for c in cfg["companies"]
    }


def run_settings(cfg: Mapping[str, Any]) -> RunSettings:
    m = cfg["agents"]
    return RunSettings(m["model"], m["effort"], m["max_tokens"], m["max_turns"])


# ---------------------------------------------------------------- running contestants


@contextmanager
def open_toolsets(agent_db: str | Path, table: Table, limits: Mapping[str, Any] | None = None):
    """Both contestants' tools over one sandboxed database."""
    with open_agent_db(agent_db, Limits(**(limits or {}))) as db:
        yield {
            "baseline": toolset("baseline", db),
            "footnote": toolset("footnote", db, partial(entry_for_agent, table)),
        }


def live_client(
    cfg: Mapping[str, Any], run_id: str, *, cassette: Path, spend_log: Path, total_cap_usd: float
) -> LiveClient:
    """The only place a paid client is made. The API key comes from .env and is never logged."""
    import anthropic

    load_dotenv(ROOT / ".env", override=False)
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        raise SetupError("ANTHROPIC_API_KEY is not set in .env")
    m, budget = cfg["agents"], cfg["budget"]
    return LiveClient(
        anthropic.Anthropic(),
        run_id=run_id,
        prices=Prices.from_config(m["prices"]),
        guard=SpendGuard(spend_log, total_cap_usd, budget["question_cap_usd"]),
        cassette=cassette,
        max_attempts=m["max_attempts"],
        timeout_seconds=m["timeout_seconds"],
    )


def provenance(cfg: Mapping[str, Any], data_files: Mapping[str, str | Path]) -> dict[str, Any]:
    return stamp(cfg, data_files, packages=("anthropic", "duckdb", "cleanroom"), cwd=ROOT)


def run_contestants(
    questions: Sequence[Question],
    table: Table,
    toolsets: Mapping[str, ToolSet],
    client: ModelClient,
    settings: RunSettings,
    samples: int,
    *,
    run_id: str,
    runs_dir: str | Path,
    stamp: Mapping[str, Any] | None = None,
    sealed: bool = False,
    on_record: Callable[[RunRecord], None] | None = None,
) -> tuple[Path, Path]:
    """Both agents, then the three free references. Returns the two record files."""
    agents = run_set(
        questions,
        AGENT_CONTESTANTS,
        samples,
        toolsets=toolsets,
        client=client,
        settings=settings,
        run_id=run_id,
        runs_dir=runs_dir,
        provenance=stamp,
        sealed=sealed,
        on_record=on_record,
    )
    references = Path(runs_dir) / f"{run_id}.references.jsonl"
    lines = [json.dumps(r.to_dict()) + "\n" for r in run_references(questions, table, run_id)]
    references.write_text("".join(lines), encoding="utf-8", newline="\n")
    return agents, references


# ---------------------------------------------------------------- scoring


def score_records(
    paths: Iterable[str | Path],
    questions: Iterable[Question],
    entries: Iterable[KeyEntry],
    con: duckdb.DuckDBPyConnection,
) -> list[Scored]:
    """Score saved records. Costs nothing and can be repeated."""
    asked, key = {q.id: q for q in questions}, {e.id: e for e in entries}
    out = []
    for path in paths:
        for d in read_jsonl(path):
            r = RunRecord.from_dict(d)
            out.append(score_answer(r, asked[r.question_id], key[r.question_id], con))
    return out


def report_for(
    entries: Sequence[KeyEntry],
    scored: Sequence[Scored],
    *,
    run_kind: str,
    boot: Bootstrap,
    heldout_category: str | None = None,
    agreement: Mapping[str, str] | None = None,
    provenance: Mapping[str, str] | None = None,
) -> Report:
    return build_report(
        entries,
        scored,
        partial(relabel, heldout_category=heldout_category),
        run_kind=run_kind,
        boot=boot,
        agreement=agreement,
        provenance=provenance,
    )


def agreement_lines(summary: Mapping[str, Any]) -> dict[str, str]:
    """The labeler agreement as label and text, for the report."""

    def pct(x: float | None) -> str:
        return "not defined" if x is None else f"{x:.0%}"

    kappa = summary["flag"].get("kappa")
    return {
        "questions labeled twice": f"{summary['n_questions'] - summary['n_unlabeled']} of "
        f"{summary['n_questions']}",
        "same comparable flag": pct(summary["percent_agreement_all_questions"]),
        "Cohen's kappa": "not defined" if kappa is None else f"{kappa:.2f}",
        "same categories, where both called a trap": pct(summary["categories_exact"]),
        "disagreements": str(summary["n_disagreements"]),
        "traced to rule ambiguity": str(summary["causes"]["rule_ambiguity"]),
    }


def sealed_provenance(
    plan: SealPlan, cfg: Mapping[str, Any], git_commit: str, results: Sequence[Path]
) -> dict[str, str]:
    """Every item rule 15 asks for, read from the run's own files."""
    records = [RunRecord.from_dict(d) for p in results for d in read_jsonl(p)]
    ids = [i for r in records for i in r.request_ids]
    meta = [json.loads(p.read_text(encoding="utf-8")) for p in _meta_files(results)]
    return {
        "git_commit": git_commit,
        "config_hash": config_hash(cfg),
        "model": str(plan.settings["model"]),
        "model_settings": json.dumps(dict(plan.settings), sort_keys=True),
        "prompt_hashes": json.dumps(dict(plan.prompts), sort_keys=True),
        "data_checksums": file_sha256(plan.path("checksums_file")),
        "run_dates": ", ".join(m["started_utc"] for m in meta),
        "request_ids": f"{len(ids)} ids, in the run records",
    }


def _meta_files(results: Sequence[Path]) -> list[Path]:
    found = [p.with_name(p.name.removesuffix(".jsonl") + ".meta.json") for p in results]
    return [p for p in found if p.is_file()]


# ---------------------------------------------------------------- sealing


def seal_plan(cfg: Mapping[str, Any]) -> SealPlan:
    """The lock's inputs, from the config and the real tool schemas."""
    settings = run_settings(cfg)
    table = load_table(repo_path(cfg["paths"]["table"]))
    with open_toolsets(repo_path(cfg["paths"]["agent_db"]), table, cfg["sandbox"]) as tools:
        hashes = {c: sha256_of(list(t.schemas)) for c, t in tools.items()}
    boot = cfg["scoring"]["bootstrap"]
    return SealPlan(
        settings={
            "model": settings.model,
            "effort": settings.effort,
            "max_tokens": settings.max_tokens,
            "max_turns": settings.max_turns,
            "sandbox": dict(cfg["sandbox"]),
        },
        prompts=prompt_hashes(),
        tools=hashes,
        samples={
            **dict.fromkeys(AGENT_CONTESTANTS, cfg["agents"]["samples"]),
            **dict.fromkeys(REFERENCE_CONTESTANTS, 1),
        },
        bootstrap={"seed": boot["seed"], "n_boot": boot["n_boot"]},
        root=repo_path("."),
        agent_database=cfg["paths"]["agent_db"],
        checksums_file=cfg["snapshot"]["checksums_file"],
        table_changes=dict(cfg["scoring"].get("table_changes") or {}),
        max_traps_per_cause=cfg["key"]["max_traps_per_cause"],
    )


def dirty_note() -> str:
    """Said beside dev output, because a dev run may use uncommitted code."""
    state = git_state(ROOT)
    return f"commit {state['commit'][:10]}" + (", uncommitted changes" if state["dirty"] else "")
