"""The tool loop and the set runner, on hand-written synthetic responses."""

import copy
import json
from pathlib import Path

import anthropic
import httpx2
import pytest

from footnote.agents import harness
from footnote.agents.harness import (
    RunHalted,
    RunSettings,
    ToolSet,
    build_request,
    estimate_cost,
    run_question,
    run_set,
    schedule,
)
from footnote.agents.llm import ApiFailure, LiveClient, Prices, ReplayClient, Reply, SpendGuard
from footnote.agents.prompts import REMINDER
from footnote.schema import Answer, Question, RunRecord, read_jsonl

BODIES = json.loads(
    (Path(__file__).parent / "fixtures/cassettes/responses_synthetic.json").read_text("utf-8")
)
SETTINGS = RunSettings(model="claude-opus-5-5", effort="high", max_tokens=1000, max_turns=6)
Q1 = Question("q1", "Synthetic question one?", ("SOFI", "AFRM"), ("revenue",), ("CY2025Q3",))
Q2 = Question("q2", "Synthetic question two?", ("SOFI", "AFRM"), ("revenue",), ("CY2025Q3",))


class SyntheticToolError(Exception):
    pass


def call_tool(name, args):
    if args["company"] == "PYPL":
        raise SyntheticToolError("no such fact")
    return {"tool": name, "company": args["company"], "note": "SYNTHETIC"}


def schema(name):
    return {"name": name, "description": "Synthetic.", "input_schema": {"type": "object"}}


FACT_TOOLS = [schema("get_fact")]
TOOLSETS = {
    "baseline": ToolSet(FACT_TOOLS, call_tool, (SyntheticToolError,)),
    "footnote": ToolSet(
        [*FACT_TOOLS, schema("get_comparability")], call_tool, (SyntheticToolError,)
    ),
}


class Script:
    """Plays steps in order, for whichever attempt asks. A step is a body or an ApiFailure."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.requests = []

    def create(self, key, turn, request):
        self.requests.append((key, turn, copy.deepcopy(request)))
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return Reply(step, f"req_{len(self.requests)}", 0.01)


def ask(contestant, *steps, settings=SETTINGS):
    client = Script(*steps)
    record = run_question(
        Q1,
        contestant,
        0,
        toolset=TOOLSETS[contestant],
        client=client,
        settings=settings,
        run_id="r",
    )
    return record, client


def body(name, **changes):
    return {**copy.deepcopy(BODIES[name]), **changes}


def final(**changes):
    out = body("final")
    answer = {**json.loads(out["content"][0]["text"]), **changes}
    out["content"][0]["text"] = json.dumps(answer)
    return out


# One question


def test_baseline_answers_after_tools():
    record, client = ask("baseline", BODIES["call_fact"], BODIES["final"])
    assert record.status == "answered"
    assert Answer.from_dict(record.answer).comparable is True
    assert record.compliant is None
    assert record.tool_calls == ("get_fact", "get_fact")
    assert record.request_ids == ("req_1", "req_2")
    assert record.cost_usd == pytest.approx(0.02)
    assert record.usage == {
        "input_tokens": 110,
        "cache_creation_input_tokens": 2300,
        "cache_read_input_tokens": 2500,
        "output_tokens": 700,
        "thinking_tokens": 200,
    }
    assert RunRecord.from_dict(json.loads(json.dumps(record.to_dict()))) == record


def test_conversation_is_append_only_and_assistant_turns_go_back_unchanged():
    _, client = ask("baseline", BODIES["call_fact"], BODIES["final"])
    (_, _, first), (_, _, second) = client.requests
    assert second["messages"][: len(first["messages"])] == first["messages"]
    assert {k: v for k, v in first.items() if k != "messages"} == {
        k: v for k, v in second.items() if k != "messages"
    }
    assistant, results = second["messages"][1:]
    assert assistant == {"role": "assistant", "content": BODIES["call_fact"]["content"]}
    assert [r["tool_use_id"] for r in results["content"]] == [
        "toolu_synthetic_1",
        "toolu_synthetic_2",
    ]


def test_request_holds_only_settings_this_model_accepts():
    request = build_request("baseline", TOOLSETS["baseline"], SETTINGS, [])
    assert set(request) == {
        "model",
        "max_tokens",
        "system",
        "messages",
        "tools",
        "thinking",
        "output_config",
        "cache_control",
    }
    assert request["thinking"]["type"] == "adaptive"
    assert request["output_config"]["effort"] == "high"
    with pytest.raises(ValueError):
        RunSettings(model="m", effort="adaptive", max_tokens=1, max_turns=1)


def test_contestants_differ_only_in_prompt_line_and_tool():
    a = build_request("baseline", TOOLSETS["baseline"], SETTINGS, [])
    b = build_request("footnote", TOOLSETS["footnote"], SETTINGS, [])
    assert {k for k in a if a[k] != b[k]} == {"system", "tools"}


def test_footnote_that_consults_every_company_is_compliant():
    record, _ = ask("footnote", BODIES["call_table"], BODIES["final"])
    assert (record.status, record.compliant, record.reminder_sent) == ("answered", True, False)


def test_one_reminder_then_the_new_answer_counts():
    record, client = ask("footnote", BODIES["final"], BODIES["call_table"], final(comparable=False))
    assert (record.compliant, record.reminder_sent) == (True, True)
    assert record.answer["comparable"] is False
    assert client.requests[1][2]["messages"][-1] == {"role": "user", "content": REMINDER}


def test_second_skip_is_scored_as_given_and_marked():
    record, client = ask("footnote", BODIES["final"], BODIES["final"])
    assert (record.status, record.compliant, record.reminder_sent) == ("answered", False, True)
    assert len(client.requests) == 2


def test_no_reminder_when_no_call_is_left():
    one = RunSettings("claude-opus-5-5", "high", 1000, max_turns=1)
    record, _ = ask("footnote", BODIES["final"], settings=one)
    assert (record.status, record.compliant, record.reminder_sent) == ("answered", False, False)


def test_baseline_never_gets_the_reminder():
    record, _ = ask("baseline", BODIES["final"])
    assert (record.status, record.reminder_sent) == ("answered", False)


def test_tool_errors_go_back_to_the_model_and_do_not_count_as_consulted():
    call = body("call_table")
    call["content"][1]["input"]["company"] = "PYPL"
    call["content"][0]["name"] = "no_such_tool"
    record, client = ask("footnote", call, BODIES["final"], BODIES["final"])
    results = client.requests[1][2]["messages"][-1]["content"]
    assert [r.get("is_error") for r in results] == [True, True]
    assert record.compliant is False


def test_unexpected_tool_exception_is_not_hidden():
    def broken(name, args):
        raise RuntimeError("our bug")

    with pytest.raises(RuntimeError, match="our bug"):
        run_question(
            Q1,
            "baseline",
            0,
            toolset=ToolSet(FACT_TOOLS, broken, (SyntheticToolError,)),
            client=Script(BODIES["call_fact"]),
            settings=SETTINGS,
            run_id="r",
        )


@pytest.mark.parametrize(
    ("step", "status", "error"),
    [
        (BODIES["refusal"], "refused", "cyber"),
        (body("refusal", stop_details=None), "refused", "None"),
        (body("final", stop_reason="max_tokens"), "malformed", "max_tokens"),
        (body("final", stop_reason="some_future_reason"), "malformed", "some_future_reason"),
        (body("final", content=[]), "malformed", "schema"),
        (body("final", content=[{"type": "text", "text": "[]"}]), "malformed", "schema"),
        (final(extra=1), "malformed", "extra"),
        (final(caveat_categories=["invented"]), "malformed", "invented"),
        (ApiFailure("timeout", "slow", cost_usd=0.5), "timeout", "slow"),
        (ApiFailure("error", "bad", request_id="req_x"), "error", "bad"),
        (ApiFailure("cost_capped", "cap", scope="question"), "cost_capped", "cap"),
    ],
)
def test_failures_become_statuses(step, status, error):
    record, _ = ask("baseline", step)
    assert record.status == status
    assert record.answer is None
    assert error in record.error


def test_lost_calls_are_charged_to_the_record():
    record, _ = ask("baseline", BODIES["call_fact"], ApiFailure("timeout", "x", cost_usd=0.5))
    assert record.cost_usd == pytest.approx(0.51)


def test_running_out_of_turns_is_a_timeout():
    record, _ = ask("baseline", *[BODIES["call_fact"]] * SETTINGS.max_turns)
    assert record.status == "timeout"


def test_changed_capitals_in_fixed_values_are_undone():
    record, _ = ask("baseline", final(caveat_categories=["Revenue_basis"]))
    assert record.answer["caveat_categories"] == ["revenue_basis"]


def test_answer_from_another_model_halts():
    with pytest.raises(RunHalted, match="answered by"):
        ask("baseline", body("final", model="claude-opus-4-8"))


# A set


def go(tmp_path, client, *, questions=(Q1, Q2), samples=1, settings=SETTINGS, **kw):
    return run_set(
        questions,
        ("baseline", "footnote"),
        samples,
        toolsets=TOOLSETS,
        client=client,
        settings=settings,
        run_id="dev1",
        runs_dir=tmp_path,
        **kw,
    )


class Always:
    """Every attempt: consult the table if it has one, then answer."""

    def __init__(self):
        self.keys = []

    def create(self, key, turn, request):
        if turn == 0:
            self.keys.append(key)
        step = "call_table" if key.startswith("footnote") and turn == 0 else "final"
        return Reply(BODIES[step], "req", 0.01)


def test_schedule_alternates_who_goes_first_and_covers_everything():
    order = [(s, q.id, c) for s, q, c in schedule([Q1, Q2], ("baseline", "footnote"), 2)]
    assert order[:4] == [
        (0, "q1", "baseline"),
        (0, "q1", "footnote"),
        (0, "q2", "footnote"),
        (0, "q2", "baseline"),
    ]
    assert order[4] == (1, "q1", "footnote")
    assert len(set(order)) == len(order) == 8


def test_run_set_writes_records_and_meta(tmp_path):
    path = go(tmp_path, Always(), samples=2, provenance={"git": "synthetic"})
    records = [RunRecord.from_dict(d) for d in read_jsonl(path)]
    assert len(records) == 8
    assert {r.status for r in records} == {"answered"}
    meta = json.loads((tmp_path / "dev1.meta.json").read_text())
    assert meta["provenance"] == {"git": "synthetic"}
    assert meta["fingerprint"]["settings"]["effort"] == "high"
    assert Q1.text not in json.dumps(meta)


def test_dev_run_resumes_where_it_stopped(tmp_path):
    with pytest.raises(RunHalted):
        go(tmp_path, Script(BODIES["final"], ApiFailure("error", "key", status_code=401)))
    assert len(read_jsonl(tmp_path / "dev1.jsonl")) == 1  # the halted attempt is not recorded
    rest = Always()
    go(tmp_path, rest)
    assert rest.keys == ["footnote/q1/0", "footnote/q2/0", "baseline/q2/0"]
    assert len(read_jsonl(tmp_path / "dev1.jsonl")) == 4


def test_resume_is_refused_after_any_change(tmp_path):
    go(tmp_path, Always())
    other = RunSettings("claude-opus-5-5", "low", 1000, 6)
    with pytest.raises(RunHalted, match="settings"):
        go(tmp_path, Always(), settings=other)
    with pytest.raises(RunHalted, match="questions"):
        go(tmp_path, Always(), questions=(Q1,))


def test_sealed_run_never_resumes(tmp_path):
    with pytest.raises(RunHalted):
        go(tmp_path, Script(ApiFailure("error", "key", status_code=401)), sealed=True)
    with pytest.raises(RunHalted, match="cannot be resumed"):
        go(tmp_path, Always(), sealed=True)


def test_total_cap_halts_but_question_cap_does_not(tmp_path):
    capped = [ApiFailure("cost_capped", "cap", scope="question") for _ in range(4)]
    path = go(tmp_path / "a", Script(*capped))
    assert {d["status"] for d in read_jsonl(path)} == {"cost_capped"}
    with pytest.raises(RunHalted, match="cap"):
        go(tmp_path / "b", Script(ApiFailure("cost_capped", "cap", scope="total")))


def test_outage_halts_after_three_failures_in_a_row(tmp_path):
    with pytest.raises(RunHalted, match="3 API failures"):
        go(tmp_path, Script(*[ApiFailure("error", "down", status_code=529)] * 4))
    assert len(read_jsonl(tmp_path / "dev1.jsonl")) == 3


def test_unfair_toolsets_are_refused(tmp_path):
    extra = ToolSet([*TOOLSETS["footnote"].schemas, schema("extra")], call_tool)
    with pytest.raises(ValueError, match="differ in more"):
        harness.check_fair_tools({**TOOLSETS, "footnote": extra})
    with pytest.raises(ValueError, match="needs"):
        harness.check_fair_tools({**TOOLSETS, "footnote": TOOLSETS["baseline"]})


def test_live_recording_replays_to_identical_records(tmp_path, monkeypatch):
    """The real SDK, a fake transport, then a replay with no SDK client at all."""

    def api(http_request):
        if http_request.url.path.endswith("/count_tokens"):
            return httpx2.Response(200, json={"input_tokens": 100})
        sent = json.loads(http_request.content)
        has_table = any(t["name"] == "get_comparability" for t in sent["tools"])
        step = "call_table" if has_table and len(sent["messages"]) == 1 else "final"
        return httpx2.Response(200, json=BODIES[step], headers={"request-id": "req_syn"})

    sdk = anthropic.Anthropic(
        api_key="synthetic-key",
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(api)),
    )
    live = LiveClient(
        sdk,
        run_id="dev1",
        prices=Prices(4.0, 20.0, 5.0, 0.2),
        guard=SpendGuard(tmp_path / "spend.jsonl", 5.0, 1.0),
        cassette=tmp_path / "c.jsonl",
    )
    recorded = go(tmp_path / "live", live)
    monkeypatch.setattr(
        anthropic, "Anthropic", lambda *a, **k: pytest.fail("replay built an API client")
    )
    replay = ReplayClient(tmp_path / "c.jsonl")
    replayed = go(tmp_path / "replay", replay)
    assert recorded.read_bytes() == replayed.read_bytes()
    assert replay.unserved() == []


# Cost projection


def dev(contestant, cost):
    answer = json.loads(BODIES["final"]["content"][0]["text"])
    return RunRecord("d", contestant, "q", 0, "answered", answer=answer, cost_usd=cost)


def test_estimate_projects_each_contestant_and_asks_on_the_high_figure():
    records = [dev("baseline", 0.02), dev("baseline", 0.04), dev("footnote", 0.05)]
    e = estimate_cost(records, n_questions=26, samples=3)
    assert e.answers == 156
    assert e.expected_usd == pytest.approx(78 * (0.03 + 0.05))
    assert e.high_usd == pytest.approx(78 * (0.04 + 0.05))
    assert e.needs_approval is True
    assert estimate_cost(records, 26, 1).needs_approval is False


def test_estimate_refuses_to_guess():
    with pytest.raises(ValueError, match="footnote"):
        estimate_cost([dev("baseline", 0.02)], 26, 3)
