"""The model client. Live paths run the real SDK against a fake transport, never the network."""

import json
from pathlib import Path

import anthropic
import httpx2
import pytest

from footnote.agents.llm import (
    ApiFailure,
    CassetteMismatch,
    LiveClient,
    Prices,
    ReplayClient,
    SpendGuard,
    read_cassette,
    request_sha256,
)
from footnote.schema import read_jsonl

CASSETTE = Path(__file__).parent / "fixtures/cassettes/two_turns_synthetic.jsonl"
PRICES = Prices(input=4.0, output=20.0, cache_write=5.0, cache_read=0.2)
KEY = "baseline/q1/0"
API_KEY = "synthetic-key-do-not-record"
BODY = {
    "id": "msg_synthetic",
    "type": "message",
    "role": "assistant",
    "model": "claude-opus-5-5",
    "content": [{"type": "text", "text": "hello"}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 1000, "output_tokens": 100, "new_field": "kept"},
}
REQUEST = {
    "model": "claude-opus-5-5",
    "max_tokens": 1000,
    "messages": [{"role": "user", "content": "hi"}],
}
WORST = (int(1000 * 1.1) + 1) * 5 / 1e6 + 1000 * 20 / 1e6
COST = (1000 * 4 + 100 * 20) / 1e6


class FakeApi:
    """Answers message calls from a list, and token counts with a fixed number."""

    def __init__(self, *replies, tokens=1000):
        self.replies = list(replies)
        self.tokens = tokens
        self.sent = []

    def __call__(self, http_request):
        if http_request.url.path.endswith("/count_tokens"):
            if self.tokens is None:
                return httpx2.Response(500, json={"error": {"message": "synthetic"}})
            return httpx2.Response(200, json={"input_tokens": self.tokens})
        self.sent.append(json.loads(http_request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        status, body, headers = reply
        return httpx2.Response(status, json=body, headers={"request-id": "req_syn", **headers})


def ok(body=BODY):
    return 200, body, {}


def fail(status, **headers):
    body = {"type": "error", "error": {"type": "synthetic", "message": "synthetic"}}
    return status, body, {k.replace("_", "-"): v for k, v in headers.items()}


def live(tmp_path, api, *, total=10.0, question=5.0, sleeps=None, **kw):
    sdk = anthropic.Anthropic(
        api_key=API_KEY,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(api)),
    )
    return LiveClient(
        sdk,
        run_id="r1",
        prices=PRICES,
        guard=SpendGuard(tmp_path / "spend.jsonl", total, question),
        cassette=tmp_path / "c.jsonl",
        sleep=(sleeps if sleeps is not None else []).append,
        **kw,
    )


# Prices and caps


def test_cost_uses_each_rate_and_tolerates_null_fields():
    usage = {
        "input_tokens": 1_000_000,
        "cache_creation_input_tokens": 1_000_000,
        "cache_read_input_tokens": 1_000_000,
        "output_tokens": 1_000_000,
    }
    assert PRICES.cost(usage) == pytest.approx(4 + 5 + 0.2 + 20)
    assert PRICES.cost({"input_tokens": 0, "cache_read_input_tokens": None}) == 0


def test_worst_case_prices_input_at_the_dearest_rate_and_output_at_the_limit():
    assert PRICES.worst_case(1_000_000, 1_000_000) == pytest.approx(5 + 20)


def test_guard_counts_open_reservations_until_settled(tmp_path):
    guard = SpendGuard(tmp_path / "s.jsonl", 1.0, 1.0)
    rid = guard.reserve("q", 0.9)
    with pytest.raises(ApiFailure, match="total cap"):
        guard.reserve("other", 0.2)
    guard.settle(rid, 0.1)
    guard.reserve("other", 0.2)
    assert guard.spent() == pytest.approx(0.3)
    assert guard.spent("q") == pytest.approx(0.1)


def test_guard_question_cap_is_separate_and_caps_survive_a_restart(tmp_path):
    SpendGuard(tmp_path / "s.jsonl", 10.0, 0.5).reserve("q", 0.4)
    again = SpendGuard(tmp_path / "s.jsonl", 10.0, 0.5)
    with pytest.raises(ApiFailure) as e:
        again.reserve("q", 0.2)
    assert (e.value.kind, e.value.scope, e.value.fatal) == ("cost_capped", "question", False)
    again.reserve("q2", 0.2)


def test_guard_log_is_append_only_and_a_damaged_log_stops_spending(tmp_path):
    log = tmp_path / "s.jsonl"
    guard = SpendGuard(log, 1.0, 1.0)
    rid = guard.reserve("q", 0.5)
    before = log.read_text()
    guard.settle(rid, 0.1)
    assert log.read_text().startswith(before)
    log.write_text("not json\n")
    with pytest.raises(ValueError):
        guard.reserve("q", 0.1)


# Live


def test_live_call_is_reserved_settled_and_recorded(tmp_path):
    api = FakeApi(ok())
    reply = live(tmp_path, api).create(KEY, 0, REQUEST)
    assert reply.body == BODY  # the raw JSON, unknown fields included
    assert reply.request_id == "req_syn"
    assert reply.cost_usd == pytest.approx(COST)
    assert api.sent == [REQUEST]
    reserve, settle = read_jsonl(tmp_path / "spend.jsonl")
    assert reserve["usd"] == pytest.approx(WORST)
    assert settle["usd"] == pytest.approx(COST)
    (entry,) = read_jsonl(tmp_path / "c.jsonl")
    assert entry["response"] == BODY
    assert entry["request"] == {"full": REQUEST}
    assert entry["usage"] == BODY["usage"]
    assert entry["request_id"] == "req_syn"
    assert entry["at"]


def test_key_is_never_written(tmp_path):
    live(tmp_path, FakeApi(ok())).create(KEY, 0, REQUEST)
    for f in tmp_path.iterdir():
        assert API_KEY not in f.read_text(encoding="utf-8")
    leaky = {**REQUEST, "messages": [{"role": "user", "content": API_KEY}]}
    with pytest.raises(RuntimeError, match="credential"):
        live(tmp_path, FakeApi(ok())).create(KEY, 0, leaky)
    assert API_KEY not in (tmp_path / "c.jsonl").read_text(encoding="utf-8")


def test_call_that_could_pass_a_cap_is_never_sent(tmp_path):
    api = FakeApi(ok())
    with pytest.raises(ApiFailure) as e:
        live(tmp_path, api, question=WORST * 0.99).create(KEY, 0, REQUEST)
    assert e.value.kind == "cost_capped"
    assert api.sent == []
    with pytest.raises(ApiFailure) as e:
        live(tmp_path, api, total=WORST * 0.99).create(KEY, 0, REQUEST)
    assert e.value.fatal


def test_failed_token_count_falls_back_to_bytes(tmp_path):
    live(tmp_path, FakeApi(ok(), tokens=None)).create(KEY, 0, REQUEST)
    reserved = read_jsonl(tmp_path / "spend.jsonl")[0]["usd"]
    assert reserved > (2000 * 5 + 1000 * 20) / 1e6


def test_rate_limit_is_retried_after_the_stated_wait_at_no_charge(tmp_path):
    sleeps = []
    api = FakeApi(fail(429, retry_after="7"), ok())
    reply = live(tmp_path, api, sleeps=sleeps).create(KEY, 0, REQUEST)
    assert sleeps == [7.0]
    assert reply.cost_usd == pytest.approx(COST)
    assert read_jsonl(tmp_path / "c.jsonl")[0]["attempts"] == 2


def test_server_error_keeps_its_reservation_and_counts_in_the_reply(tmp_path):
    client = live(tmp_path, FakeApi(fail(529), ok()))
    reply = client.create(KEY, 0, REQUEST)
    assert reply.cost_usd == pytest.approx(WORST + COST)
    assert client.guard.spent() == pytest.approx(WORST + COST)


def test_retries_stop_at_the_limit(tmp_path):
    sleeps = []
    api = FakeApi(*[fail(500)] * 9)
    with pytest.raises(ApiFailure) as e:
        live(tmp_path, api, sleeps=sleeps, max_attempts=3).create(KEY, 0, REQUEST)
    assert len(api.sent) == 3  # so the SDK did not add retries of its own
    assert sleeps == [0.5, 1.0]
    assert e.value.cost_usd == pytest.approx(3 * WORST)


def test_retries_stop_at_the_question_cap(tmp_path):
    api = FakeApi(*[fail(500)] * 9)
    with pytest.raises(ApiFailure) as e:
        live(tmp_path, api, question=WORST * 2.5, max_attempts=9).create(KEY, 0, REQUEST)
    assert e.value.kind == "cost_capped"
    assert len(api.sent) == 2
    assert e.value.cost_usd == pytest.approx(2 * WORST)


@pytest.mark.parametrize(
    ("reply", "kind", "calls", "fatal"),
    [
        (fail(400), "error", 1, False),
        (fail(401), "error", 1, True),
        (fail(500, x_should_retry="false"), "error", 1, False),
        (fail(504), "timeout", 2, False),
        (httpx2.ReadTimeout("synthetic"), "timeout", 2, False),
        (httpx2.ConnectError("synthetic"), "error", 2, False),
    ],
)
def test_failures_are_classified(tmp_path, reply, kind, calls, fatal):
    api = FakeApi(reply, reply)
    with pytest.raises(ApiFailure) as e:
        live(tmp_path, api, max_attempts=2).create(KEY, 0, REQUEST)
    assert (e.value.kind, len(api.sent), e.value.fatal) == (kind, calls, fatal)


# Cassettes


def grown(request, *messages):
    return {**request, "messages": [*request["messages"], *messages]}


def test_recording_replays_exactly_without_key_or_network(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    second = grown(REQUEST, {"role": "assistant", "content": "a"}, {"role": "user", "content": "b"})
    client = live(tmp_path, FakeApi(ok(), fail(400)))
    first_reply = client.create(KEY, 0, REQUEST)
    with pytest.raises(ApiFailure) as recorded:
        client.create(KEY, 1, second)

    lines = read_jsonl(tmp_path / "c.jsonl")
    assert lines[1]["request"] == {"append": second["messages"][1:]}  # only what was new
    assert read_cassette(tmp_path / "c.jsonl")[KEY][1]["request"] == second

    replay = ReplayClient(tmp_path / "c.jsonl")
    assert replay.create(KEY, 0, REQUEST) == first_reply
    with pytest.raises(ApiFailure) as replayed:
        replay.create(KEY, 1, second)
    assert replayed.value.to_dict() == recorded.value.to_dict()
    assert replay.unserved() == []


def test_hand_written_cassette_replays():
    entries = read_cassette(CASSETTE)["baseline/synthetic-1/0"]
    replay = ReplayClient(CASSETTE)
    reply = replay.create("baseline/synthetic-1/0", 0, entries[0]["request"])
    assert reply.body["stop_reason"] == "tool_use"
    assert replay.unserved() == [("baseline/synthetic-1/0", 1)]


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"max_tokens": 1}, "max_tokens"),
        ({"system": "x"}, "system"),
        ({"messages": []}, "messages"),
    ],
)
def test_replay_names_what_changed(change, field):
    request = read_cassette(CASSETTE)["baseline/synthetic-1/0"][0]["request"]
    with pytest.raises(CassetteMismatch, match=field):
        ReplayClient(CASSETTE).create("baseline/synthetic-1/0", 0, {**request, **change})


def test_replay_refuses_unknown_calls():
    request = read_cassette(CASSETTE)["baseline/synthetic-1/0"][0]["request"]
    replay = ReplayClient(CASSETTE)
    for key, turn in (("baseline/synthetic-1/1", 0), ("baseline/synthetic-1/0", 2)):
        with pytest.raises(CassetteMismatch, match="no recorded call"):
            replay.create(key, turn, request)


def test_edited_cassette_is_rejected(tmp_path):
    edited = tmp_path / "edited.jsonl"
    text = CASSETTE.read_text(encoding="utf-8")
    assert "Synthetic question." in text
    edited.write_text(text.replace("Synthetic question.", "Other."), encoding="utf-8")
    with pytest.raises(CassetteMismatch, match="hash"):
        ReplayClient(edited)


def test_restarted_attempt_replaces_the_earlier_one(tmp_path):
    live(tmp_path, FakeApi(ok())).create(KEY, 0, REQUEST)
    later = {**BODY, "id": "msg_later"}
    live(tmp_path, FakeApi(ok(later))).create(KEY, 0, REQUEST)
    assert ReplayClient(tmp_path / "c.jsonl").create(KEY, 0, REQUEST).body == later
    assert len(read_jsonl(tmp_path / "c.jsonl")) == 2


def test_key_order_is_part_of_the_request_hash():
    assert request_sha256({"a": 1, "b": 2}) != request_sha256({"b": 2, "a": 1})
