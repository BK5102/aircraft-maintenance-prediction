"""Tests for the blind labeler. The notes, weights file and server are all synthetic."""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from cleanroom.provenance import file_sha256

import footnote.labeler
from footnote.labeler.prompt import (
    CATEGORY_DEFINITIONS,
    SYSTEM_PROMPT,
    FilingNote,
    Label,
    LabelerInputError,
    build_messages,
    load_note,
    load_notes,
)
from footnote.labeler.runner import (
    LabelerConfig,
    LabelerError,
    local_client,
    rerun_differences,
    run_labeler,
)
from footnote.schema import CATEGORIES, Question
from footnote.scoring.agreement import load_labels

Q = Question("q1", "Which had more revenue?", ("AFRM", "PYPL"), ("revenue",), ("CY2025Q2",))
ACC = "0000000001-25-000001"
GOOD = {
    "passage": "Synthetic sentence about AFRM revenue.",
    "passage_accession": ACC,
    "reasoning": "Synthetic.",
    "size_estimate": 0.3,
    "categories": ["revenue_basis"],
    "comparable": False,
}


@pytest.fixture
def notes_dir(tmp_path):
    folder = tmp_path / "data" / "notes"
    folder.mkdir(parents=True)
    for c in ("AFRM", "PYPL", "SOFI"):
        text = f"Synthetic sentence about {c}\n revenue. Not from any filing."
        (folder / f"{c}__{ACC}__revenue-note.txt").write_text(text, encoding="utf-8")
    return folder


@pytest.fixture
def cfg(tmp_path):
    weights = tmp_path / "weights.gguf"
    weights.write_bytes(b"synthetic weights")
    return LabelerConfig(weights, file_sha256(weights), "synthetic-model", "https://example.com")


class Server:
    """A stand-in for llama-server that returns a fixed answer and counts requests."""

    def __init__(self, cfg, content=None, reason="stop", tokens=100, **props):
        self.bodies = []
        self.content = json.dumps(GOOD) if content is None else content
        self.reason, self.tokens = reason, tokens
        self.props = {
            "model_path": str(cfg.weights_path),
            "total_slots": 1,
            "build_info": "b1-synthetic",
            "default_generation_settings": {"n_ctx": 4096},
            **props,
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/props":
            return httpx.Response(200, json=self.props)
        self.bodies.append(json.loads(request.content))
        choice = {"message": {"content": self.content}, "finish_reason": self.reason}
        usage = {"prompt_tokens": self.tokens, "completion_tokens": 10}
        return httpx.Response(200, json={"choices": [choice], "usage": usage})


def label(cfg, notes_dir, out, server, questions=(Q,)):
    notes = load_notes(notes_dir)
    return run_labeler(questions, notes, cfg, out, transport=httpx.MockTransport(server))


# ---------------------------------------------------------------- blindness


def test_the_package_cannot_import_labels_or_the_table():
    banned = ("footnote.scoring", "footnote.comparability", "footnote.holdout", "footnote.sealing")
    for path in Path(footnote.labeler.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{a.name}" for a in node.names]
            assert not [n for n in names if n.startswith(banned)], path.name


@pytest.mark.parametrize(
    "name",
    [
        f"comparability/AFRM__{ACC}__note.txt",
        f"comparability/sealed/AFRM__{ACC}__note.txt",
        f"eval/sealed/AFRM__{ACC}__note.txt",
        "data/companies.yaml",
        "data/answer_key_test.jsonl",
        f"data/AFRM__{ACC}__note.yaml",
        f"data/x/../../eval/AFRM__{ACC}__note.txt",
    ],
)
def test_label_files_and_the_table_cannot_be_loaded_as_notes(tmp_path, name):
    (tmp_path / "data" / "x").mkdir(parents=True)
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("Synthetic", encoding="utf-8")
    with pytest.raises(LabelerInputError):
        load_note(path, root=tmp_path)


def test_label_content_pasted_into_a_note_is_refused(notes_dir):
    bad = notes_dir / f"AFRM__{ACC}__other.txt"
    bad.write_text('{"required_categories": []}', encoding="utf-8")
    with pytest.raises(LabelerInputError, match="label fields"):
        load_notes(notes_dir)


def test_only_questions_and_notes_are_accepted(notes_dir):
    notes = load_notes(notes_dir)

    class Labelled(Question):
        pass

    for question, items in (
        ({"id": "q1", "comparable": True}, notes),
        (Labelled(*vars(Q).values()), notes),
        (Q, [*notes, "the owner says it is a trap"]),
    ):
        with pytest.raises(LabelerInputError):
            build_messages(question, items)


def test_the_prompt_holds_all_notes_of_the_named_companies_and_nothing_else(notes_dir):
    system, user = build_messages(Q, load_notes(notes_dir))
    assert system["content"] == SYSTEM_PROMPT
    assert "about AFRM" in user["content"] and "about PYPL" in user["content"]
    assert "SOFI" not in user["content"] and "q1" not in user["content"]
    assert tuple(CATEGORY_DEFINITIONS) == CATEGORIES
    assert all(c in SYSTEM_PROMPT for c in CATEGORIES)
    with pytest.raises(LabelerInputError, match="no filing notes"):
        build_messages(replace(Q, companies=("AFRM", "UPST")), load_notes(notes_dir))


def test_a_run_opens_no_sealed_or_table_file_except_its_own_output(cfg, notes_dir, tmp_path):
    opened = []
    watching = [True]

    def hook(event, args):
        if watching[0] and event == "open" and isinstance(args[0], str):
            opened.append(Path(args[0]).as_posix())

    sys.addaudithook(hook)
    out = tmp_path / "sealed" / "labels"
    label(cfg, notes_dir, out, Server(cfg))
    watching[0] = False
    assert any(p.endswith("revenue-note.txt") for p in opened)
    assert not [p for p in opened if "comparability" in p or "answer_key" in p or "owner" in p]
    assert not [p for p in opened if "/sealed/" in p and not p.startswith(out.as_posix())]


# ---------------------------------------------------------------- the runner


def test_a_run_is_greedy_and_records_everything(cfg, notes_dir, tmp_path):
    server, out = Server(cfg), tmp_path / "sealed" / "a"
    labels, manifest = label(cfg, notes_dir, out, server)
    body = server.bodies[0]
    assert (body["temperature"], body["top_k"], body["cache_prompt"]) == (0.0, 1, False)
    assert labels == load_labels(out / "labeler_b.jsonl")
    assert labels[0].passage_found and labels[0].categories == ("revenue_basis",)
    raw = json.loads((out / "raw" / "q1.json").read_text(encoding="utf-8"))
    assert raw["request"] == body and "choices" in raw["response_text"]
    assert manifest["weights_sha256"] == cfg.weights_sha256
    assert (manifest["server_build"], manifest["n_ctx"]) == ("b1-synthetic", 4096)
    assert manifest["failures"] == {}
    with pytest.raises(LabelerError, match="already holds"):
        label(cfg, notes_dir, out, server)


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"content": "not json"}, "not JSON"),
        ({"content": json.dumps({**GOOD, "comparable": True})}, "no categories"),
        ({"content": json.dumps({**GOOD, "categories": ["made_up"]})}, "fixed list"),
        ({"content": json.dumps({**GOOD, "extra": 1})}, "keys"),
        ({"reason": "length"}, "did not finish"),
        ({"tokens": 5000}, "do not fit"),
    ],
)
def test_bad_output_is_recorded_once_and_not_retried(cfg, notes_dir, tmp_path, kwargs, message):
    server, out = Server(cfg, **kwargs), tmp_path / "sealed" / "a"
    labels, manifest = label(cfg, notes_dir, out, server)
    assert labels == [] and message in manifest["failures"]["q1"]
    assert len(server.bodies) == 1 and (out / "raw" / "q1.json").exists()


def test_a_made_up_passage_is_marked(cfg, notes_dir, tmp_path):
    server = Server(cfg, content=json.dumps({**GOOD, "passage": "Invented words."}))
    labels, manifest = label(cfg, notes_dir, tmp_path / "sealed" / "a", server)
    assert not labels[0].passage_found and manifest["passages_not_found"] == ["q1"]


def test_an_interrupted_run_reuses_saved_answers(cfg, notes_dir, tmp_path):
    out, q2 = tmp_path / "sealed" / "a", replace(Q, id="q2", text="Another?")
    first = Server(cfg)

    def dies_on_second(request):
        if len(first.bodies) == 1 and request.url.path != "/props":
            raise httpx.ConnectError("synthetic crash")
        return first(request)

    with pytest.raises(httpx.ConnectError):
        label(cfg, notes_dir, out, dies_on_second, (Q, q2))
    assert not (out / "labeler_b.jsonl").exists()
    second = Server(cfg)
    labels, _ = label(cfg, notes_dir, out, second, (Q, q2))
    assert [x.id for x in labels] == ["q1", "q2"] and len(second.bodies) == 1

    (out / "labeler_b.jsonl").unlink()
    (out / "manifest.json").unlink()
    with pytest.raises(LabelerError, match="different request"):
        label(cfg, notes_dir, out, second, (replace(Q, text="Changed?"), q2))


def test_the_wrong_weights_or_server_setup_stops_the_run(cfg, notes_dir, tmp_path):
    out = tmp_path / "sealed" / "a"
    with pytest.raises(LabelerError, match="pinned"):
        label(replace(cfg, weights_sha256="0" * 64), notes_dir, out, Server(cfg))
    other = tmp_path / "other.gguf"
    other.write_bytes(b"x")
    with pytest.raises(LabelerError, match="not the pinned"):
        label(cfg, notes_dir, out, Server(cfg, model_path=str(other)))
    with pytest.raises(LabelerError, match="parallel"):
        label(cfg, notes_dir, out, Server(cfg, total_slots=4))
    with pytest.raises(LabelerError, match="sealed"):
        label(cfg, notes_dir, tmp_path / "open", Server(cfg))


def test_only_this_machine_can_be_reached():
    for url in ("http://example.com", "https://127.0.0.1", "http://192.168.1.5:8080"):
        with pytest.raises(LabelerError, match="this machine"):
            local_client(url, 1.0)
    with local_client("http://localhost:8080", 1.0) as c:
        assert c.trust_env is False and c.follow_redirects is False


def test_rerun_differences_names_changed_labels():
    a = Label("q1", False, ("revenue_basis",), "p", ACC, True, 0.3, "r")
    assert rerun_differences([a], [replace(a, reasoning="other words")]) == []
    assert rerun_differences([a], [replace(a, categories=("fiscal_calendar",))]) == ["q1"]
    assert rerun_differences([a], []) == ["q1"]


def test_a_note_is_immutable():
    note = FilingNote("AFRM", ACC, "s", "t", "0")
    with pytest.raises(AttributeError):
        note.text = "changed"


def test_label_command_times_a_pilot_and_counts_rerun_changes(tmp_path, monkeypatch, capsys):
    from footnote import cli

    sealed = tmp_path / "eval" / "sealed"
    (sealed / "labeler").mkdir(parents=True)
    (sealed / "owner_labels.jsonl").write_text("", encoding="utf-8")
    cfg = {
        "paths": {
            "draft_key": str(sealed / "draft_key.jsonl"),
            "draft_questions": str(sealed / "draft_questions.jsonl"),
            "filing_notes": str(tmp_path / "notes"),
            "labeler_out": str(sealed / "labeler"),
        },
        "labeler": {
            "model_name": "m",
            "weights_path": "w.gguf",
            "weights_sha256": "0" * 64,
            "source_url": "https://example.invalid",
            "base_url": "http://127.0.0.1:8080",
        },
    }
    ids = ["q1", "q2", "q3", "q4"]
    first = [Label(i, True, (), "p", "", True, None, "r") for i in ids]
    calls = []

    def fake_run(questions, notes, labeler, out):
        calls.append(([q for q in questions], out))
        second = [replace(first[0], comparable=False, categories=("revenue_basis",)), *first[1:]]
        labels = second[: len(questions)]
        return labels, {"n_labels": len(labels), "n_questions": len(questions), "seconds": 60.0}

    monkeypatch.setattr(cli, "load_questions", lambda path: ids)
    monkeypatch.setattr(cli.labeler_prompt, "load_notes", lambda path: [])
    monkeypatch.setattr(cli.labeler_runner, "run_labeler", fake_run)
    monkeypatch.setattr(cli.agreement, "load_labels", lambda path: first)

    def run(**kw):
        cli.cmd_label(cfg, argparse.Namespace(**{"limit": None, "rerun": False, **kw}))

    with pytest.raises(cli.workflow.SetupError, match="finished first run"):
        run(rerun=True)
    run(limit=2)
    assert calls[-1][0] == ["q1", "q2"] and calls[-1][1].name == "pilot-2"
    assert "30 seconds a question, so about 0.0 hours for all 4" in capsys.readouterr().out
    (sealed / "labeler" / "labeler_b.jsonl").write_text("", encoding="utf-8")
    (sealed / "labeler" / "rerun").mkdir()
    run(rerun=True)
    assert calls[-1][1].name == "rerun"
    assert "1 of 4 labels changed on the rerun: ['q1']" in capsys.readouterr().out
    saved = json.loads((sealed / "labeler" / "rerun" / "rerun_differences.json").read_text())
    assert saved == {"changed": ["q1"], "of": 4}
