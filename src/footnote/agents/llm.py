"""Model client: live calls with a cassette and a cost guard, or replay from a cassette.

Both clients expose create(key, turn, request) -> Reply, so the harness cannot tell them apart.
`key` names one attempt at one question (contestant/question/sample). `request` is the exact
keyword set sent to the Messages API.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import anthropic

from footnote.schema import read_jsonl

Request = dict[str, Any]

# Errors that mean the account or setup is wrong, so every later call would fail too.
FATAL_STATUS = frozenset({401, 402, 403, 404})
MAX_WAIT_SECONDS = 120.0


class ApiFailure(Exception):
    """A call that produced no usable response. `kind` is timeout, error or cost_capped."""

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        status_code: int | None = None,
        cost_usd: float = 0.0,
        request_id: str | None = None,
        scope: str | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status_code = status_code
        self.cost_usd = cost_usd
        self.request_id = request_id
        self.scope = scope  # cost_capped only: "question" or "total"

    @property
    def fatal(self) -> bool:
        return self.status_code in FATAL_STATUS or self.scope == "total"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "message": self.message,
            "status_code": self.status_code,
            "scope": self.scope,
        }


class CassetteMismatch(Exception):
    """Replay was asked for a request the cassette does not hold."""


@dataclass(frozen=True)
class Reply:
    """One successful response: the raw JSON body, plus what it cost."""

    body: dict[str, Any]
    request_id: str | None
    cost_usd: float


class ModelClient(Protocol):
    def create(self, key: str, turn: int, request: Request) -> Reply: ...


@dataclass(frozen=True)
class Prices:
    """US dollars per million tokens. Cache writes use the 5-minute rate."""

    input: float
    output: float
    cache_write: float
    cache_read: float

    @classmethod
    def from_config(cls, d: Mapping[str, float]) -> Prices:
        return cls(d["input"], d["output"], d["cache_write"], d["cache_read"])

    def cost(self, usage: Mapping[str, Any]) -> float:
        """Cost of a finished call. output_tokens already includes thinking."""
        return (
            (usage.get("input_tokens") or 0) * self.input
            + (usage.get("cache_creation_input_tokens") or 0) * self.cache_write
            + (usage.get("cache_read_input_tokens") or 0) * self.cache_read
            + (usage.get("output_tokens") or 0) * self.output
        ) / 1e6

    def worst_case(self, input_tokens: int, max_tokens: int) -> float:
        """Every input token at the dearest input rate, and output run to the limit."""
        dearest = max(self.input, self.cache_write, self.cache_read)
        return (input_tokens * dearest + max_tokens * self.output) / 1e6


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _append(path: Path, line: str) -> None:
    """Append one line and force it to disk, so a crash cannot lose a paid call."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")
        f.flush()
        os.fsync(f.fileno())


class SpendGuard:
    """Hard caps checked against an append-only log before each call.

    Each call first writes a `reserve` line at its worst-case cost, then a `settle` line at its
    real cost. A reservation with no settle line (crash, timeout, server error) keeps counting
    in full. Where an id has several settle lines, the last one counts, so a checked bill can be
    recorded later without editing the log. One process at a time: there is no file lock.
    """

    def __init__(self, log_path: str | Path, total_cap_usd: float, question_cap_usd: float) -> None:
        if total_cap_usd <= 0 or question_cap_usd <= 0:
            raise ValueError("cost caps must be positive")
        self.path = Path(log_path)
        self.total_cap = total_cap_usd
        self.question_cap = question_cap_usd

    def _charges(self) -> dict[str, tuple[str, float]]:
        charges: dict[str, tuple[str, float]] = {}
        for e in read_jsonl(self.path) if self.path.exists() else []:
            if e["event"] == "reserve":
                charges[e["id"]] = (e["scope"], float(e["usd"]))
            elif e["event"] == "settle":
                charges[e["id"]] = (charges[e["id"]][0], float(e["usd"]))
            else:
                raise ValueError(f"unknown event in spend log: {e['event']!r}")
        return charges

    def spent(self, scope: str | None = None) -> float:
        return sum(usd for s, usd in self._charges().values() if scope is None or s == scope)

    def reserve(self, scope: str, worst_usd: float) -> str:
        """Record the worst case and return its id, or raise if a cap would be passed."""
        charges = self._charges().values()
        total = sum(usd for _, usd in charges)
        question = sum(usd for s, usd in charges if s == scope)
        for name, used, cap in (
            ("total", total, self.total_cap),
            ("question", question, self.question_cap),
        ):
            if used + worst_usd > cap:
                raise ApiFailure(
                    "cost_capped",
                    f"{name} cap {cap:.2f} USD: {used:.4f} spent, next call could cost "
                    f"{worst_usd:.4f}",
                    scope=name,
                )
        rid = uuid.uuid4().hex
        _append(
            self.path,
            json.dumps(
                {"event": "reserve", "id": rid, "scope": scope, "usd": worst_usd, "at": _now()}
            ),
        )
        return rid

    def settle(self, rid: str, usd: float) -> None:
        _append(self.path, json.dumps({"event": "settle", "id": rid, "usd": usd, "at": _now()}))


def _dumps(obj: Any) -> str:
    """Keys stay in order, because schema key order changes what the model writes first."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def request_sha256(request: Request) -> str:
    return hashlib.sha256(_dumps(request).encode()).hexdigest()


def _without_messages(request: Request) -> Request:
    return {k: v for k, v in request.items() if k != "messages"}


def _pack(request: Request, previous: Request | None) -> Request:
    """Store only the messages added since the previous turn, when nothing else changed."""
    if previous is not None and _without_messages(previous) == _without_messages(request):
        n = len(previous["messages"])
        if request["messages"][:n] == previous["messages"]:
            return {"append": request["messages"][n:]}
    return {"full": request}


def _unpack(packed: Request, previous: Request | None) -> Request:
    if "full" in packed:
        return packed["full"]
    if previous is None:
        raise CassetteMismatch("cassette starts with a partial request")
    return {**previous, "messages": previous["messages"] + packed["append"]}


def read_cassette(path: str | Path) -> dict[str, list[dict[str, Any]]]:
    """Entries by key, in turn order, with each full request rebuilt and checked by hash.

    If an attempt was restarted after a crash, its later turn 0 replaces the earlier entries.
    """
    out: dict[str, list[dict[str, Any]]] = {}
    for e in read_jsonl(path):
        if e["turn"] == 0:
            out[e["key"]] = []
        entries = out.get(e["key"])
        if entries is None or len(entries) != e["turn"]:
            raise CassetteMismatch(f"{path}: {e['key']} turn {e['turn']} is out of order")
        request = _unpack(e["request"], entries[-1]["request"] if entries else None)
        if request_sha256(request) != e["request_sha256"]:
            raise CassetteMismatch(f"{path}: {e['key']} turn {e['turn']} does not match its hash")
        entries.append({**e, "request": request})
    return out


class ReplayClient:
    """Serves a cassette. Needs no key and no network, and has no code path to either."""

    def __init__(self, cassette: str | Path) -> None:
        self.path = Path(cassette)
        self.entries = read_cassette(self.path)
        self.served: set[tuple[str, int]] = set()

    def create(self, key: str, turn: int, request: Request) -> Reply:
        entries = self.entries.get(key, [])
        if turn >= len(entries):
            raise CassetteMismatch(f"{self.path}: no recorded call for {key} turn {turn}")
        e = entries[turn]
        if request_sha256(request) != e["request_sha256"]:
            fields = sorted(
                k
                for k in set(request) | set(e["request"])
                if _dumps(request.get(k)) != _dumps(e["request"].get(k))
            )
            raise CassetteMismatch(
                f"{self.path}: {key} turn {turn} differs from the recording in {fields}"
            )
        self.served.add((key, turn))
        if e["error"] is not None:
            raise ApiFailure(**e["error"], cost_usd=e["cost_usd"], request_id=e["request_id"])
        return Reply(e["response"], e["request_id"], e["cost_usd"])

    def unserved(self) -> list[tuple[str, int]]:
        """Recorded calls that nothing asked for. Non-empty means the replay took another path."""
        every = {(k, e["turn"]) for k, entries in self.entries.items() for e in entries}
        return sorted(every - self.served)


class LiveClient:
    """Calls the API. Every call is capped, logged and recorded; retries are bounded here.

    The SDK's own retries are switched off, because it would resend without a cost check.
    """

    def __init__(
        self,
        sdk: anthropic.Anthropic,
        *,
        run_id: str,
        prices: Prices,
        guard: SpendGuard,
        cassette: str | Path,
        max_attempts: int = 3,
        timeout_seconds: float = 600.0,
        input_margin: float = 1.1,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self.sdk = sdk.with_options(max_retries=0, timeout=timeout_seconds)
        self.run_id = run_id
        self.prices = prices
        self.guard = guard
        self.cassette = Path(cassette)
        self.max_attempts = max_attempts
        self.timeout = timeout_seconds
        self.input_margin = input_margin
        self.sleep = sleep
        self._previous: dict[str, Request] = {}

    def _input_tokens(self, request: Request) -> int:
        """Counted by the free endpoint plus a margin, else bounded by the request's bytes."""
        countable = {k: v for k, v in request.items() if k != "max_tokens"}
        try:
            n = self.sdk.messages.count_tokens(**countable).input_tokens
            return int(n * self.input_margin) + 1
        except anthropic.APIError:
            # A token is at least one byte. The constant covers text the API adds for tools.
            return len(_dumps(request).encode()) + 2000

    def create(self, key: str, turn: int, request: Request) -> Reply:
        # A copy, because the caller keeps appending to its message list.
        request = json.loads(json.dumps(request))
        worst = self.prices.worst_case(self._input_tokens(request), request["max_tokens"])
        lost = 0.0  # charged to attempts of this call that returned nothing
        for attempt in range(1, self.max_attempts + 1):
            try:
                rid = self.guard.reserve(f"{self.run_id}/{key}", worst)
            except ApiFailure as e:
                e.cost_usd = lost
                self._record(key, turn, request, attempt, error=e)
                raise
            try:
                raw = self.sdk.messages.with_raw_response.create(**request)
                body = json.loads(raw.text())
            except anthropic.APIStatusError as e:
                # A 4xx was turned away before the model ran. A 5xx may have cost something, so
                # its reservation stands.
                if e.status_code < 500:
                    self.guard.settle(rid, 0.0)
                else:
                    lost += worst
                timed_out = e.status_code in (408, 504)
                failure = ApiFailure(
                    "timeout" if timed_out else "error",
                    f"{type(e).__name__}: {e.message}",
                    status_code=e.status_code,
                    request_id=e.request_id,
                )
                retry = _should_retry(e)
                wait = _retry_after(e.response.headers.get("retry-after"))
            except anthropic.APIConnectionError as e:
                lost += worst
                kind = "timeout" if isinstance(e, anthropic.APITimeoutError) else "error"
                failure = ApiFailure(kind, f"{type(e).__name__}: {e.message}")
                retry, wait = True, None
            else:
                cost = self.prices.cost(body["usage"])
                self.guard.settle(rid, cost)
                reply = Reply(body, raw.headers.get("request-id"), round(cost + lost, 6))
                self._record(key, turn, request, attempt, reply=reply)
                return reply
            if not retry or attempt == self.max_attempts:
                failure.cost_usd = round(lost, 6)
                self._record(key, turn, request, attempt, error=failure)
                raise failure
            backoff = min(8.0, 0.5 * 2 ** (attempt - 1))
            self.sleep(min(MAX_WAIT_SECONDS, backoff if wait is None else wait))
        raise AssertionError("unreachable")

    def _record(
        self,
        key: str,
        turn: int,
        request: Request,
        attempts: int,
        *,
        reply: Reply | None = None,
        error: ApiFailure | None = None,
    ) -> None:
        done = reply or error
        entry = {
            "run_id": self.run_id,
            "key": key,
            "turn": turn,
            "at": _now(),
            "attempts": attempts,
            "request_id": done.request_id,
            "cost_usd": done.cost_usd,
            "usage": reply.body["usage"] if reply else None,
            "request_sha256": request_sha256(request),
            "request": _pack(request, self._previous.get(key) if turn else None),
            "response": reply.body if reply else None,
            "error": error.to_dict() if error else None,
        }
        self._previous[key] = request
        line = json.dumps(entry, ensure_ascii=False)
        if any(secret and secret in line for secret in (self.sdk.api_key, self.sdk.auth_token)):
            raise RuntimeError("refusing to write a cassette line that contains a credential")
        _append(self.cassette, line)


def _should_retry(e: anthropic.APIStatusError) -> bool:
    """The SDK's documented policy: obey x-should-retry, else 408, 409, 429 and 5xx."""
    told = e.response.headers.get("x-should-retry")
    if told in ("true", "false"):
        return told == "true"
    return e.status_code in (408, 409, 429) or e.status_code >= 500


def _retry_after(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:
        return None
