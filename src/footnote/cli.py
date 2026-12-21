"""Command line entry point: `uv run footnote <command>`.

Commands are listed in the order the project uses them. Each refuses to run until the owner's
part of the step before it is done.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import httpx

from footnote import checks, clean, holdout, sealing, workflow
from footnote.agents.harness import RunHalted, estimate_cost
from footnote.agents.llm import CassetteMismatch, ReplayClient, SpendGuard
from footnote.agents.sandbox import SandboxError, build_agent_db
from footnote.comparability import (
    TableError,
    load_table,
    parse_table,
    read_yaml,
    unknown_accessions,
)
from footnote.config import DEFAULT_CONFIG, load_config, repo_path
from footnote.ingest import (
    SnapshotError,
    connect,
    download_snapshot,
    load_raw_facts,
    resolve_ciks,
    verify_checksums,
    write_checksums,
)
from footnote.labeler import prompt as labeler_prompt
from footnote.labeler import runner as labeler_runner
from footnote.schema import RunRecord, load_questions, read_jsonl
from footnote.scoring import agreement, materiality, report
from footnote.scoring.key import cause_problems, load_answer_key
from footnote.scoring.metrics import Bootstrap
from footnote.scoring.split import split_files
from footnote.sec import MissingUserAgentError, SecClient, user_agent_from_env

EXPECTED = (
    workflow.SetupError,
    MissingUserAgentError,
    SnapshotError,
    clean.CleanError,
    checks.CheckError,
    TableError,
    holdout.HoldoutError,
    SandboxError,
    RunHalted,
    CassetteMismatch,
    labeler_runner.LabelerError,
    sealing.SealingError,
    FileNotFoundError,
    FileExistsError,
    ValueError,
)


def _path(cfg: dict, name: str) -> Path:
    return repo_path(cfg["paths"][name])


@contextmanager
def _database(cfg: dict):
    path = repo_path(cfg["database"]["path"])
    if not path.is_file():
        raise workflow.SetupError("no database yet: run `footnote download`, then `footnote load`")
    con = connect(path)
    try:
        yield con
    finally:
        con.close()


def _client(cfg: dict) -> SecClient:
    sec = cfg["sec"]
    return SecClient(
        user_agent_from_env(),
        min_seconds_between_requests=sec["min_seconds_between_requests"],
        max_retries=sec["max_retries"],
        timeout_seconds=sec["timeout_seconds"],
    )


# ---------------------------------------------------------------- data (days 1 and 2)


def cmd_ciks(cfg: dict, args: argparse.Namespace) -> None:
    tickers = [c["ticker"] for c in cfg["companies"]]
    with _client(cfg) as client:
        doc = json.loads(client.get_bytes(cfg["sec"]["tickers_url"]))
    for ticker, cik in resolve_ciks(doc, tickers).items():
        title = next(r["title"] for r in doc.values() if r["ticker"].upper() == ticker)
        print(f"{ticker}\t{cik}\t{title}")


def cmd_download(cfg: dict, args: argparse.Namespace) -> None:
    ciks = [c["cik"] for c in cfg["companies"]]
    if any(c is None for c in ciks):
        raise workflow.SetupError("CIKs are not set. Run `footnote ciks` and record them first")
    date = cfg["snapshot"]["freeze_date"]
    if not date:
        raise workflow.SetupError("snapshot.freeze_date is not set in the config")
    raw_dir = repo_path(cfg["snapshot"]["raw_dir"])
    with _client(cfg) as client:
        files = download_snapshot(
            client, [int(c) for c in ciks], raw_dir, str(date), cfg["sec"]["companyfacts_url"]
        )
    write_checksums(files, repo_path(cfg["snapshot"]["checksums_file"]))
    for f in files:
        print(f"wrote {f.relative_to(repo_path('.'))} ({f.stat().st_size:,} bytes)")


def cmd_verify(cfg: dict, args: argparse.Namespace) -> None:
    entries = verify_checksums(repo_path(cfg["snapshot"]["checksums_file"]))
    print(f"ok: {len(entries)} snapshot files match their checksums")


def cmd_load(cfg: dict, args: argparse.Namespace) -> None:
    entries = verify_checksums(repo_path(cfg["snapshot"]["checksums_file"]))
    con = connect(repo_path(cfg["database"]["path"]))
    try:
        for rel in sorted(entries):
            r = load_raw_facts(con, repo_path(rel))
            print(
                f"{r.source_file}: {r.facts_in_file:,} facts, {r.rows_inserted:,} inserted, "
                f"{r.new_accessions} new accessions, {r.skipped_accessions} already stored"
            )
        total = con.execute("SELECT count(*) FROM raw_facts").fetchone()[0]
        print(f"raw_facts now has {total:,} rows")
    finally:
        con.close()


def cmd_profile(cfg: dict, args: argparse.Namespace) -> None:
    companies, candidates = workflow.companies(cfg, need_tags=False), cfg["candidate_tags"]
    with _database(cfg) as con:
        print(clean.format_profile(clean.profile_tags(con, companies, candidates)))
        print()
        print(checks.format_findings(checks.data_questions(con, companies, candidates)))


def cmd_build(cfg: dict, args: argparse.Namespace) -> None:
    allow = _path(cfg, "allowlist")
    entries = checks.load_allowlist(allow) if allow.is_file() else ()
    with _database(cfg) as con:
        for b in checks.build_and_check(con, workflow.companies(cfg), entries):
            print(
                f"{b.company:<5} {b.metric:<19} {b.tag or 'not reported'}: "
                f"{b.reported} reported, {b.derived} derived, {b.first} to {b.last}"
            )
    print("every data check passed. Next: `footnote reconcile`")


def cmd_reconcile(cfg: dict, args: argparse.Namespace) -> None:
    path = _path(cfg, "reconciliation")
    with _database(cfg) as con:
        if not path.is_file():
            proposals = checks.propose_reconciliation(con)
            path.write_text(
                checks.reconciliation_template(proposals), encoding="utf-8", newline="\n"
            )
            print(checks.format_proposals(proposals, show_values=False))
            print(f"\nwrote {path}. Type each figure from the filing, then run this again.")
            return
        allow = _path(cfg, "allowlist")
        checks.run_checks(
            con,
            workflow.companies(cfg),
            checks.load_allowlist(allow) if allow.is_file() else (),
            checks.load_reconciliation(path),
        )
    print("ok: every hand-checked value matches")


def cmd_agent_db(cfg: dict, args: argparse.Namespace) -> None:
    rows = build_agent_db(repo_path(cfg["database"]["path"]), _path(cfg, "agent_db"))
    print(f"wrote {cfg['paths']['agent_db']} with {rows} rows of clean_quarterly and nothing else")


# ---------------------------------------------------------------- table (day 3a)


def cmd_table_check(cfg: dict, args: argparse.Namespace) -> None:
    final = _path(cfg, "table")
    table = (
        load_table(final) if final.is_file() else parse_table(read_yaml(_path(cfg, "table_draft")))
    )
    print(f"ok: {len(table.companies)} companies, {len(table.fields)} fields each")
    if not final.is_file():
        for line in holdout.shared_evidence(table):
            print(f"review: {line}")
    if repo_path(cfg["database"]["path"]).is_file():
        ciks = {t: c["cik"] for t, c in workflow.companies(cfg, need_tags=False).items()}
        with _database(cfg) as con:
            known = {
                t: {
                    a
                    for (a,) in con.execute(
                        "SELECT accn FROM raw_facts WHERE cik = ?", [cik]
                    ).fetchall()
                }
                for t, cik in ciks.items()
            }
        for line in unknown_accessions(table, known):
            print(f"check by hand, not in the snapshot: {line}")


def cmd_draw_announce(cfg: dict, args: argparse.Namespace) -> None:
    reasons = {"dropped": {}, "excluded": {}}
    for kind in reasons:
        for item in getattr(args, kind):
            category, sep, why = item.partition("=")
            if not sep:
                raise ValueError(f"--{kind} needs category=reason, got {item!r}")
            reasons[kind][category] = why
    record = holdout.announce_draw(
        _path(cfg, "table_draft"), _path(cfg, "draw"), datetime.fromisoformat(args.at), **reasons
    )
    print(f"announced beacon round {record['round']}, due {record['round_time_utc']}")
    print(f"commit and push {cfg['paths']['draw']} before then, and then run `footnote draw-split`")


def cmd_draw_split(cfg: dict, args: argparse.Namespace) -> None:
    plan = json.loads(_path(cfg, "draw").read_text(encoding="utf-8"))
    reply = httpx.get(holdout.BEACON_URL.format(round=plan["round"]), timeout=30)
    reply.raise_for_status()
    hashes = holdout.split_draft(
        _path(cfg, "table_draft"),
        _path(cfg, "draw"),
        reply.json(),
        _path(cfg, "table"),
        _path(cfg, "holdout"),
    )
    for name, digest in hashes.items():
        print(f"{name}\t{digest}")


# ---------------------------------------------------------------- questions and labels (day 3b)


def _draft(cfg: dict):
    questions = load_questions(_path(cfg, "draft_questions"))
    return questions, load_answer_key(_path(cfg, "draft_key"), questions)


def cmd_key_check(cfg: dict, args: argparse.Namespace) -> None:
    _, entries = _draft(cfg)
    problems = [p for e in entries for p in materiality.rederive(e)]
    problems += cause_problems(entries, cfg["key"]["max_traps_per_cause"])
    if problems:
        raise ValueError("the draft key has problems:\n- " + "\n- ".join(problems))
    traps = [e for e in entries if not e.comparable]
    print(
        f"ok: {len(entries)} labels rederived. {len(traps)} traps "
        f"({sum(e.heldout for e in traps)} held out), {len(entries) - len(traps)} controls, "
        f"tiers {', '.join(f'{t}: {sum(e.tier == t for e in entries)}' for t in 'ABC')}"
    )
    causes = Counter(e.cause for e in traps)
    print(
        f"{len(causes)} distinct causes among the traps: "
        + ", ".join(f"{c} {n}" for c, n in sorted(causes.items()))
    )
    for e in traps:
        d = e.difference
        if d.kind == "size" and d.size < materiality.THRESHOLD:
            print(f"review: {e.id} is a trap only because the direction changes")


def _owner_labels(cfg: dict) -> Path:
    return _path(cfg, "draft_key").with_name("owner_labels.jsonl")


def cmd_freeze_labels(cfg: dict, args: argparse.Namespace) -> None:
    cmd_key_check(cfg, args)
    agreement.snapshot_owner_labels(_draft(cfg)[1], _owner_labels(cfg))
    print("froze your first labels. The blind labeler may run now")


def cmd_label(cfg: dict, args: argparse.Namespace) -> None:
    if not _owner_labels(cfg).is_file():
        raise workflow.SetupError("run `footnote freeze-labels` first, so yours cannot follow its")
    c = cfg["labeler"]
    if unset := [k for k, v in c.items() if v is None]:
        raise workflow.SetupError(f"labeler settings not chosen yet: {unset}")
    labeler = labeler_runner.LabelerConfig(
        Path(c["weights_path"]),
        c["weights_sha256"],
        c["model_name"],
        c["source_url"],
        base_url=c["base_url"],
    )
    questions, out = load_questions(_path(cfg, "draft_questions")), _path(cfg, "labeler_out")
    first = out / "labeler_b.jsonl"
    if args.rerun and not first.is_file():
        raise workflow.SetupError("--rerun compares with a finished first run; run `label` first")
    if args.limit:  # a timing pilot on the first questions (D123)
        run, out = questions[: args.limit], out / f"pilot-{args.limit}"
    elif args.rerun:  # the same run again, to count changed labels (D117)
        run, out = questions, out / "rerun"
    else:
        run = questions
    labels, manifest = labeler_runner.run_labeler(
        run, labeler_prompt.load_notes(_path(cfg, "filing_notes")), labeler, out
    )
    print(f"{manifest['n_labels']} of {manifest['n_questions']} questions labeled")
    if args.limit:
        each = manifest["seconds"] / max(1, manifest["n_questions"])
        hours = each * len(questions) / 3600
        print(f"{each:.0f} seconds a question, so about {hours:.1f} hours for all {len(questions)}")
    if args.rerun:
        changed = labeler_runner.rerun_differences(agreement.load_labels(first), labels)
        (out / "rerun_differences.json").write_text(
            json.dumps({"changed": changed, "of": len(questions)}, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"{len(changed)} of {len(questions)} labels changed on the rerun: {changed}")


def cmd_agree(cfg: dict, args: argparse.Namespace) -> None:
    settled = _path(cfg, "settlements")
    rows = read_jsonl(settled) if settled.is_file() else []
    result = agreement.compare_labels(
        agreement.load_owner_labels(_owner_labels(cfg)),
        agreement.load_labels(_path(cfg, "labeler_out") / "labeler_b.jsonl"),
        [agreement.Settlement.from_dict(d) for d in rows],
        round=args.round,
    )
    print(json.dumps(result.summary(), indent=2))
    for d in result.disagreements:
        print(f"{d.id}: {d.kind}, {'settled' if d.settlement else 'NOT SETTLED'}")
    if blocks := result.blocks():
        raise ValueError("sealing is blocked: " + "; ".join(blocks))
    agreement.write_report(result, _path(cfg, "draft_key").with_name("agreement.json"))
    print("no block. Update the draft key with the settled labels, then run `footnote split`")


def cmd_split(cfg: dict, args: argparse.Namespace) -> None:
    if not _path(cfg, "draft_key").with_name("agreement.json").is_file():
        raise workflow.SetupError("settle every disagreement first (`footnote agree`)")
    if cfg["split"]["seed"] is None:
        raise workflow.SetupError("split.seed is not set in the config")
    split = split_files(
        _path(cfg, "draft_questions"),
        _path(cfg, "draft_key"),
        dev_dir=repo_path("eval"),
        sealed_dir=repo_path("eval/sealed"),
        record_path=repo_path("eval/split_record.json"),
        seed=cfg["split"]["seed"],
        n_dev=cfg["split"]["n_dev"],
    )
    print(f"{len(split.dev)} dev and {len(split.test)} test questions, draw {split.draws}")


# ---------------------------------------------------------------- dev runs (days 4 and 5)


def cmd_dev_run(cfg: dict, args: argparse.Namespace) -> None:
    questions = load_questions(_path(cfg, "dev_questions"))
    table = load_table(_path(cfg, "table"))
    cassette = _path(cfg, "dev_cassettes") / f"{args.run_id}.jsonl"
    cap = cfg["budget"]["dev_total_cap_usd"]
    if args.replay:
        client = ReplayClient(cassette)
    elif args.live:
        client = workflow.live_client(
            cfg,
            args.run_id,
            cassette=cassette,
            spend_log=_path(cfg, "dev_spend"),
            total_cap_usd=cap,
        )
    else:
        raise workflow.SetupError(f"choose --replay (free) or --live (paid, stops at {cap} USD)")
    data = {"agent_db": _path(cfg, "agent_db"), "table": _path(cfg, "table")}
    runs_dir = _path(cfg, "dev_runs") / ("replay" if args.replay else "")
    with workflow.open_toolsets(data["agent_db"], table, cfg["sandbox"]) as tools:
        paths = workflow.run_contestants(
            questions,
            table,
            tools,
            client,
            workflow.run_settings(cfg),
            args.samples,
            run_id=args.run_id,
            runs_dir=runs_dir,
            stamp=workflow.provenance(cfg, data),
            on_record=lambda r: print(
                f"{r.question_id} {r.contestant} {r.sample}: {r.status}, {r.cost_usd:.3f} USD"
            ),
        )
    for p in paths:
        print(f"wrote {p}")


def cmd_dev_report(cfg: dict, args: argparse.Namespace) -> None:
    runs = _path(cfg, "dev_runs")
    questions = load_questions(_path(cfg, "dev_questions"))
    entries = load_answer_key(_path(cfg, "dev_key"), questions)
    with _database(cfg) as con:
        scored = workflow.score_records(
            [runs / f"{args.run_id}.jsonl", runs / f"{args.run_id}.references.jsonl"],
            questions,
            entries,
            con,
        )
    text = workflow.report_for(
        entries,
        scored,
        run_kind="dev",
        boot=Bootstrap(**cfg["scoring"]["bootstrap"]),
        provenance={"code": workflow.dirty_note()},
    )
    print(f"wrote {report.write_report(text, _path(cfg, 'artifacts') / f'{args.run_id}.md')}")


def cmd_estimate(cfg: dict, args: argparse.Namespace) -> None:
    rows = read_jsonl(_path(cfg, "dev_runs") / f"{args.run_id}.jsonl")
    e = estimate_cost([RunRecord.from_dict(d) for d in rows], args.questions, args.samples)
    print(
        f"{e.answers} answers, projected from {e.observed} dev answers: "
        f"about {e.expected_usd} USD, up to {e.high_usd} USD if all cost as much as the dearest"
    )
    if e.needs_approval:
        print("this is over 5 USD, so the owner must approve it first")


def cmd_spend(cfg: dict, args: argparse.Namespace) -> None:
    guard = SpendGuard(_path(cfg, "dev_spend"), cfg["budget"]["dev_total_cap_usd"], 1.0)
    print(f"dev: {guard.spent():.2f} of {guard.total_cap:.2f} USD")


# ---------------------------------------------------------------- the sealed run (days 5 and 6)


def cmd_seal(cfg: dict, args: argparse.Namespace) -> None:
    lock = sealing.seal(workflow.seal_plan(cfg), note=args.note)
    print(f"sealed as {lock.path.name}. Commit and push eval/locks/ before the run")


def cmd_preflight(cfg: dict, args: argparse.Namespace) -> None:
    reasons = sealing.preflight(workflow.seal_plan(cfg), args.run_id, args.approval)
    if cfg["budget"]["sealed_total_cap_usd"] is None:
        reasons.append("budget.sealed_total_cap_usd is not set")
    if reasons:
        raise sealing.SealingError(reasons)
    print("ready: nothing blocks the sealed run")


def cmd_sealed_run(cfg: dict, args: argparse.Namespace) -> None:
    cmd_preflight(cfg, args)
    plan = workflow.seal_plan(cfg)
    questions = load_questions(plan.path("test_questions"))
    table = load_table(_path(cfg, "table"))
    client = workflow.live_client(
        cfg,
        args.run_id,
        cassette=_path(cfg, "sealed_cassettes") / f"{args.run_id}.jsonl",
        spend_log=_path(cfg, "sealed_spend"),
        total_cap_usd=cfg["budget"]["sealed_total_cap_usd"],
    )
    data = {"agent_db": _path(cfg, "agent_db"), "table": _path(cfg, "table")}

    def run(_):
        with workflow.open_toolsets(data["agent_db"], table, cfg["sandbox"]) as tools:
            return workflow.run_contestants(
                questions,
                table,
                tools,
                client,
                workflow.run_settings(cfg),
                cfg["agents"]["samples"],
                run_id=args.run_id,
                runs_dir=_path(cfg, "sealed_runs"),
                stamp=workflow.provenance(cfg, data),
                sealed=True,
            )

    result = sealing.run_sealed(plan, run, args.run_id, args.approval)
    print(f"sealed run {result.run_id} finished. Commit eval/locks/, then `footnote findings`")


def cmd_findings(cfg: dict, args: argparse.Namespace) -> None:
    plan = workflow.seal_plan(cfg)
    key = sealing.release_key(plan, args.run_id)
    questions = load_questions(plan.path("test_questions"))
    entries = load_answer_key(key, questions)
    attempt = sealing.attempts(plan)[args.run_id]
    results = [plan.root / rel for rel in attempt["results"]]
    summary = json.loads(plan.path("agreement_report").read_text(encoding="utf-8"))["summary"]
    uses = [u for u in read_jsonl(attempt["uses_file"]) if u["run_id"] == args.run_id]
    with _database(cfg) as con:
        scored = workflow.score_records(results, questions, entries, con)
    text = workflow.report_for(
        entries,
        scored,
        run_kind="sealed",
        boot=Bootstrap(**cfg["scoring"]["bootstrap"]),
        heldout_category=holdout.load_holdout(_path(cfg, "holdout")).category,
        agreement=workflow.agreement_lines(summary),
        provenance=workflow.sealed_provenance(plan, cfg, uses[0]["git_commit"], results),
    )
    print(f"wrote {report.write_report(text, repo_path('docs/findings.md'))}")


# ---------------------------------------------------------------- parser


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="footnote")
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, fn, help_: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    add("ciks", cmd_ciks, "look up CIKs from SEC's ticker file")
    add("download", cmd_download, "download the frozen snapshot and record checksums")
    add("verify", cmd_verify, "check the snapshot against its checksums")
    add("load", cmd_load, "load the snapshot into raw_facts")
    add("profile", cmd_profile, "show which standard tags each company uses")
    add("build", cmd_build, "build clean_quarterly and run every data check")
    add("reconcile", cmd_reconcile, "write the hand-check template, or check the filled one")
    add("agent-db", cmd_agent_db, "copy clean_quarterly into the agents' sandbox database")

    add("table-check", cmd_table_check, "validate the comparability table or its draft")
    p = add("draw-announce", cmd_draw_announce, "fix the draft and name a future beacon round")
    p.add_argument("--at", required=True, help="time of the draw, like 2027-01-05T18:00:00-08:00")
    p.add_argument("--dropped", action="append", default=[], metavar="CATEGORY=REASON")
    p.add_argument("--excluded", action="append", default=[], metavar="CATEGORY=REASON")
    add("draw-split", cmd_draw_split, "run the announced draw and write the two table files")

    add("key-check", cmd_key_check, "validate the draft key and rederive every label")
    add("freeze-labels", cmd_freeze_labels, "freeze the owner's labels before the blind labeler")
    p = add("label", cmd_label, "run the blind open-weight labeler on this machine")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--limit", type=int, help="time a pilot on the first N questions")
    which.add_argument("--rerun", action="store_true", help="run again and count changed labels")
    p = add("agree", cmd_agree, "compare the two sets of labels")
    p.add_argument("--round", type=int, default=1)
    add("split", cmd_split, "draw the dev and test sets, after settlement")

    p = add("dev-run", cmd_dev_run, "run both agents and the references on the dev questions")
    p.add_argument("run_id")
    p.add_argument("--samples", type=int, default=1)
    how = p.add_mutually_exclusive_group()
    how.add_argument("--live", action="store_true", help="call the API; costs money")
    how.add_argument("--replay", action="store_true", help="replay the recorded cassette; free")
    p = add("dev-report", cmd_dev_report, "score a dev run into artifacts/, never a finding")
    p.add_argument("run_id")
    p = add("estimate", cmd_estimate, "project the sealed run's cost from a dev run")
    p.add_argument("run_id")
    p.add_argument("--questions", type=int, default=26)
    p.add_argument("--samples", type=int, default=3)
    add("spend", cmd_spend, "show dev spending against its cap")

    p = add("seal", cmd_seal, "seal the answer key and write the lock")
    p.add_argument("--note", default="")
    for name, fn, help_ in (
        ("preflight", cmd_preflight, "list every reason the sealed run may not start"),
        ("sealed-run", cmd_sealed_run, "run the sealed test once; costs money"),
    ):
        p = add(name, fn, help_)
        p.add_argument("run_id")
        p.add_argument("--approval", required=True, help="who approved what cost, and when")
    p = add("findings", cmd_findings, "open the key and write docs/findings.md")
    p.add_argument("run_id")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        args.fn(load_config(args.config), args)
    except EXPECTED as e:
        print(f"{args.command}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
