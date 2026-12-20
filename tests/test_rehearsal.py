"""A dress rehearsal of everything after the data build, in a throwaway git repository.

The sealed run happens once, so the commands behind it are rehearsed here on invented filings,
an invented table, a scripted API and the repo's real source files: draw, labels, agreement,
split, seal, preflight, the run and the findings. The numbers it produces mean nothing.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from cleanroom.provenance import file_sha256
from test_holdout import raw_table, reply
from test_sealing import commit, git
from test_workflow import five_companies, use_scripted_api, write_jsonl

from footnote import cli, workflow
from footnote.config import ROOT, load_config
from footnote.holdout import draw_category
from footnote.labeler.prompt import Label
from footnote.schema import CATEGORIES, COMPANIES, METRICS, read_jsonl

ACC = "0000000001-25-000001"
QUOTE = {"accession": ACC, "section": "Synthetic note", "quote": "Synthetic quote."}
PERIODS = ("CY2023Q4", "CY2024Q1", "CY2024Q2")


def key_row(i, category, held):
    part = 400 if category else 20
    figures = [
        {"id": f"g{n}", "name": "synthetic", "value": v, "accession": ACC, "section": "Synthetic"}
        for n, v in ((1, part), (2, 1000))
    ]
    return {
        "id": i, "comparable": category is None,
        "required_categories": [category] if category else [], "also_accepted": [],
        "heldout": category == held, "both_noted": False,
        "difference": {"kind": "size", "categories": [category or CATEGORIES[0]],
                       "size": part / 1000, "changes_direction": False, "formula": "g1 / g2",
                       "figures": figures},
        "citations": [QUOTE], "expected_caveat": "Synthetic.", "tier": "B",
        "cause": f"{COMPANIES[int(i[1:]) % 5]}.{category or CATEGORIES[0]}",
    }  # fmt: skip


def label_row(i, category):
    categories = (category,) if category else ()
    return Label(i, category is None, categories, "p", ACC, True, None, "Synthetic.").to_dict()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root, remote = tmp_path / "repo", tmp_path / "remote.git"
    for d in ("src", "configs"):
        shutil.copytree(ROOT / d, root / d, ignore=shutil.ignore_patterns("__pycache__"))
    for f in (".gitignore", ".gitattributes", "pyproject.toml", "uv.lock"):
        shutil.copy(ROOT / f, root / f)
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(root, "init", "-q", "-b", "main")
    for k, v in (("user.name", "Test"), ("user.email", "test@example.com"),
                 ("core.autocrlf", "false"), ("commit.gpgsign", "false")):  # fmt: skip
        git(root, "config", k, v)
    git(root, "remote", "add", "origin", str(remote))

    cfg = load_config()
    five_companies(cfg, root / "data/footnote.duckdb")
    raw = root / "data/raw/synthetic.json"
    raw.parent.mkdir(parents=True)
    raw.write_text("{}")
    (root / "data/checksums.sha256").write_text(f"{file_sha256(raw)}  data/raw/synthetic.json\n")
    cfg["scoring"]["bootstrap"]["n_boot"] = 200
    cfg["budget"]["sealed_total_cap_usd"] = 5.0
    cfg["split"].update(seed=7, n_dev=4)
    (root / "configs/default.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")

    def here(p):
        return Path(p) if Path(p).is_absolute() else root / p

    monkeypatch.setattr(cli, "repo_path", here)
    monkeypatch.setattr(workflow, "repo_path", here)

    def run(*args):
        return cli.main(["--config", str(root / "configs/default.yaml"), *args])

    return root, run


def test_from_the_draft_table_to_the_findings(repo, monkeypatch, capsys):
    root, run = repo
    sealed = root / "eval/sealed"

    def ok(*args):
        code = run(*args)
        said = capsys.readouterr()
        assert code == 0, said.err
        return said.out

    def refused(*args):
        assert run(*args) == 1
        return capsys.readouterr().err

    ok("build")
    ok("agent-db")

    # Checkpoint 1a: the table, the draw, then a commit before any question exists.
    draft = root / "comparability/sealed/draft.yaml"
    draft.parent.mkdir(parents=True)
    draft.write_text(yaml.safe_dump(raw_table(), sort_keys=False), encoding="utf-8")
    ok("table-check")
    ok("draw-announce", "--at", (datetime.now(UTC) + timedelta(hours=2)).isoformat())
    plan = json.loads((root / "comparability/draw.json").read_text("utf-8"))
    beacon = reply(plan["round"])
    monkeypatch.setattr(
        cli.httpx,
        "get",
        lambda *a, **k: SimpleNamespace(raise_for_status=lambda: None, json=lambda: beacon),
    )
    held = draw_category(plan["eligible"], beacon["randomness"])
    assert held not in ok("draw-split")
    ok("table-check")
    commit(root, "table")

    # Checkpoint 1b: questions, frozen labels, a blind labeler, one settled disagreement.
    one, two = [c for c in CATEGORIES if c not in (held, "fiscal_calendar")][:2]
    truth = [one] * 3 + [two] * 3 + [held] * 2 + [None] * 4
    ids = [f"q{n}" for n in range(1, len(truth) + 1)]
    targets = [(m, p) for p in PERIODS for m in METRICS]
    questions = [
        {"id": i, "text": f"Synthetic question {i}?", "companies": ["SOFI", "AFRM"],
         "metrics": [m], "periods": [p]}
        for i, (m, p) in zip(ids, targets, strict=True)
    ]  # fmt: skip
    key = [key_row(i, c, held) for i, c in zip(ids, truth, strict=True)]
    write_jsonl(sealed / "draft_questions.jsonl", questions)
    write_jsonl(sealed / "draft_key.jsonl", key)
    assert "freeze-labels" in refused("label")
    ok("freeze-labels")
    labels = [label_row(i, None if i == "q1" else c) for i, c in zip(ids, truth, strict=True)]
    write_jsonl(sealed / "labeler/labeler_b.jsonl", labels)
    assert "without a settlement" in refused("agree")
    settlement = {"id": "q1", "cause": "labeler_error", "evidence": QUOTE, "reason": "Synthetic."}
    write_jsonl(sealed / "settlements.jsonl", [settlement])
    ok("agree")
    key[0].update(disputed=True, disagreement_cause="labeler_error")
    write_jsonl(sealed / "draft_key.jsonl", key)
    ok("split")
    assert not {"q7", "q8"} & {q["id"] for q in read_jsonl(root / "eval/questions_dev.jsonl")}
    commit(root, "questions")

    # Checkpoint 2: the lock.
    use_scripted_api(monkeypatch, questions, dict(zip(ids, truth, strict=True)))
    assert "does not exist" in refused("preflight", "s1", "--approval", "x")
    ok("seal")
    commit(root, "lock")
    tracked = git(root, "ls-files").splitlines()
    assert not [f for f in tracked if "/sealed/" in f]

    # Checkpoint 3: one run, then the findings.
    assert "has not finished" in refused("findings", "s1")
    ok("preflight", "s1", "--approval", "synthetic approval")
    ok("sealed-run", "s1", "--approval", "synthetic approval")
    assert "exactly once" in refused("sealed-run", "s2", "--approval", "synthetic approval")
    ok("findings", "s1")
    text = (root / "docs/findings.md").read_text("utf-8")
    assert text.startswith("# footnote: findings") and "DEV RUN" not in text
    order = [text.index(f"\n## {n}. ") for n in range(1, 8)]
    assert order == sorted(order)
    git_status = git(root, "status", "--porcelain")
    assert "sealed/" not in git_status
