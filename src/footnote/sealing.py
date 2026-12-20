"""Seals the test set and runs it once, on top of Cleanroom's lock, vault and guard (D29).

Order: seal() checks and seals the answer key and writes the lock. The owner commits and pushes
both records. run_sealed() refuses to start while preflight() returns any reason, runs the
contestants, and only then releases the key.

Three things Cleanroom leaves to the caller are handled here:
- Its clean-tree check ignores untracked files, so code that was never committed could run.
- It counts repeat runs but allows them, and a new lock starts a new count.
- Its vault record must be tracked by git, so it cannot sit next to the key in eval/sealed/.

Agents, tools and prompts must never import this module.
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

from cleanroom.guard import SealedRun, SealedRunError, sealed_run
from cleanroom.lock import Lock, LockMissingError, require_lock
from cleanroom.lock import seal as seal_lock
from cleanroom.provenance import file_sha256, git_state, is_tracked
from cleanroom.vault import VaultError, load_vault, release_answer_key, seal_answer_key

from footnote.config import ROOT
from footnote.holdout import HoldoutError, load_holdout
from footnote.ingest import SnapshotError, verify_checksums
from footnote.schema import RunRecord, load_questions, read_jsonl
from footnote.scoring import fragility, hypotheses, materiality
from footnote.scoring.agreement import key_mismatches, load_owner_labels
from footnote.scoring.key import cause_problems, load_answer_key
from footnote.scoring.split import check_pair

SEALED_DIRS = ("eval/sealed", "comparability/sealed")

SCORER_MODULES = (
    "types",
    "key",
    "materiality",
    "formula",
    "value",
    "comparability",
    "metrics",
    "hypotheses",
    "fragility",
    "agreement",
    "split",
)

# Code whose behavior decides a result. Reporting code is left out, so writing up the findings
# does not break the lock; the git commit recorded at the start of the run covers the rest.
SOURCES: dict[str, tuple[str, ...]] = {
    "scorer": (
        *(f"src/footnote/scoring/{m}.py" for m in SCORER_MODULES),
        "src/footnote/schema.py",
    ),
    "agents": ("src/footnote/agents/*.py",),
    "table_rule": ("src/footnote/references.py", "src/footnote/comparability.py"),
    "data_build": ("src/footnote/ingest.py", "src/footnote/clean.py", "src/footnote/checks.py"),
    "sealing": ("src/footnote/sealing.py",),
    "environment": ("pyproject.toml", "uv.lock"),
}

RULES: dict[str, Any] = {
    "H1": "supported if the baseline's RNWC rate on test traps is at least the threshold (D24)",
    "H1_threshold": str(hypotheses.H1_THRESHOLD),
    "H2": (
        "supported if, on in-table traps and against the baseline, footnote's RNWC rate is lower "
        "by at least the drop, its value accuracy is lower by at most the margin, and its "
        "false alarm rate on controls is higher by at most the margin (D25, D35)"
    ),
    "H2_margin_questions": hypotheses.MARGIN_QUESTIONS,
    "H2_drop_questions": hypotheses.H2_DROP_QUESTIONS,
    "H2_not_testable": "condition 1 cannot pass when the baseline's in-table RNWC count is below "
    "the drop; the verdict is then 'not supported (not testable)' (D120)",
    "H3": "descriptive counts only: footnote catches more held-out traps than the baseline (D35)",
    "materiality_threshold": materiality.THRESHOLD,
    "sensitivity_thresholds": [0.05, 0.20],
    "fragility_max_changes": fragility.MAX_CHANGES,
    "primary_view": "all questions, settled labels; undisputed and tier A and B views are extra",
    "report_order": [
        "H1",
        "H2",
        "footnote against the table rule",
        "false alarms on controls with table notes",
        "H3",
        "agreement and robustness",
        "sensitivity",
    ],
}


class SealingError(RuntimeError):
    """The test set cannot be sealed, run or opened. Each reason is in `reasons`."""

    def __init__(self, reasons: Iterable[str]) -> None:
        self.reasons = list(reasons)
        super().__init__("; ".join(self.reasons))


@dataclass(frozen=True)
class SealPlan:
    """What gets locked. Paths are relative to `root`."""

    settings: Mapping[str, Any]  # model, effort, max_tokens, max_turns
    prompts: Mapping[str, str]  # agents.prompts.prompt_hashes()
    tools: Mapping[str, str]  # contestant -> hash of its tool schemas
    samples: Mapping[str, int]  # contestant -> samples per question, references included
    bootstrap: Mapping[str, int]  # seed and n_boot
    root: Path = ROOT
    lock_dir: str = "eval/locks"
    vault_record: str = "eval/locks/answer_key_test.vault.json"
    test_key: str = "eval/sealed/answer_key_test.jsonl"
    test_questions: str = "eval/sealed/questions_test.jsonl"
    dev_key: str = "eval/answer_key_dev.jsonl"
    dev_questions: str = "eval/questions_dev.jsonl"
    split_record: str = "eval/split_record.json"
    owner_labels: str = "eval/sealed/owner_labels.jsonl"
    agreement_report: str = "eval/sealed/agreement.json"
    holdout: str = "comparability/sealed/holdout.yaml"
    frozen_table: tuple[str, ...] = (
        "comparability/companies.yaml",
        "src/footnote/references.py",
    )
    table_changes: Mapping[str, str] = field(default_factory=dict)  # commit -> decision id
    checksums_file: str = "data/checksums.sha256"
    agent_database: str = "data/agent.duckdb"
    attempts_log: str = "docs/sealed_attempts.md"
    sources: Mapping[str, Sequence[str]] = field(default_factory=lambda: dict(SOURCES))
    require_pushed: bool = True
    max_traps_per_cause: int = 4  # D121

    def path(self, name: str) -> Path:
        return self.root / getattr(self, name)


# ---------------------------------------------------------------- git checks


def _git(root: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=False
    )
    return r.returncode, r.stdout.strip()


def _lines(root: Path, *args: str) -> list[str]:
    code, out = _git(root, *args)
    if code:
        raise SealingError([f"git {args[0]} failed in {root}"])
    return out.splitlines()


def sealed_files_in_git(root: Path = ROOT, sealed_dirs: Sequence[str] = SEALED_DIRS) -> list[str]:
    """Sealed files that git tracks, ever tracked, could pick up, or holds under another name."""
    out = [f"sealed file is tracked by git: {f}" for f in _lines(root, "ls-files", *sealed_dirs)]
    for commit in _lines(root, "log", "--all", "--format=%h", "--", *sealed_dirs):
        out.append(f"commit {commit} contains a sealed file; it stays in history")
    blobs = {}
    for line in _lines(root, "ls-files", "-s"):
        meta, name = line.split("\t", 1)
        blobs[meta.split()[1]] = name
    for d in sealed_dirs:
        if _git(root, "check-ignore", "-q", f"{d}/x")[0] != 0:
            out.append(f"{d}/ is not gitignored")
        for f in sorted((root / d).rglob("*")):
            if f.is_file() and f.stat().st_size:
                copy = blobs.get(_lines(root, "hash-object", "--", str(f))[0])
                if copy:
                    out.append(f"{copy} is a tracked copy of sealed file {f.name}")
    return out


def table_before_questions(
    root: Path,
    table_paths: Sequence[str],
    question_paths: Sequence[str],
    changes: Mapping[str, str] | None = None,
) -> list[str]:
    """Reasons git cannot show the table was frozen before the first question (D34).

    Uses commit ancestry, not dates, because a commit's dates can be set by hand. A later table
    change is accepted only if `changes` maps its full commit hash to a decision entry.
    """
    if _git(root, "rev-parse", "--is-shallow-repository")[1] == "true":
        return ["git history is shallow, so commit order cannot be checked"]
    log = ("log", "--format=%H", "--topo-order")
    added = _lines(root, *log, "--reverse", "--diff-filter=A", "--", *question_paths)
    if not added:
        return ["no question file is committed, so the order cannot be shown"]
    first = added[0]
    out = []
    for path in table_paths:
        commits = _lines(root, *log, "--", path)
        if not commits:
            out.append(f"{path} is not committed")
        for c in commits:
            earlier = c != first and _git(root, "merge-base", "--is-ancestor", c, first)[0] == 0
            if not earlier and not (changes or {}).get(c):
                out.append(
                    f"{path} changed in {c[:10]}, not before the first question commit "
                    f"{first[:10]}, and no decision entry is recorded for it"
                )
    return out


# ---------------------------------------------------------------- the lock


def text_sha256(path: str | Path) -> str:
    """SHA-256 with LF line endings, so a Windows and a Linux checkout hash the same."""
    return sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _source_files(plan: SealPlan) -> dict[str, list[Path]]:
    out: dict[str, list[Path]] = {}
    for group, patterns in plan.sources.items():
        files: set[Path] = set()
        for pattern in patterns:
            found = [p for p in plan.root.glob(pattern) if p.is_file()]
            if not found:
                raise SealingError([f"nothing matches locked source {pattern}"])
            files.update(found)
        out[group] = sorted(files)
    return out


def _rel(plan: SealPlan, p: Path) -> str:
    return p.resolve().relative_to(plan.root.resolve()).as_posix()


def _agreement(plan: SealPlan) -> dict[str, Any]:
    return json.loads(plan.path("agreement_report").read_text(encoding="utf-8"))


def build_lock_config(plan: SealPlan) -> dict[str, Any]:
    """Everything fixed before the run. Holds hashes and counts only, so it can be committed."""
    needed = [
        "vault_record",
        "test_key",
        "test_questions",
        "split_record",
        "agreement_report",
        "holdout",
        "checksums_file",
        "agent_database",
    ]
    reasons = [f"missing: {getattr(plan, n)}" for n in needed if not plan.path(n).is_file()]
    reasons += [f"missing: {t}" for t in plan.frozen_table if not (plan.root / t).is_file()]
    reasons += [f"model setting {k} is not set" for k, v in plan.settings.items() if v is None]
    for name in ("settings", "prompts", "tools"):
        if not getattr(plan, name):
            reasons.append(f"nothing to lock for {name}")
    if not {"seed", "n_boot"} <= set(plan.bootstrap):
        reasons.append("bootstrap seed and n_boot are not set")
    if not {"baseline", "footnote"} <= set(plan.samples):
        reasons.append("samples must cover the baseline and footnote")
    if reasons:
        raise SealingError(reasons)
    vault = load_vault(plan.path("vault_record"))
    if vault.key_path.resolve() != plan.path("test_key").resolve():
        raise SealingError([f"{plan.vault_record} seals {vault.key_path}, not {plan.test_key}"])
    return {
        "lock_version": 1,
        "rules": RULES,
        "settings": dict(plan.settings),
        "samples": dict(plan.samples),
        "bootstrap": dict(plan.bootstrap),
        "prompts": dict(plan.prompts),
        "tools": dict(plan.tools),
        "sources": {
            group: {_rel(plan, f): text_sha256(f) for f in files}
            for group, files in _source_files(plan).items()
        },
        "table": {t: text_sha256(plan.root / t) for t in plan.frozen_table},
        "data": {
            "checksums_file": text_sha256(plan.path("checksums_file")),
            "agent_database": file_sha256(plan.path("agent_database")),
        },
        # The vault pins the key's raw bytes, so the other sealed files are hashed raw too.
        "sealed": {
            "answer_key_test": vault.sha256,
            "questions_test": file_sha256(plan.path("test_questions")),
            "holdout": file_sha256(plan.path("holdout")),
            "agreement_report": file_sha256(plan.path("agreement_report")),
        },
        "vault_record": text_sha256(plan.path("vault_record")),
        "split": json.loads(plan.path("split_record").read_text(encoding="utf-8")),
        "agreement": _agreement(plan)["summary"],
    }


def check_key(plan: SealPlan) -> list[str]:
    """Every check that has to read the test key. Runs once, before the vault closes."""
    paths = ["test_key", "test_questions", "dev_key", "dev_questions", "split_record"]
    paths += ["owner_labels", "agreement_report", "holdout"]
    if missing := [f"missing: {getattr(plan, n)}" for n in paths if not plan.path(n).is_file()]:
        return missing
    out: list[str] = []
    try:
        dev, test = load_answer_key(plan.path("dev_key")), load_answer_key(plan.path("test_key"))
        check_pair(load_questions(plan.path("dev_questions")), dev)
        check_pair(load_questions(plan.path("test_questions")), test)
        category = load_holdout(plan.path("holdout")).category
    except (ValueError, HoldoutError) as err:
        return [str(err)]
    entries = [*dev, *test]
    if shared := sorted({e.id for e in dev} & {e.id for e in test}):
        out.append(f"ids in both dev and test: {shared}")
    for e in entries:
        out += materiality.rederive(e)
        if not e.comparable and e.heldout != (category in e.required_categories):
            out.append(f"{e.id}: the held-out flag does not match the held-out category")
    out += cause_problems(entries, plan.max_traps_per_cause)
    if held := [e.id for e in dev if e.heldout]:
        out.append(f"held-out questions in dev: {held}")

    recorded = json.loads(plan.path("split_record").read_text(encoding="utf-8"))["sha256"]
    for name in ("test_key", "test_questions", "dev_key", "dev_questions"):
        p = plan.path(name)
        # Dev files are tracked, so a checkout may have changed their line endings.
        if recorded.get(p.name) not in (file_sha256(p), text_sha256(p)):
            out.append(f"{p.name} changed after the split was recorded")

    report = _agreement(plan)
    out += report["blocks"]
    out += key_mismatches(entries, load_owner_labels(plan.path("owner_labels")), report)
    return out


def seal(plan: SealPlan, note: str = "") -> Lock:
    """Check the key, seal it in the vault and write the lock. Then commit and push both records.

    Once the vault record exists the key is not read again; a later seal() only writes a new
    lock, for example after fixing the bug behind a written-up broken attempt.
    """
    reasons = sealed_files_in_git(plan.root)
    reasons += _attempt_reasons(plan)
    if not plan.path("vault_record").exists():
        reasons += check_key(plan)
    if reasons:
        raise SealingError(reasons)
    try:
        seal_answer_key(plan.path("test_key"), plan.path("vault_record"), note=note)
    except VaultError as err:
        raise SealingError([str(err)]) from err
    return seal_lock(build_lock_config(plan), plan.path("lock_dir"), note=note)


# ---------------------------------------------------------------- the one run


def attempts(plan: SealPlan) -> dict[str, dict[str, Any]]:
    """Every sealed attempt under any lock: run id -> lock, finished, results."""
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(plan.path("lock_dir").glob("*.uses.jsonl")):
        for u in read_jsonl(path):
            a = out.setdefault(u["run_id"], {"uses_file": path, "finished": False, "results": {}})
            if u.get("status") == "finished":
                a.update(finished=True, results=u.get("results", {}))
    return out


def _attempt_reasons(plan: SealPlan, run_id: str = "") -> list[str]:
    out = []
    log = plan.path("attempts_log")
    written = log.read_text(encoding="utf-8") if log.is_file() and is_tracked(log) else ""
    for old, a in attempts(plan).items():
        if a["finished"]:
            out.append(f"run {old} already finished; the test set is scored exactly once")
            continue
        if not is_tracked(a["uses_file"]):
            out.append(f"broken attempt {old}: commit {a['uses_file'].name} first")
        if old not in written:
            out.append(f"broken attempt {old} is not written up in a committed {plan.attempts_log}")
        if old == run_id:
            out.append(f"run id {run_id} was already used")
    return out


def preflight(plan: SealPlan, run_id: str, approval: str) -> list[str]:
    """Every reason the sealed run may not start. Empty means it may.

    Never parses the answer key or prints sealed content. `approval` is the owner's Checkpoint 3
    note, for example who approved what cost on which date.
    """
    root = plan.root
    if _git(root, "rev-parse", "--verify", "HEAD")[0]:
        return [f"{root} is not a git repository with a commit"]
    out = []
    if not run_id.strip():
        out.append("run_id is empty")
    if not approval.strip():
        out.append("the owner's Checkpoint 3 approval is not recorded")
    if git_state(root)["dirty"] is not False:
        out.append("tracked files have uncommitted changes")
    stray = _lines(root, "ls-files", "--others", "--exclude-standard", "src", "configs")
    if stray:
        out.append(f"code or config that is not in git: {stray}")
    if plan.require_pushed and not _lines(root, "branch", "-r", "--contains", "HEAD"):
        out.append("the current commit is not pushed, so nobody else can date the lock")
    out += sealed_files_in_git(root)
    out += table_before_questions(
        root, plan.frozen_table, [plan.dev_questions, plan.split_record], plan.table_changes
    )
    try:
        verify_checksums(plan.path("checksums_file"), root)
    except (SnapshotError, OSError) as err:
        out.append(f"data snapshot: {err}")
    out += _attempt_reasons(plan, run_id)

    record = plan.path("vault_record")
    try:
        vault = load_vault(record)
        if not is_tracked(record):
            out.append(f"{plan.vault_record} is not committed")
        if not vault.key_path.is_file():
            out.append("the sealed answer key file is missing")
        elif file_sha256(vault.key_path) != vault.sha256:
            out.append("the answer key changed after it was sealed")
    except VaultError as err:
        out.append(str(err))
    try:
        config = build_lock_config(plan)
        out += [f"agreement: {b}" for b in _agreement(plan)["blocks"]]
        lock = require_lock(config, plan.path("lock_dir"))
        if not is_tracked(lock.path):
            out.append(f"lock {lock.path.name} is not committed")
    except SealingError as err:
        out += err.reasons
    except LockMissingError:
        out.append("no lock matches the current code, settings and files" + _lock_diff(plan))
    except VaultError:
        pass  # already reported above
    return out


def _lock_diff(plan: SealPlan) -> str:
    """Which parts differ from the newest lock, to say what changed since sealing."""
    stored = [
        json.loads(p.read_text(encoding="utf-8")) for p in plan.path("lock_dir").glob("*.lock.json")
    ]
    if not stored:
        return "; nothing has been sealed yet"
    old = max(stored, key=lambda s: s["sealed_utc"])["config"]
    new = json.loads(json.dumps(build_lock_config(plan)))
    return f"; changed since the last lock: {sorted(k for k in new if new[k] != old.get(k))}"


def check_coverage(plan: SealPlan, results: Sequence[Path]) -> list[str]:
    """Every contestant answered every test question the locked number of times, once each."""
    ids = {q.id for q in load_questions(plan.path("test_questions"))}
    records = [RunRecord.from_dict(d) for p in results for d in read_jsonl(p)]
    seen = Counter((r.contestant, r.question_id, r.sample) for r in records)
    out = [f"recorded twice: {k}" for k, n in seen.items() if n > 1]
    got = Counter((c, q) for c, q, _ in seen)
    want = {(c, q): n for c, n in plan.samples.items() for q in ids}
    for pair in sorted(want.keys() | got.keys()):
        if got[pair] != want.get(pair, 0):
            out.append(f"{pair[0]} on {pair[1]}: {got[pair]} samples, expected {want.get(pair, 0)}")
    return out


@dataclass(frozen=True)
class SealedResult:
    run_id: str
    run_number: int
    git_commit: str
    results: tuple[Path, ...]
    answer_key: bytes = field(repr=False)


def run_sealed(
    plan: SealPlan,
    run_fn: Callable[[SealedRun], Path | Sequence[Path]],
    run_id: str,
    approval: str,
) -> SealedResult:
    """Run the sealed test once. `run_fn` writes the run records and returns their path or paths.

    If `run_fn` raises or leaves answers out, the attempt stays recorded as started, counts, and
    the key stays sealed. It must then be written up in the attempts log before another try.
    """
    if reasons := preflight(plan, run_id, approval):
        raise SealingError(reasons)
    previous = len(attempts(plan))
    config, lock_dir = build_lock_config(plan), plan.path("lock_dir")
    try:
        with sealed_run(config, lock_dir, run_id, approval=approval, earlier=previous) as run:
            made = run_fn(run)
            results = (Path(made),) if isinstance(made, str | Path) else tuple(map(Path, made))
            if problems := check_coverage(plan, results):
                raise SealingError(["the run is incomplete", *problems])
            run.finish(results={_rel(plan, p): file_sha256(p) for p in results})
    except SealedRunError as err:
        raise SealingError([str(err)]) from err
    return SealedResult(
        run_id, previous + 1, run.git_commit, results, answer_key=release_key(plan, run_id)
    )


def release_key(plan: SealPlan, run_id: str) -> bytes:
    """The test key's bytes, for scoring a finished run. Logged on every call.

    Refuses if the scorer or anything else in the lock changed, or if the recorded answers did.
    """
    a = attempts(plan).get(run_id)
    if a is None or not a["finished"]:
        raise SealingError([f"run {run_id} has not finished, so the answer key stays sealed"])
    changed = [
        f"{rel} changed after the run"
        for rel, digest in a["results"].items()
        if not (plan.root / rel).is_file() or file_sha256(plan.root / rel) != digest
    ]
    if changed or not a["results"]:
        raise SealingError(changed or [f"run {run_id} recorded no results"])
    try:
        lock = require_lock(build_lock_config(plan), plan.path("lock_dir"))
        if lock.uses_path != a["uses_file"]:
            raise SealingError([f"run {run_id} was made under a different lock"])
        return release_answer_key(plan.path("vault_record"), lock.path, lock.uses_path, run_id)
    except LockMissingError:
        raise SealingError(
            ["the code, settings or files are not the locked ones" + _lock_diff(plan)]
        ) from None
    except VaultError as err:
        raise SealingError([str(err)]) from err
