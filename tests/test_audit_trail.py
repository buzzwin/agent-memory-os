"""Recording interactions: contents, masking, failures and reviews."""

import json

import pytest

from agent_memory_sdk.events import (
    COMMON_MASKS,
    AuditTrail,
    EventQuery,
    PolicyCheck,
    SQLiteEventJournal,
    ToolCall,
)


@pytest.fixture
def journal(tmp_path):
    return SQLiteEventJournal(tmp_path / "e.sqlite", tenant_id="t", agent_id="a")


def types(journal):
    return [event.event_type for event in journal.get_timeline().events]


def test_record_links_every_step_to_the_answer(journal):
    trail = AuditTrail(journal)
    run = trail.record(
        input="Refund order 7",
        output="Refunded",
        model="model-1",
        provider="someone",
        input_tokens=10,
        output_tokens=2,
        tool_calls=[ToolCall("refund", {"order": 7}, "ok", duration_ms=12)],
        policy_checks=[PolicyCheck("limit", "pass")],
        metadata={"ticket": 3},
    )
    chain = journal.trace_causation(run.last_event_id)
    assert [event.event_type for event in chain] == [
        "agent_response",
        "verification",
        "tool_result",
        "tool_invocation",
        "observation",
    ]
    answer = chain[0].payload
    assert answer["tokens"] == {"input": 10, "output": 2}
    assert answer["metadata"] == {"ticket": 3}
    assert {event.correlation_id for event in chain} == {run.run_id}
    with pytest.raises(ValueError, match="pass, fail or review"):
        PolicyCheck("limit", "maybe")


def test_runs_group_calls_and_nest(journal):
    trail, other = AuditTrail(journal), AuditTrail(journal)
    with trail.run(run_id="task", session_id="chat") as run:
        trail.record(input="a", output="b", model="m")
        first = run.last_event_id
        with other.run(run_id="inner"):
            trail.record(input="c", output="d", model="m", reviewer="Dana")
    trail.record(input="e", output="f", model="m")
    grouped = journal.get_timeline(EventQuery(correlation_id="task")).events
    assert len(grouped) == 5 and {event.session_id for event in grouped} == {"chat"}
    assert grouped[2].causation_id == first
    assert journal.get_event(run.last_event_id).payload["output"] == "d"


def test_many_tool_calls_fit(journal):
    calls = [ToolCall("t", number, number) for number in range(120)]
    run = AuditTrail(journal).record(input="", output="", model="m", tool_calls=calls)
    assert len(run.event_ids) == 242
    assert journal.verify_chain().intact


def test_reviews(journal):
    trail = AuditTrail(journal, mode="permissive")
    run = trail.record(input="a", output="b", model="m")
    trail.review(run.last_event_id, reviewer="Dana", decision="rejected", note="No")
    review = journal.get_timeline().events[-1]
    assert review.causation_id == run.last_event_id
    assert review.correlation_id == run.run_id
    assert review.payload["decision"] == "rejected"
    with pytest.raises(ValueError, match="no event"):
        trail.review("missing", reviewer="Dana", decision="approved")
    with pytest.raises(ValueError, match="approved, rejected"):
        trail.review(run.last_event_id, reviewer="Dana", decision="fine")


def test_strict_raises_and_permissive_reports(journal, monkeypatch):
    def fail(events):
        raise OSError("disk full")

    monkeypatch.setattr(journal, "append_events", fail)
    with pytest.raises(OSError):
        AuditTrail(journal).record(input="a", output="b", model="m")
    errors = []
    trail = AuditTrail(journal, mode="permissive", on_error=errors.append)
    run = trail.record(input="a", output="b", model="m")
    assert run.event_ids == [] and run.last_event_id is None and len(errors) == 1
    with pytest.raises(ValueError, match="strict or permissive"):
        AuditTrail(journal, mode="off")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Mail ana.b+x@example.co.uk now", "Mail [email] now"),
        ("card 4242 4242 4242 4242.", "card [card number]."),
        ("order 4242 4242 4242 4243", "order 4242 4242 4242 4243"),
        ("ssn 123-45-6789", "ssn [us ssn]"),
        ("call +44 20 7946 0958 today", "call [phone] today"),
        ("Bearer abcdefghijklmnop1234", "[token]"),
        ("key sk-abcdefghij1234567890", "key [api key]"),
        ("2026-12-26 10:20:30 costs 1200", "2026-12-26 10:20:30 costs 1200"),
        ("id 8f14e45f-ceea-467f-a8f5-1a2b3c4d5e6f", None),
    ],
)
def test_common_masks(journal, text, expected):
    trail = AuditTrail(journal, masks=COMMON_MASKS)
    trail.record(input={"messages": [text]}, output=text, model="m")
    shown, answer = journal.get_timeline().events
    assert shown.payload["input"]["messages"] == [expected or text]
    assert answer.payload["output"] == (expected or text)


def test_input_can_be_withheld(journal):
    AuditTrail(journal, store_input=False).record(
        input="private", output="b", model="m"
    )
    shown = journal.get_timeline().events[0].payload["input"]
    assert shown["withheld"] and shown["bytes"] == 9 and len(shown["sha256"]) == 64
    assert not journal.search_events(EventQuery(text="private")).events


@pytest.mark.parametrize(
    "value",
    [
        "x" * 200_000,
        "é\x00\n" * 60_000,
        [{"role": "user", "content": "x" * 900}] * 200,
        {str(number): "x" * 50 for number in range(5000)},
    ],
)
def test_long_values_are_shortened_with_a_fingerprint(journal, value):
    trail = AuditTrail(journal)
    trail.record(input=value, output=value, model="m", metadata={"k": value})
    for event in journal.get_timeline().events:
        assert '"shortened": true' in json.dumps(event.payload)


def test_unusual_values_are_saved(journal):
    class Odd:
        def __str__(self):
            return "odd"

    value = [Odd(), {1: {2}}, float("nan"), b"abc", "\ud800", (1, None)]
    AuditTrail(journal).record(input=value, output=None, model="m")
    assert journal.get_timeline().events[0].payload["input"] == [
        "odd",
        {"1": [2]},
        "nan",
        "<3 bytes>",
        "?",
        [1, None],
    ]
    assert types(journal) == ["observation", "agent_response"]
