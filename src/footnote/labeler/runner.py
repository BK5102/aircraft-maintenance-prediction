"""Runs the blind labeler on a local llama.cpp server (`llama-server`) over localhost HTTP.

Every raw response is saved before it is parsed. A failed or invalid output is recorded, never
retried: under greedy decoding a retry on the same machine is expected to repeat itself.
"""

from __future__ import annotations

import json
import os
import platform
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import httpx
from cleanroom.provenance import canonical_json, config_hash, file_sha256

from footnote.labeler.prompt import (
    OUTPUT_SCHEMA,
    FilingNote,
    Label,
    build_messages,
    notes_for,
    parse_label,
    prompt_sha256,
)
from footnote.schema import Question, SchemaError

# top_k=1 keeps only the most likely token, so the choice is greedy whatever else is set.
# cache_prompt is off because llama.cpp documents that reuse can change results.
GREEDY = {"temperature": 0.0, "top_k": 1, "seed": 0, "cache_prompt": False}


class LabelerError(RuntimeError):
    """The labeling run cannot start or continue, so no label file is written."""


@dataclass(frozen=True)
class LabelerConfig:
    weights_path: Path
    weights_sha256: str
    model_name: str
    source_url: str
    base_url: str = "http://127.0.0.1:8080"
    max_output_tokens: int = 1500
    timeout_seconds: float = 6 * 3600.0  # one long note on a laptop CPU can take an hour or more


def local_client(
    base_url: str, timeout: float, transport: httpx.BaseTransport | None = None
) -> httpx.Client:
    """A client that can reach only this machine: no proxy, no redirects, loopback host."""
    url = httpx.URL(base_url)
    try:
        loopback = url.host == "localhost" or ip_address(url.host).is_loopback
    except ValueError:
        loopback = False
    if url.scheme != "http" or not loopback:
        raise LabelerError(f"the labeler runs on this machine only, not at {base_url}")
    return httpx.Client(
        base_url=base_url,
        timeout=timeout,
        transport=transport,
        trust_env=False,
        follow_redirects=False,
    )


def server_info(client: httpx.Client, cfg: LabelerConfig) -> dict[str, Any]:
    """Check the weights against the pinned checksum and that the server loaded that very file."""
    if not cfg.weights_path.is_file():
        raise LabelerError(f"weights file {cfg.weights_path} does not exist")
    actual = file_sha256(cfg.weights_path)
    if actual != cfg.weights_sha256.lower():
        raise LabelerError(f"weights checksum is {actual}, but {cfg.weights_sha256} is pinned")
    r = client.get("/props")
    r.raise_for_status()
    props = r.json()
    loaded = props.get("model_path")
    if not loaded or not Path(loaded).is_file() or not os.path.samefile(loaded, cfg.weights_path):
        raise LabelerError(f"the server loaded {loaded!r}, not the pinned {cfg.weights_path}")
    if props.get("total_slots") != 1:
        # Parallel slots share a batch, and batch size can change the rounding (see D38).
        raise LabelerError("start the server with --parallel 1 so each question runs alone")
    n_ctx = (props.get("default_generation_settings") or {}).get("n_ctx")
    if not isinstance(n_ctx, int) or n_ctx <= 0:
        raise LabelerError("the server does not report its context size")
    return {
        "weights_sha256": actual,
        "weights_file": cfg.weights_path.name,
        "server_build": props.get("build_info"),
        "n_ctx": n_ctx,
    }


def request_body(
    question: Question, notes: Sequence[FilingNote], cfg: LabelerConfig
) -> dict[str, Any]:
    return {
        "model": cfg.model_name,
        "messages": build_messages(question, notes),
        "max_tokens": cfg.max_output_tokens,
        "stream": False,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "label", "strict": True, "schema": OUTPUT_SCHEMA},
        },
        # Templates without a thinking switch ignore this.
        "chat_template_kwargs": {"enable_thinking": False},
        **GREEDY,
    }


def _ask(client: httpx.Client, body: dict[str, Any], raw_path: Path) -> dict[str, Any]:
    """Post one request, or reuse its saved response after an interrupted run."""
    digest = config_hash(body)
    if raw_path.exists():
        saved = json.loads(raw_path.read_text(encoding="utf-8"))
        if saved["request_sha256"] != digest:
            raise LabelerError(f"{raw_path} answers a different request; use a new output folder")
        return saved
    started = datetime.now(UTC)
    r = client.post("/v1/chat/completions", json=body)
    saved = {
        "request_sha256": digest,
        "request": body,
        "status_code": r.status_code,
        "response_text": r.text,
        "started_utc": started.isoformat(),
        "seconds": (datetime.now(UTC) - started).total_seconds(),
    }
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = raw_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(saved, indent=1), encoding="utf-8")
    os.replace(tmp, raw_path)  # a crash mid-write never leaves a half file to resume from
    return saved


def _content(saved: dict[str, Any], n_ctx: int) -> str:
    if saved["status_code"] != 200:
        raise SchemaError(f"server returned status {saved['status_code']}")
    try:
        doc = json.loads(saved["response_text"])
        choice, usage = doc["choices"][0], doc["usage"]
        content, reason = choice["message"]["content"], choice["finish_reason"]
        used = int(usage["prompt_tokens"]) + int(usage["completion_tokens"])
    except (ValueError, KeyError, IndexError, TypeError) as err:
        raise SchemaError(f"unexpected response shape: {err!r}") from err
    if reason != "stop":
        raise SchemaError(f"output did not finish (finish_reason {reason!r})")
    if used > n_ctx:
        raise SchemaError(f"{used} tokens do not fit the context of {n_ctx}; a note was cut")
    if not isinstance(content, str):
        raise SchemaError("response has no text")
    return content


def run_labeler(
    questions: Sequence[Question],
    notes: Sequence[FilingNote],
    cfg: LabelerConfig,
    out_dir: str | Path,
    transport: httpx.BaseTransport | None = None,
) -> tuple[list[Label], dict[str, Any]]:
    """Label every question blind. Writes raw/<id>.json, labeler_b.jsonl and manifest.json.

    `out_dir` must be inside a gitignored sealed folder, because the labels cover test questions.
    Failures are listed in the manifest and have no line in the label file.
    """
    out = Path(out_dir)
    if "sealed" not in out.resolve().parts:
        raise LabelerError("labels must be written inside a sealed/ folder (D39)")
    labels_path, manifest_path = out / "labeler_b.jsonl", out / "manifest.json"
    if labels_path.exists() or manifest_path.exists():
        raise LabelerError(f"{out} already holds a finished labeling run")
    if len({q.id for q in questions}) != len(questions) or not questions:
        raise LabelerError("questions must be non-empty with unique ids")
    for q in questions:
        notes_for(q, notes)  # a missing note stops the run before hours of work

    labels: list[Label] = []
    failures: dict[str, str] = {}
    seconds = 0.0
    with local_client(cfg.base_url, cfg.timeout_seconds, transport) as client:
        server = server_info(client, cfg)
        for q in questions:
            saved = _ask(client, request_body(q, notes, cfg), out / "raw" / f"{q.id}.json")
            seconds += saved["seconds"]
            try:
                labels.append(parse_label(q, notes, _content(saved, server["n_ctx"])))
            except SchemaError as err:
                failures[q.id] = str(err)
    manifest = {
        "model": cfg.model_name,
        "source_url": cfg.source_url,
        **server,
        "sampling": {**GREEDY, "max_tokens": cfg.max_output_tokens},
        "prompt_sha256": prompt_sha256(),
        "questions_sha256": config_hash({q.id: q.text for q in questions}),
        "notes": [
            {
                "company": n.company,
                "accession": n.accession,
                "section": n.section,
                "characters": len(n.text),
                "sha256": n.sha256,
            }
            for n in notes
        ],  # fmt: skip
        "machine": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "logical_cpus": os.cpu_count(),
        },
        "n_questions": len(questions),
        "n_labels": len(labels),
        "passages_not_found": [x.id for x in labels if not x.comparable and not x.passage_found],
        "failures": failures,
        "seconds": round(seconds, 1),
        "finished_utc": datetime.now(UTC).isoformat(),
    }
    with labels_path.open("x", encoding="utf-8", newline="") as f:
        f.writelines(canonical_json(x.to_dict()) + "\n" for x in labels)
    with manifest_path.open("x", encoding="utf-8", newline="") as f:
        json.dump(manifest, f, indent=2)
    return labels, manifest


def rerun_differences(first: Sequence[Label], second: Sequence[Label]) -> list[str]:
    """Ids whose flag or categories differ between two runs. Empty means the labels repeated."""

    def key(labels: Sequence[Label]) -> dict[str, tuple[bool, frozenset[str]]]:
        return {x.id: (x.comparable, frozenset(x.categories)) for x in labels}

    a, b = key(first), key(second)
    return sorted(i for i in a.keys() | b.keys() if a.get(i) != b.get(i))
