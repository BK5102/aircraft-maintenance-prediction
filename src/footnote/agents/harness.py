"""The tool loop for one question, the runner for a set, and the cost projection.

The conversation is append-only: assistant turns go back exactly as they arrived, because the
API checks that thinking blocks still follow the content that produced them.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from footnote.agents.llm import ApiFailure, ModelClient, Reply, Request
from footnote.agents.prompts import (
    ANSWER_SCHEMA,
    REMINDER,
    prompt_hashes,
    sha256_of,
    system_prompt,
    user_message,
)
from footnote.schema import (
    AGENT_CONTESTANTS,
    Answer,
    Question,
    RunRecord,
    SchemaError,
    read_jsonl,
)

EFFORTS = ("low", "medium", "high", "xhigh", "max")
COMPARABILITY_TOOL = "get_comparability"
APPROVAL_USD = 5.0  # CLAUDE.md rule 8
MAX_API_FAILURES_IN_A_ROW = 3

_TOKEN_FIELDS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)


class RunHalted(Exception):
    """The run stopped early: caps, credentials, the wrong model, or an API outage."""


@dataclass(frozen=True)
class RunSettings:
    """Everything about a request that is not the prompt, the tools or the question."""

    model: str
    effort: str
    max_tokens: int
    max_turns: int

    def __post_init__(self) -> None:
        if self.effort not in EFFORTS:
            raise ValueError(f"effort must be one of {EFFORTS}, got {self.effort!r}")
        if self.max_tokens < 1 or self.max_turns < 1:
            raise ValueError("max_tokens and max_turns must be positive")


@dataclass(frozen=True)
class ToolSet:
    """What one contestant may call.

    `call(name, args)` returns text or a JSON-ready value. An exception listed in `errors` goes
    back to the model as a failed tool call. Any other exception is our bug and stops the run.
    """

    schemas: Sequence[dict[str, Any]]
    call: Callable[[str, dict[str, Any]], Any]
    errors: tuple[type[Exception], ...] = ()

    def names(self) -> set[str]:
        return {s["name"] for s in self.schemas}


def attempt_key(contestant: str, question_id: str, sample: int) -> str:
    return f"{contestant}/{question_id}/{sample}"


def build_request(
    contestant: str, toolset: ToolSet, settings: RunSettings, messages: list[dict[str, Any]]
) -> Request:
    """The exact Messages API keywords. No sampling settings, forced tool or fallback model."""
    return {
        "model": settings.model,
        "max_tokens": settings.max_tokens,
        "system": system_prompt(contestant),
        "messages": messages,
        "tools": list(toolset.schemas),
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_config": {
            "effort": settings.effort,
            "format": {"type": "json_schema", "schema": ANSWER_SCHEMA},
        },
        "cache_control": {"type": "ephemeral"},
    }


def _fold_case(d: dict[str, Any]) -> dict[str, Any]:
    """Undo changed capitals in fixed-list values, which the API says can happen."""
    facts = [
        {**f, "company": f["company"].upper(), "metric": f["metric"].lower()} for f in d["facts"]
    ]
    derived = [{**x, "unit": x["unit"].lower()} for x in d["derived"]]
    categories = [c.lower() for c in d["caveat_categories"]]
    return {**d, "facts": facts, "derived": derived, "caveat_categories": categories}


def parse_answer(body: Mapping[str, Any]) -> dict[str, Any]:
    """The answer as a plain dict in the schema.Answer format, or SchemaError."""
    text = "".join(b["text"] for b in body["content"] if b["type"] == "text")
    try:
        answer = _fold_case(json.loads(text))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise SchemaError(f"final text is not a valid answer: {type(e).__name__}: {e}") from e
    Answer.from_dict(answer)
    return answer


def _run_tool(toolset: ToolSet, name: str, args: dict[str, Any]) -> tuple[str, bool]:
    """Tool output as text, and whether it failed."""
    if name not in toolset.names():
        return f"unknown tool {name!r}", True
    try:
        out = toolset.call(name, args)
    except toolset.errors as e:
        return f"{type(e).__name__}: {e}", True
    text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
    return text, isinstance(out, Mapping) and "error" in out


def run_question(
    question: Question,
    contestant: str,
    sample: int,
    *,
    toolset: ToolSet,
    client: ModelClient,
    settings: RunSettings,
    run_id: str,
) -> RunRecord:
    """One attempt at one question. The last answer given is the one recorded."""
    record, _ = _attempt(question, contestant, sample, toolset, client, settings, run_id)
    return record


def _attempt(
    question: Question,
    contestant: str,
    sample: int,
    toolset: ToolSet,
    client: ModelClient,
    settings: RunSettings,
    run_id: str,
) -> tuple[RunRecord, ApiFailure | None]:
    key = attempt_key(contestant, question.id, sample)
    messages: list[dict[str, Any]] = [{"role": "user", "content": user_message(question)}]
    tool_calls: list[str] = []
    consulted: set[str] = set()
    usage: Counter[str] = Counter()
    request_ids: list[str] = []
    cost = 0.0
    reminded = False

    def finish(status: str, answer: dict[str, Any] | None = None, error: str | None = None):
        return RunRecord(
            run_id=run_id,
            contestant=contestant,
            question_id=question.id,
            sample=sample,
            status=status,
            answer=answer,
            compliant=(consulted >= set(question.companies) if contestant == "footnote" else None),
            reminder_sent=reminded,
            tool_calls=tuple(tool_calls),
            usage=dict(usage),
            cost_usd=round(cost, 6),
            request_ids=tuple(request_ids),
            error=error,
        )

    for turn in range(settings.max_turns):
        request = build_request(contestant, toolset, settings, messages)
        try:
            reply: Reply = client.create(key, turn, request)
        except ApiFailure as e:
            cost += e.cost_usd
            if e.request_id:
                request_ids.append(e.request_id)
            return finish(e.kind, error=f"api: {e.message}"), e
        body = reply.body
        cost += reply.cost_usd
        if reply.request_id:
            request_ids.append(reply.request_id)
        usage.update({k: body["usage"].get(k) or 0 for k in _TOKEN_FIELDS})
        details = body["usage"].get("output_tokens_details") or {}
        usage.update({"thinking_tokens": details.get("thinking_tokens") or 0})
        if body["model"] != settings.model:
            raise RunHalted(f"asked for {settings.model}, answered by {body['model']}")

        stop = body["stop_reason"]
        if stop == "refusal":
            category = (body.get("stop_details") or {}).get("category")
            return finish("refused", error=f"refusal: {category}"), None
        if stop == "tool_use":
            results = []
            for block in (b for b in body["content"] if b["type"] == "tool_use"):
                text, failed = _run_tool(toolset, block["name"], block["input"])
                tool_calls.append(block["name"])
                if block["name"] == COMPARABILITY_TOOL and not failed:
                    consulted.add(str(block["input"].get("company")).strip().upper())
                result = {"type": "tool_result", "tool_use_id": block["id"], "content": text}
                results.append({**result, "is_error": True} if failed else result)
            messages = [
                *messages,
                {"role": "assistant", "content": body["content"]},
                {"role": "user", "content": results},
            ]
            continue
        if stop != "end_turn":
            return finish("malformed", error=f"stopped early: {stop}"), None

        try:
            answer = parse_answer(body)
        except SchemaError as e:
            return finish("malformed", error=f"schema: {e}"), None
        skipped = contestant == "footnote" and not consulted >= set(question.companies)
        if skipped and not reminded and turn + 1 < settings.max_turns:
            reminded = True
            messages = [
                *messages,
                {"role": "assistant", "content": body["content"]},
                {"role": "user", "content": REMINDER},
            ]
            continue
        return finish("answered", answer=answer), None
    return finish("timeout", error=f"no answer within {settings.max_turns} model calls"), None


def schedule(
    questions: Sequence[Question], contestants: Sequence[str], samples: int
) -> list[tuple[int, Question, str]]:
    """Run order: contestants back to back on each question, taking turns to go first."""
    order = []
    for sample in range(samples):
        for i, question in enumerate(questions):
            shift = (sample + i) % len(contestants)
            for contestant in [*contestants[shift:], *contestants[:shift]]:
                order.append((sample, question, contestant))
    return order


def check_fair_tools(toolsets: Mapping[str, ToolSet]) -> None:
    """The contestants' tools must be the same except for get_comparability (rule 6)."""
    base, ours = toolsets["baseline"], toolsets["footnote"]
    if [s for s in ours.schemas if s["name"] != COMPARABILITY_TOOL] != list(base.schemas):
        raise ValueError("baseline and footnote differ in more than get_comparability")
    if COMPARABILITY_TOOL not in ours.names():
        raise ValueError("footnote needs get_comparability")


def _write_line(path: Path, obj: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def run_set(
    questions: Sequence[Question],
    contestants: Sequence[str],
    samples: int,
    *,
    toolsets: Mapping[str, ToolSet],
    client: ModelClient,
    settings: RunSettings,
    run_id: str,
    runs_dir: str | Path,
    provenance: Mapping[str, Any] | None = None,
    sealed: bool = False,
    on_record: Callable[[RunRecord], None] | None = None,
) -> Path:
    """Run every attempt in order and write <runs_dir>/<run_id>.jsonl, one record per line.

    Settings, hashes and `provenance` go to <run_id>.meta.json. An unfinished dev run continues
    where it stopped, if nothing it depends on changed. A sealed run never continues (rule 4).
    Raises RunHalted when going on would only record failures that are not the model's.
    """
    if samples < 1 or not questions:
        raise ValueError("need at least one question and one sample")
    if unknown := set(contestants) - set(AGENT_CONTESTANTS):
        raise ValueError(f"not LLM contestants: {sorted(unknown)}")
    if set(AGENT_CONTESTANTS) <= set(toolsets):
        check_fair_tools(toolsets)

    runs_dir = Path(runs_dir)
    path, meta_path = runs_dir / f"{run_id}.jsonl", runs_dir / f"{run_id}.meta.json"
    fingerprint = {
        "sealed": sealed,
        "settings": asdict(settings),
        "samples": samples,
        "contestants": list(contestants),
        "prompts": prompt_hashes(),
        "tools": {c: sha256_of(list(toolsets[c].schemas)) for c in contestants},
        "questions": sha256_of([asdict(q) for q in questions]),
    }
    done: set[tuple[str, str, int]] = set()
    if path.exists() or meta_path.exists():
        if sealed:
            raise RunHalted(f"sealed run {run_id} was already started and cannot be resumed")
        before = json.loads(meta_path.read_text(encoding="utf-8"))["fingerprint"]
        if changed := sorted(k for k in fingerprint if fingerprint[k] != before.get(k)):
            raise RunHalted(f"cannot resume {run_id}: {changed} changed; use a new run id")
        records = [RunRecord.from_dict(d) for d in read_jsonl(path)] if path.exists() else []
        done = {(r.contestant, r.question_id, r.sample) for r in records}
    else:
        runs_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            "run_id": run_id,
            "started_utc": datetime.now(UTC).isoformat(),
            "fingerprint": fingerprint,
            "provenance": dict(provenance or {}),
        }
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")

    in_a_row = 0
    for sample, question, contestant in schedule(questions, contestants, samples):
        if (contestant, question.id, sample) in done:
            continue
        record, failure = _attempt(
            question, contestant, sample, toolsets[contestant], client, settings, run_id
        )
        if failure is not None and failure.fatal:
            # Not written: the attempt never really ran, so a resumed dev run must redo it.
            raise RunHalted(f"{record.contestant} {record.question_id}: {failure.message}")
        _write_line(path, record.to_dict())
        if on_record:
            on_record(record)
        in_a_row = in_a_row + 1 if failure is not None and failure.kind != "cost_capped" else 0
        if in_a_row >= MAX_API_FAILURES_IN_A_ROW:
            raise RunHalted(f"{in_a_row} API failures in a row: {record.error}")
    return path


@dataclass(frozen=True)
class CostEstimate:
    """Projected cost of a run. `high_usd` prices every answer at the dearest one seen."""

    answers: int
    observed: int
    expected_usd: float
    high_usd: float
    needs_approval: bool


def estimate_cost(
    dev_records: Iterable[RunRecord],
    n_questions: int,
    samples: int,
    contestants: Sequence[str] = AGENT_CONTESTANTS,
    approval_usd: float = APPROVAL_USD,
) -> CostEstimate:
    """Project a run's cost from dev records, contestant by contestant.

    Approval is judged on the high figure, so a cheap dev set cannot hide a dear run.
    """
    if n_questions < 1 or samples < 1:
        raise ValueError("need at least one question and one sample")
    costs: dict[str, list[float]] = {c: [] for c in contestants}
    for r in dev_records:
        if r.contestant in costs:
            costs[r.contestant].append(r.cost_usd)
    if missing := sorted(c for c, seen in costs.items() if not seen):
        raise ValueError(f"no dev records for {missing}, so nothing to project from")
    per_contestant = n_questions * samples
    expected = per_contestant * sum(sum(seen) / len(seen) for seen in costs.values())
    high = per_contestant * sum(max(seen) for seen in costs.values())
    return CostEstimate(
        answers=per_contestant * len(costs),
        observed=sum(len(seen) for seen in costs.values()),
        expected_usd=round(expected, 2),
        high_usd=round(high, 2),
        needs_approval=high > approval_usd,
    )
