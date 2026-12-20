"""Tests for sealing and the one sealed run, in throwaway git repositories. All synthetic."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from cleanroom.provenance import file_sha256

import footnote.agents
from footnote import sealing
from footnote.labeler.prompt import Label
from footnote.schema import Question, RunRecord
from footnote.scoring.agreement import (
    Settlement,
    compare_labels,
    snapshot_owner_labels,
    write_report,
)
from footnote.scoring.key import load_answer_key
from footnote.scoring.types import Citation, Difference, KeyEntry
from footnote.sealing import (
    SealingError,
    SealPlan,
    build_lock_config,
    preflight,
    release_key,
    run_sealed,
    seal,
    sealed_files_in_git,
    table_before_questions,
)

ACC = "0000000001-25-000001"
QUOTE = Citation(ACC, "Synthetic note", "Synthetic quote.")
OK = "owner approved, synthetic"


def git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return r.stdout.strip()


def commit(root: Path, message: str = "x") -> str:
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", message)
    git(root, "push", "-q", "origin", "HEAD:main")
    return git(root, "rev-parse", "HEAD")


def put(root: Path, name: str, text: str) -> Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def rows(items) -> str:
    return "".join(json.dumps(asdict(x)) + "\n" for x in items)


def entry(i: str, *cats: str, heldout=False) -> KeyEntry:
    diff = Difference("categorical", cats) if cats else Difference("none")
    cause = f"XYZ.{cats[0]}" if cats else ""
    return KeyEntry(
        i, not cats, cats, (), heldout, False, diff, (QUOTE,), "Synthetic.", "A", cause=cause
    )


def question(i: str) -> Question:
    return Question(i, f"Synthetic {i}", ("AFRM", "PYPL"), ("revenue",), ("CY2025Q2",))


DEV = [entry("q1", "revenue_basis"), entry("q2")]
TEST = [entry("q3", "revenue_basis"), entry("q4"), entry("q5", "revenue_composition", heldout=True)]


def build(tmp_path: Path) -> SealPlan:
    """A small repository in the state it has just before sealing."""
    root, remote = tmp_path / "repo", tmp_path / "remote.git"
    root.mkdir()
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(root, "init", "-q", "-b", "main")
    for k, v in (
        ("user.name", "Test"),
        ("user.email", "test@example.com"),
        ("core.autocrlf", "false"),
        ("commit.gpgsign", "false"),
    ):
        git(root, "config", k, v)
    git(root, "remote", "add", "origin", str(remote))

    ignored = "eval/sealed/\ncomparability/sealed/\ndata/*\n!data/checksums.sha256\n"
    put(root, ".gitignore", ignored)
    put(root, "comparability/companies.yaml", "synthetic: table\n")
    put(root, "src/rule.py", "RULE = 1\n")
    snapshot = put(root, "data/raw.json", "{}")
    put(root, "data/checksums.sha256", f"{file_sha256(snapshot)}  data/raw.json\n")
    put(root, "data/agent.duckdb", "synthetic database")
    put(root, "comparability/sealed/holdout.yaml", "synthetic: held out\n")
    commit(root, "table")

    paths = {}
    for side, entries, folder in (("dev", DEV, "eval"), ("test", TEST, "eval/sealed")):
        name = f"questions_{side}.jsonl"
        paths[name] = put(root, f"{folder}/{name}", rows(question(e.id) for e in entries))
        name = f"answer_key_{side}.jsonl"
        paths[name] = put(root, f"{folder}/{name}", rows(entries))
    hashes = {name: file_sha256(p) for name, p in paths.items()}
    put(root, "eval/split_record.json", json.dumps({"seed": 1, "sha256": hashes}))
    owner = snapshot_owner_labels([*DEV, *TEST], root / "eval/sealed/owner_labels.jsonl")
    blind = [
        Label(o.id, o.comparable, o.categories, "p", ACC, True, None, "Synthetic.") for o in owner
    ]
    write_report(compare_labels(owner, blind), root / "eval/sealed/agreement.json")
    commit(root, "questions")
    return SealPlan(
        settings={"model": "synthetic", "effort": "high", "max_tokens": 10, "max_turns": 2},
        prompts={"system_baseline": "a"},
        tools={"baseline": "b", "footnote": "c"},
        samples={"baseline": 2, "footnote": 2, "never_flag": 1},
        bootstrap={"seed": 1, "n_boot": 10_000},
        root=root,
        frozen_table=("comparability/companies.yaml", "src/rule.py"),
        sources={"scorer": ["src/*.py"]},
    )


@pytest.fixture(autouse=True, scope="module")
def synthetic_holdout():
    with pytest.MonkeyPatch.context() as m:
        held = SimpleNamespace(category="revenue_composition")
        m.setattr(sealing, "load_holdout", lambda path: held)
        yield


@pytest.fixture(scope="module")
def templates(tmp_path_factory) -> dict[str, SealPlan]:
    """Both starting states, built once and copied for each test because git is slow."""
    before = build(tmp_path_factory.mktemp("before"))
    after = copy_of(before, tmp_path_factory.mktemp("after") / "x")
    seal(after)
    commit(after.root, "lock")
    return {"plan": before, "ready": after}


def copy_of(plan: SealPlan, target: Path) -> SealPlan:
    shutil.copytree(plan.root.parent, target)
    git(target / "repo", "remote", "set-url", "origin", str(target / "remote.git"))
    return replace(plan, root=target / "repo")


@pytest.fixture
def plan(templates, tmp_path) -> SealPlan:
    """Ready to seal."""
    return copy_of(templates["plan"], tmp_path / "copy")


@pytest.fixture
def ready(templates, tmp_path) -> SealPlan:
    """Sealed, committed and pushed."""
    return copy_of(templates["ready"], tmp_path / "copy")


def runner(plan: SealPlan, skip: int = 0, seen: list | None = None):
    """A run function that writes a complete set of synthetic records, less `skip` of them."""

    def run_fn(run) -> Path:
        if seen is not None:
            seen.append(run.run_id)
        records = [
            RunRecord(run.run_id, who, e.id, s, "timeout")
            for who, n in plan.samples.items()
            for e in TEST
            for s in range(n)
        ]
        text = "".join(json.dumps(r.to_dict()) + "\n" for r in records[skip:])
        return put(plan.root, f"eval/runs/{run.run_id}.jsonl", text)

    return run_fn


def reasons(plan, run_id="r1", approval=OK) -> str:
    return " | ".join(preflight(plan, run_id, approval))


# ---------------------------------------------------------------- the whole path


def test_a_clean_run_releases_the_key_only_afterwards(ready):
    assert preflight(ready, "r1", OK) == []
    with pytest.raises(SealingError, match="has not finished"):
        release_key(ready, "r1")
    releases = ready.root / "eval/locks/answer_key_test.releases.jsonl"

    def run_fn(run):
        assert not releases.exists()
        return runner(ready)(run)

    done = run_sealed(ready, run_fn, "r1", OK)
    assert [e.id for e in load_answer_key(done.answer_key)] == ["q3", "q4", "q5"]
    assert done.git_commit == git(ready.root, "rev-parse", "HEAD") and done.run_number == 1
    assert "revenue_basis" not in repr(done)
    assert releases.exists()
    assert release_key(ready, "r1") == done.answer_key


def test_the_test_set_is_run_once_even_under_a_new_lock(ready):
    run_sealed(ready, runner(ready), "r1", OK)
    commit(ready.root, "results")
    seen = []
    with pytest.raises(SealingError, match="exactly once"):
        run_sealed(ready, runner(ready, seen=seen), "r2", OK)
    other = replace(ready, bootstrap={"seed": 2, "n_boot": 10_000})
    with pytest.raises(SealingError, match="exactly once"):
        seal(other)
    assert "exactly once" in reasons(other, "r2") and seen == []


def test_a_broken_attempt_counts_and_must_be_written_up(ready):
    def crash(run):
        raise RuntimeError("synthetic crash")

    with pytest.raises(RuntimeError):
        run_sealed(ready, crash, "r1", OK)
    with pytest.raises(SealingError, match="has not finished"):
        release_key(ready, "r1")
    text = reasons(ready, "r2")
    assert "not written up" in text and "uses.jsonl first" in text

    put(ready.root, ready.attempts_log, "r1 stopped on a synthetic crash.\n")
    commit(ready.root, "write up the broken attempt")
    assert "already used" in reasons(ready, "r1")
    assert run_sealed(ready, runner(ready), "r2", OK).run_number == 2


def test_an_incomplete_run_is_not_finished_and_keeps_the_key_sealed(ready):
    with pytest.raises(SealingError, match="incomplete.*1 samples, expected 2"):
        run_sealed(ready, runner(ready, skip=1), "r1", OK)
    with pytest.raises(SealingError, match="has not finished"):
        release_key(ready, "r1")


def test_the_key_stays_shut_if_the_scorer_or_the_answers_change_after_the_run(ready):
    done = run_sealed(ready, runner(ready), "r1", OK)
    original = (ready.root / "src/rule.py").read_bytes()
    put(ready.root, "src/rule.py", "RULE = 2\n")
    with pytest.raises(SealingError, match="not the locked ones.*sources"):
        release_key(ready, "r1")
    (ready.root / "src/rule.py").write_bytes(original)
    done.results[0].write_text("{}\n")
    with pytest.raises(SealingError, match="changed after the run"):
        release_key(ready, "r1")


# ---------------------------------------------------------------- preflight


def test_nothing_is_sealed_yet(plan):
    text = reasons(plan)
    assert "vault" in text
    with pytest.raises(SealingError):
        run_sealed(plan, runner(plan), "r1", OK)


def test_an_uncommitted_lock_blocks(plan):
    seal(plan)
    text = reasons(plan)
    assert "lock" in text and "vault.json is not committed" in text


def test_approval_and_run_id_are_required(ready):
    text = reasons(ready, run_id=" ", approval="")
    assert "run_id is empty" in text and "Checkpoint 3" in text


def test_uncommitted_untracked_and_unpushed_code_block(ready):
    put(ready.root, "src/rule.py", "RULE = 1  # edit\n")
    put(ready.root, "src/new_tool.py", "X = 1\n")
    text = reasons(ready)
    assert "uncommitted changes" in text and "src/new_tool.py" in text
    assert "changed since the last lock: ['sources', 'table']" in text
    git(ready.root, "checkout", "src/rule.py")
    (ready.root / "src/new_tool.py").unlink()
    assert preflight(ready, "r1", OK) == []
    git(ready.root, "commit", "-q", "--allow-empty", "-m", "local only")
    assert "not pushed" in reasons(ready)


@pytest.mark.parametrize(
    "name,message",
    [
        ("eval/sealed/answer_key_test.jsonl", "answer key changed"),
        ("eval/sealed/questions_test.jsonl", "['sealed']"),
        ("comparability/sealed/holdout.yaml", "['sealed']"),
        ("data/agent.duckdb", "['data']"),
        ("data/raw.json", "data snapshot"),
    ],
)
def test_a_changed_sealed_or_data_file_blocks(ready, name, message):
    with (ready.root / name).open("a", encoding="utf-8") as f:
        f.write(" ")
    assert message in reasons(ready)


def test_missing_settings_are_listed_together(ready):
    with pytest.raises(SealingError) as err:
        build_lock_config(replace(ready, settings={"model": None}, tools={}, samples={}))
    assert len(err.value.reasons) == 3


# ---------------------------------------------------------------- sealing


def test_the_lock_is_public_safe_and_ignores_line_endings(ready):
    config = build_lock_config(ready)
    text = json.dumps(config)
    assert "Synthetic quote" not in text and "revenue_composition" not in text
    p = ready.root / "src/rule.py"
    p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    assert build_lock_config(ready) == config


def rewrite_key(plan: SealPlan, entries) -> None:
    p = put(plan.root, plan.test_key, rows(entries))
    record = plan.root / plan.split_record
    d = json.loads(record.read_text())
    d["sha256"][p.name] = file_sha256(p)
    record.write_text(json.dumps(d))


def test_a_label_the_rule_does_not_give_cannot_be_sealed(plan):
    wrong = replace(TEST[1], difference=Difference("categorical", ("fiscal_calendar",)))
    rewrite_key(plan, [TEST[0], wrong, TEST[2]])
    with pytest.raises(SealingError, match="q4: recorded comparable=True, rule gives False"):
        seal(plan)
    assert not (plan.root / plan.lock_dir).exists()


def test_a_label_changed_after_agreement_cannot_be_sealed(plan):
    rewrite_key(plan, [TEST[0], entry("q4", "fiscal_calendar"), TEST[2]])
    with pytest.raises(SealingError, match="q4: the label changed"):
        seal(plan)


def test_the_heldout_flag_must_match_the_heldout_category(plan):
    rewrite_key(plan, [TEST[0], TEST[1], replace(TEST[2], heldout=False)])
    with pytest.raises(SealingError, match="q5: the held-out flag"):
        seal(plan)


def test_an_edit_after_the_split_cannot_be_sealed(plan):
    with (plan.root / plan.test_questions).open("a") as f:
        f.write("\n")
    with pytest.raises(SealingError, match="changed after the split"):
        seal(plan)


def test_three_ambiguous_disagreements_block_sealing(plan):
    owner = snapshot_owner_labels([*DEV, *TEST], plan.root / "eval/sealed/copy.jsonl")
    blind = [
        Label(o.id, False, ("fiscal_calendar",), "p", ACC, True, None, "Synthetic.") for o in owner
    ]
    settled = [Settlement(o.id, "rule_ambiguity", QUOTE, "Synthetic.") for o in owner]
    (plan.root / plan.agreement_report).unlink()
    write_report(compare_labels(owner, blind, settled), plan.root / plan.agreement_report)
    with pytest.raises(SealingError, match="5 disagreements trace to rule ambiguity"):
        seal(plan)


# ---------------------------------------------------------------- git checks


def test_sealed_files_are_found_in_the_index_in_history_and_under_other_names(plan):
    root = plan.root
    assert sealed_files_in_git(root) == []
    (root / "eval/copy.jsonl").write_bytes((root / plan.test_questions).read_bytes())
    git(root, "add", "eval/copy.jsonl")
    assert "eval/copy.jsonl is a tracked copy" in sealed_files_in_git(root)[0]
    git(root, "rm", "-q", "-f", "eval/copy.jsonl")
    git(root, "add", "-f", plan.test_key)
    assert any("is tracked by git" in r for r in sealed_files_in_git(root))
    git(root, "commit", "-q", "-m", "leak")
    git(root, "rm", "-q", "--cached", plan.test_key)
    git(root, "commit", "-q", "-m", "undo")
    assert [r for r in sealed_files_in_git(root) if "stays in history" in r]
    put(root, ".gitignore", "data/*\n")
    assert any("not gitignored" in r for r in sealed_files_in_git(root))


def test_the_table_must_be_older_than_the_first_question(plan):
    args = (plan.root, plan.frozen_table, [plan.dev_questions])
    assert table_before_questions(*args) == []
    put(plan.root, "comparability/companies.yaml", "synthetic: changed\n")
    late = commit(plan.root, "late table edit")
    assert "not before the first question commit" in table_before_questions(*args)[0]
    assert table_before_questions(*args, changes={late: "D99"}) == []
    assert "no question file" in table_before_questions(plan.root, ["src/rule.py"], ["none"])[0]
    missing = table_before_questions(plan.root, ["none.yaml"], [plan.dev_questions])
    assert missing == ["none.yaml is not committed"]


def test_table_and_questions_in_one_commit_do_not_prove_the_order(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.com")
    put(tmp_path, "t", "1")
    put(tmp_path, "q", "1")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "both")
    assert len(table_before_questions(tmp_path, ["t"], ["q"])) == 1


def test_agents_cannot_reach_the_sealing_code():
    for path in Path(footnote.agents.__file__).parent.glob("*.py"):
        assert "sealing" not in path.read_text(encoding="utf-8"), path.name


def test_the_lock_covers_every_scoring_module_except_the_report():
    from footnote.config import ROOT
    from footnote.sealing import SCORER_MODULES

    present = {p.stem for p in (ROOT / "src/footnote/scoring").glob("*.py")}
    assert present - set(SCORER_MODULES) == {"__init__", "report"}
    assert set(SCORER_MODULES) <= present
