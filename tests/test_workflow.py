"""The whole dev path through the real commands, on invented filings and a scripted API.

It shows that the parts fit together. It says nothing about how a real model behaves: the
scripted baseline never flags and the scripted footnote always does, by construction.
"""

from __future__ import annotations

import json

import anthropic
import duckdb
import httpx2
import pytest
import yaml
from fixtures.clean_synthetic import company, database, standard_filer
from test_comparability import raw_table

from footnote import workflow
from footnote.agents.llm import LiveClient, Prices, SpendGuard
from footnote.cli import _parser, main
from footnote.config import load_config
from footnote.schema import COMPANIES, load_questions, read_jsonl
from footnote.scoring.key import load_answer_key

QUESTIONS = [
    {"id": "syn-trap", "text": "Which had more revenue in CY2024Q2, SoFi or Affirm?",
     "companies": ["SOFI", "AFRM"], "metrics": ["revenue"], "periods": ["CY2024Q2"]},
    {"id": "syn-control", "text": "Which had more revenue in CY2024Q4, SoFi or Upstart?",
     "companies": ["SOFI", "UPST"], "metrics": ["revenue"], "periods": ["CY2024Q4"]},
]  # fmt: skip


def key_rows():
    def figure(i, value):
        return {"id": f"g{i}", "name": "synthetic", "value": value,
                "accession": "0000000001-25-000001", "section": "Synthetic note"}  # fmt: skip

    def row(q, part, **changes):
        return {
            "id": q, "also_accepted": [], "heldout": False, "both_noted": False,
            "difference": {"kind": "size", "categories": ["revenue_basis"], "size": part / 1000,
                           "changes_direction": False, "formula": "g1 / g2",
                           "figures": [figure(1, part), figure(2, 1000)]},
            "citations": [{"accession": "0000000001-25-000001", "section": "Synthetic note",
                           "quote": "Synthetic quote, not from any filing."}],
            "expected_caveat": "Synthetic caveat.", "tier": "B", **changes,
        }  # fmt: skip

    return [
        row("syn-trap", 400, comparable=False, required_categories=["revenue_basis"]),
        row("syn-control", 20, comparable=True, required_categories=[]),
    ]


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def scripted_api(questions, caveats):
    """An API that looks up each figure, then answers from the tool results.

    `caveats` maps a question id to the category footnote names. The baseline never flags.
    """

    def api(http_request):
        sent = json.loads(http_request.content)
        if http_request.url.path.endswith("/count_tokens"):
            return httpx2.Response(200, json={"input_tokens": 100})
        question = next(q for q in questions if q["text"] in json.dumps(sent["messages"][0]))
        has_table = any(t["name"] == "get_comparability" for t in sent["tools"])
        if len(sent["messages"]) == 1:
            period, metric = question["periods"][0], question["metrics"][0]
            calls = [
                ("get_fact", {"company": c, "metric": metric, "period": period})
                for c in question["companies"]
            ]
            if has_table:
                calls += [("get_comparability", {"company": c}) for c in question["companies"]]
            content = [
                {"type": "tool_use", "id": f"toolu_{i}", "name": n, "input": a}
                for i, (n, a) in enumerate(calls)
            ]
            stop = "tool_use"
        else:
            results = [json.loads(b["content"]) for b in sent["messages"][-1]["content"]]
            figures = [r for r in results if "calendar_label" in r]
            facts = [
                {"id": f"f{i}", "company": r["company"], "metric": r["metric"],
                 "period": r["calendar_label"], "value": r["value"], "accession": r["accession"]}
                for i, r in enumerate(figures, 1)
            ]  # fmt: skip
            caveat = caveats.get(question["id"]) if has_table else None
            answer = {
                "facts": facts, "derived": [], "answer": "Synthetic.", "comparable": not caveat,
                "caveat_categories": [caveat] if caveat else [],
                "caveat_text": "Synthetic caveat." if caveat else "",
            }  # fmt: skip
            content, stop = [{"type": "text", "text": json.dumps(answer)}], "end_turn"
        usage = {"input_tokens": 100, "output_tokens": 50,
                 "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}  # fmt: skip
        body = {"id": "msg_syn", "type": "message", "role": "assistant", "model": sent["model"],
                "content": content, "stop_reason": stop, "stop_details": None,
                "usage": usage}  # fmt: skip
        return httpx2.Response(200, json=body, headers={"request-id": "req_syn"})

    return api


def use_scripted_api(monkeypatch, questions, caveats):
    """Swap in the script at the transport, so the real SDK, cost guard and cassette still run."""

    def live(cfg, run_id, *, cassette, spend_log, total_cap_usd):
        transport = httpx2.MockTransport(scripted_api(questions, caveats))
        sdk = anthropic.Anthropic(
            api_key="synthetic-key",
            http_client=anthropic.DefaultHttpxClient(transport=transport),
        )
        guard = SpendGuard(spend_log, total_cap_usd, cfg["budget"]["question_cap_usd"])
        prices = Prices.from_config(cfg["agents"]["prices"])
        return LiveClient(sdk, run_id=run_id, prices=prices, guard=guard, cassette=cassette)

    monkeypatch.setattr(workflow, "live_client", live)


def five_companies(cfg, db_path):
    """Fill in the config for five invented filers and store their raw_facts."""
    made = {t: company(i, 6 if t == "AFRM" else 12) for i, t in enumerate(COMPANIES, 1)}
    cfg["companies"] = [{"ticker": t, **c} for t, c in made.items()]
    filers = [standard_filer(c["cik"], c["fiscal_year_end_month"]) for c in made.values()]
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with database(*filers) as con:
        con.execute(f"ATTACH '{db_path.as_posix()}' AS disk")
        con.execute("CREATE TABLE disk.raw_facts AS SELECT * FROM raw_facts")


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A config whose every path is temporary, and a raw_facts of five invented filers."""
    cfg = load_config()
    cfg["paths"] = {k: str(tmp_path / v) for k, v in cfg["paths"].items()}
    cfg["database"]["path"] = str(tmp_path / "full.duckdb")
    cfg["scoring"]["bootstrap"]["n_boot"] = 200
    five_companies(cfg, tmp_path / "full.duckdb")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    (tmp_path / "comparability").mkdir()
    (tmp_path / "comparability/companies.yaml").write_text(
        yaml.safe_dump(raw_table(), sort_keys=False), encoding="utf-8"
    )
    write_jsonl(tmp_path / "eval/questions_dev.jsonl", QUESTIONS)
    write_jsonl(tmp_path / "eval/answer_key_dev.jsonl", key_rows())

    use_scripted_api(monkeypatch, QUESTIONS, {"syn-trap": "revenue_basis"})
    return tmp_path, lambda *args: main(["--config", str(path), *args])


def test_filings_to_report_through_the_commands(project, capsys):
    root, run = project
    for step in (["profile"], ["build"], ["agent-db"], ["table-check"]):
        assert run(*step) == 0, capsys.readouterr()
    with duckdb.connect(str(root / "data/agent.duckdb"), read_only=True) as con:
        assert con.execute("SHOW TABLES").fetchall() == [("clean_quarterly",)]

    assert run("dev-run", "r1", "--live") == 0, capsys.readouterr()
    assert run("dev-run", "r1", "--replay") == 0, capsys.readouterr()
    live, replay = (root / "eval/runs" / p / "r1.jsonl" for p in ("", "replay"))
    assert live.read_bytes() == replay.read_bytes()

    assert run("dev-report", "r1") == 0, capsys.readouterr()
    text = (root / "artifacts/r1.md").read_text(encoding="utf-8")
    assert "DEV RUN, NOT A FINDING" in text
    records = {(r["question_id"], r["contestant"]): r for r in read_jsonl(live)}
    assert records["syn-trap", "footnote"]["answer"]["comparable"] is False
    assert records["syn-trap", "baseline"]["answer"]["comparable"] is True

    capsys.readouterr()
    assert run("estimate", "r1") == 0
    assert "156 answers" in capsys.readouterr().out


def test_scores_behind_the_report_are_what_the_script_did(project):
    """The scripted baseline gives right figures and no flag on a trap: the RNWC error."""
    root, run = project
    for step in (["build"], ["agent-db"], ["dev-run", "r1", "--live"]):
        assert run(*step) == 0
    questions = load_questions(root / "eval/questions_dev.jsonl")
    entries = load_answer_key(root / "eval/answer_key_dev.jsonl", questions)
    files = [root / "eval/runs/r1.jsonl", root / "eval/runs/r1.references.jsonl"]
    with duckdb.connect(str(root / "full.duckdb")) as con:
        scored = workflow.score_records(files, questions, entries, con)
    buckets = {(s.question_id, s.contestant): s.bucket for s in scored}
    assert buckets["syn-trap", "baseline"] == "rnwc"
    assert buckets["syn-trap", "footnote"] == "caught"
    assert buckets["syn-control", "always_flag"] == "false_alarm"


def test_paid_runs_need_an_explicit_flag(project, capsys):
    _, run = project
    assert run("dev-run", "r1") == 1
    assert "--live" in capsys.readouterr().err


def test_every_command_has_help_and_a_handler():
    sub = next(a for a in _parser()._actions if a.dest == "command")
    assert len(sub.choices) >= 20
    assert all(p.get_default("fn") for p in sub.choices.values())


def test_the_shipped_config_is_complete_and_blocks_what_is_not_decided():
    cfg = load_config()
    assert [c["ticker"] for c in cfg["companies"]] == list(COMPANIES)
    assert cfg["budget"]["sealed_total_cap_usd"] is None
    assert workflow.run_settings(cfg).model == "claude-opus-5-5"
    if any(c["cik"] is None for c in cfg["companies"]):
        with pytest.raises(workflow.SetupError, match="cik"):
            workflow.companies(cfg)


def test_sealed_output_goes_to_gitignored_folders():
    paths = load_config()["paths"]
    for name in ("sealed_runs", "sealed_cassettes", "sealed_spend", "draft_key", "holdout"):
        assert "/sealed/" in paths[name], name
