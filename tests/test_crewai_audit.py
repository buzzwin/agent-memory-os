"""Record real CrewAI crews on a scripted model."""

import asyncio
import os

import pytest

os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"
os.environ["CREWAI_TRACING_ENABLED"] = "false"
pytest.importorskip("crewai")

import crewai
from crewai import BaseLLM, Crew, Task
from crewai.tools import tool

from agent_memory_sdk import audit_crew
from agent_memory_sdk.events import AuditTrail, SQLiteEventJournal
from tests.test_crewai import act, agent, answer


class LLM(BaseLLM):
    """Answers from a list and reports tokens as CrewAI's own models do"""

    native: bool = False

    def __init__(self, *replies, native=False):
        super().__init__(model="scripted", native=native)
        self._replies = list(replies)
        self._calls = []

    def call(self, messages, *args, **kwargs):
        self._calls.append(messages)
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        self._track_token_usage_internal({"prompt_tokens": 5, "completion_tokens": 2})
        return reply

    async def acall(self, messages, *args, **kwargs):
        await asyncio.sleep(0)
        return LLM.call(self, messages, *args, **kwargs)

    def supports_function_calling(self):
        return self.native


@pytest.fixture
def journal(tmp_path):
    return SQLiteEventJournal(tmp_path / "e.sqlite", tenant_id="t", agent_id="a")


@pytest.fixture
def refunded():
    return []


def build(llm, refunded, tasks=1, **options):
    @tool("refund")
    def refund(order: int) -> str:
        """Refund an order."""
        refunded.append(order)
        return f"refunded {order}"

    host = agent(llm, tools=[refund], max_retry_limit=0)
    work = [
        Task(description=f"Refund {{order}} {n}", expected_output="ok", agent=host)
        for n in range(tasks)
    ]
    return Crew(agents=[host], tasks=work, **options)


def native(order):
    return [
        {
            "id": f"c{order}",
            "type": "function",
            "function": {"name": "refund", "arguments": f'{{"order": {order}}}'},
        }
    ]


STEPS = [
    "observation",
    "agent_response",
    "tool_invocation",
    "tool_result",
    "observation",
    "agent_response",
]


@pytest.mark.parametrize("use_native", [False, True])
@pytest.mark.parametrize("how", ["kickoff", "kickoff_async", "akickoff"])
def test_every_step_is_recorded(journal, refunded, use_native, how):
    if use_native and crewai.__version__.startswith("1.12."):
        pytest.skip("CrewAI 1.12 does not run native tool calls of custom models")
    first = native(7) if use_native else act("refund", '{"order": 7}')
    llm = LLM(first, "Done" if use_native else answer("Done"), native=use_native)
    crew = build(llm, refunded)
    assert audit_crew(crew, AuditTrail(journal)) is crew
    result = getattr(crew, how)(inputs={"order": "7"})
    result = result if how == "kickoff" else asyncio.run(_wait(result))
    assert result.raw == "Done" and refunded == [7]

    events = journal.get_timeline().events
    assert [event.event_type for event in events] == STEPS
    assert "Refund 7" in str(events[0].payload["input"])
    assert events[0].payload["agent"] == "Host"
    assert events[1].payload["model"] == "scripted"
    assert events[1].payload["tokens"] == {"input": 5, "output": 2}
    assert ("tool_calls" in events[1].payload) == use_native
    assert events[2].payload["input"] == {"order": 7}
    assert events[3].payload["output"] == "refunded 7"
    for before, after in zip(events, events[1:]):
        assert after.causation_id == before.event_id
    assert len({event.correlation_id for event in events}) == 1
    assert crew.usage_metrics.total_tokens is not None


async def _wait(result):
    return await result


def test_each_kickoff_is_a_run_and_other_crews_are_left_alone(journal, refunded):
    shared = LLM(*[answer("ok")] * 5)
    crew = audit_crew(build(shared, refunded, tasks=2), AuditTrail(journal))
    crew.kickoff_for_each([{"order": "1"}, {"order": "2"}])
    build(shared, refunded).kickoff(inputs={"order": "3"})
    events = journal.get_timeline().events
    runs = {event.correlation_id for event in events}
    assert len(events) == 8 and len(runs) == 2
    assert type(shared) is LLM
    with pytest.raises(ValueError, match="already"):
        audit_crew(crew, AuditTrail(journal))


def test_a_managers_calls_are_recorded(journal, refunded):
    manager, worker = LLM(answer("Managed")), LLM()
    host = agent(worker)
    crew = Crew(
        agents=[host],
        tasks=[Task(description="Plan", expected_output="ok")],
        process="hierarchical",
        manager_llm=manager,
    )
    audit_crew(crew, AuditTrail(journal)).kickoff()
    assert "Managed" in journal.get_timeline().events[-1].payload["output"]


def test_model_errors_are_recorded(journal, refunded):
    crew = audit_crew(build(LLM(RuntimeError("no")), refunded), AuditTrail(journal))
    with pytest.raises(RuntimeError):
        crew.kickoff(inputs={"order": "1"})
    assert journal.get_timeline().events[-1].payload["message"] == "no"


@pytest.mark.parametrize(
    "saves_that_work, calls, tools_run",
    [(0, 0, 0), (1, 1, 0), (2, 1, 0), (3, 1, 1), (5, 2, 1)],
)
def test_strict_mode_stops_the_crew(
    journal, refunded, monkeypatch, saves_that_work, calls, tools_run
):
    save, saved = journal.append_events, []

    def limited(events):
        if len(saved) == saves_that_work:  # one failure, then the disk recovers
            saved.append(0)
            raise OSError("disk full")
        saved.append(1)
        return save(events)

    monkeypatch.setattr(journal, "append_events", limited)
    llm = LLM(act("refund", '{"order": 7}'), answer("Done"))
    crew = audit_crew(build(llm, refunded), AuditTrail(journal))
    with pytest.raises(OSError, match="disk full"):
        crew.kickoff(inputs={"order": "7"})
    assert len(crew.agents[0].llm._calls) == calls
    assert len(refunded) == tools_run


def test_permissive_mode_carries_on(journal, refunded, monkeypatch):
    def fail(events):
        raise OSError("disk full")

    monkeypatch.setattr(journal, "append_events", fail)
    llm = LLM(act("refund", '{"order": 7}'), answer("Done"))
    trail = AuditTrail(journal, mode="permissive")
    crew = audit_crew(build(llm, refunded), trail)
    assert crew.kickoff(inputs={"order": "7"}).raw == "Done"
