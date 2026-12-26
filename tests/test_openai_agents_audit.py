"""Record real OpenAI Agents SDK runs on a scripted model."""

import asyncio

import pytest

pytest.importorskip("agents")

from agents import Agent, ModelResponse, Runner, Usage, function_tool
from openai.types.responses import (
    Response,
    ResponseCompletedEvent,
    ResponseFunctionToolCall,
)

from agent_memory_sdk import AuditRunHooks
from agent_memory_sdk.events import AuditTrail, EventQuery, SQLiteEventJournal
from tests.test_openai_agents import OFFLINE, ScriptedModel, say


class Model(ScriptedModel):
    """Also streams, and can ask for several tools at once"""

    model = "scripted"

    async def get_response(self, system_instructions, input, *args, **kwargs):
        return ModelResponse(as_list(self.outputs.pop(0)), Usage(), None)

    async def stream_response(self, *args, **kwargs):
        response = Response(
            id="r",
            created_at=1,
            model="scripted",
            object="response",
            output=as_list(self.outputs.pop(0)),
            parallel_tool_calls=True,
            tool_choice="auto",
            tools=[],
        )
        yield ResponseCompletedEvent(
            type="response.completed", response=response, sequence_number=0
        )


def as_list(output):
    return output if isinstance(output, list) else [output]


def refund_call(order):
    return ResponseFunctionToolCall(
        type="function_call",
        call_id=f"c{order}",
        name="refund",
        arguments=f'{{"order": {order}}}',
    )


@pytest.fixture
def journal(tmp_path):
    return SQLiteEventJournal(tmp_path / "e.sqlite", tenant_id="t", agent_id="a")


@pytest.fixture
def refunded():
    return []


def build(refunded, *outputs, **options):
    @function_tool
    async def refund(order: int) -> str:
        """Refund an order."""
        refunded.append(order)
        await asyncio.sleep(0.05)
        return f"refunded {order}"

    return Agent(
        name="Support",
        instructions="Be kind.",
        tools=[refund],
        model=Model(*outputs),
        **options,
    )


@pytest.mark.parametrize("stream", [False, True])
def test_every_step_is_recorded(journal, refunded, stream):
    agent = build(refunded, [refund_call(7), refund_call(8)], say("Done"))
    hooks = AuditRunHooks(AuditTrail(journal))

    async def run():
        if not stream:
            await Runner.run(agent, "Refund both", hooks=hooks, run_config=OFFLINE)
            return
        result = Runner.run_streamed(
            agent, "Refund both", hooks=hooks, run_config=OFFLINE
        )
        async for _ in result.stream_events():
            pass

    asyncio.run(run())
    events = journal.get_timeline().events
    assert [event.event_type for event in events] == [
        "observation",
        "agent_response",
        "tool_invocation",
        "tool_invocation",
        "tool_result",
        "tool_result",
        "observation",
        "agent_response",
    ]
    asked, answered = events[:2]
    assert asked.payload["instructions"] == "Be kind."
    assert "Refund both" in str(asked.payload["input"])
    assert answered.payload["model"] == "scripted"
    assert [call["id"] for call in answered.payload["tool_calls"]] == ["c7", "c8"]
    by_id = {event.event_id: event for event in events}
    for event in events[2:4]:
        assert event.causation_id == answered.event_id
    for event in events[4:6]:
        order = event.payload["output"].split()[-1]
        assert order in by_id[event.causation_id].payload["input"]
    assert events[-1].payload["output"] == "Done"
    assert len({event.correlation_id for event in events}) == 1
    assert not hooks._tools


def test_runs_side_by_side_stay_apart_and_can_be_grouped(journal, refunded):
    trail = AuditTrail(journal)
    hooks = AuditRunHooks(trail)

    async def ask(order):
        agent = build(refunded, refund_call(order), say(f"Did {order}"))
        await Runner.run(agent, f"Refund {order}", hooks=hooks, run_config=OFFLINE)

    async def both():
        await asyncio.gather(ask(7), ask(8))
        with trail.run(run_id="task", session_id="chat"):
            await ask(9)

    asyncio.run(both())
    groups = {}
    for event in journal.get_timeline().events:
        groups.setdefault(event.correlation_id, []).append(event)
    assert sorted(map(len, groups.values())) == [6, 6, 6]
    for order, events in ((7, None), (9, groups["task"])):
        events = events or next(g for g in groups.values() if "7" in str(g[0].payload))
        assert events[-1].payload["output"] == f"Did {order}"
    assert {event.session_id for event in groups["task"]} == {"chat"}


def test_handoffs_are_recorded(journal, refunded):
    other = Agent(name="Billing", model=Model(say("Hello from billing")))
    move = ResponseFunctionToolCall(
        type="function_call", call_id="h", name="transfer_to_billing", arguments="{}"
    )
    agent = build(refunded, move, handoffs=[other])
    hooks = AuditRunHooks(AuditTrail(journal))
    asyncio.run(Runner.run(agent, "Billing", hooks=hooks, run_config=OFFLINE))
    (moved,) = journal.get_timeline(EventQuery(event_type="decision")).events
    assert moved.payload == {"handoff": {"from": "Support", "to": "Billing"}}
    assert journal.get_timeline().events[-1].payload["agent"] == "Billing"


@pytest.mark.parametrize("saves_that_work, tools_run", [(0, 0), (2, 0), (3, 1)])
def test_strict_mode_stops_the_run(
    journal, refunded, monkeypatch, saves_that_work, tools_run
):
    save, saved = journal.append_events, []

    def limited(events):
        if len(saved) >= saves_that_work:
            raise OSError("disk full")
        saved.append(1)
        return save(events)

    monkeypatch.setattr(journal, "append_events", limited)
    agent = build(refunded, refund_call(7), say("Done"))
    strict = AuditRunHooks(AuditTrail(journal))
    with pytest.raises(Exception, match="disk full"):
        asyncio.run(Runner.run(agent, "Refund", hooks=strict, run_config=OFFLINE))
    assert len(refunded) == tools_run

    agent = build(refunded, refund_call(8), say("Done"))
    relaxed = AuditRunHooks(AuditTrail(journal, mode="permissive"))
    result = asyncio.run(Runner.run(agent, "Refund", hooks=relaxed, run_config=OFFLINE))
    assert result.final_output == "Done"
