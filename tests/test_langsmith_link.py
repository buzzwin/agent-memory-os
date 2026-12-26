"""Audit entries name the trace that LangSmith really received."""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
import threading

import pytest

from agent_memory_sdk.events import AuditTrail, SQLiteEventJournal

pytest.importorskip("openai")
pytest.importorskip("langchain")
langsmith = pytest.importorskip("langsmith")

from openai import AsyncOpenAI, OpenAI  # noqa: E402
from langchain_core.tracers.langchain import wait_for_all_tracers  # noqa: E402
from langsmith import Client, run_trees, traceable, tracing_context  # noqa: E402
from langsmith import utils as langsmith_utils  # noqa: E402

from agent_memory_sdk import AuditCallbackHandler, audit_openai  # noqa: E402
from agent_memory_sdk.events.report import render_report  # noqa: E402
from tests.test_audit_integrations import (  # noqa: E402, F401
    journal,
    options,
    scripted_agent,
    server,
)


class LangSmith(BaseHTTPRequestHandler):
    """Accept traces the way LangSmith does, and remember their IDs"""

    def log_message(self, *args):
        pass

    def reply(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # LangSmith's upload thread stops if any of these are missing.
        batches = {
            "use_multipart_endpoint": False,
            "size_limit": 100,
            "size_limit_bytes": 20_971_520,
            "scale_up_nthreads_limit": 1,
            "scale_up_qsize_trigger": 1000,
        }
        self.reply(json.dumps({"batch_ingest_config": batches}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        for run in body.get("post", []) + body.get("patch", []):
            self.server.traces.add(run["trace_id"])
        self.reply(b"{}")


@pytest.fixture
def traces(monkeypatch):
    """Turn tracing on, and return a function giving the trace IDs received"""
    server = ThreadingHTTPServer(("127.0.0.1", 0), LangSmith)
    server.traces = set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    langsmith_utils.get_env_var.cache_clear()
    smith = Client(api_url=f"http://127.0.0.1:{server.server_port}", api_key="fake")
    monkeypatch.setattr(run_trees, "_CLIENT", smith)

    def received():
        wait_for_all_tracers()
        smith.flush()
        return server.traces

    yield received
    received()  # finish sending before the server goes away
    monkeypatch.undo()
    langsmith_utils.get_env_var.cache_clear()
    server.shutdown()
    server.server_close()


def linked(journal):  # noqa: F811
    return [
        event.metadata.get("langsmith_trace_id")
        for event in journal.get_timeline().events
    ]


def run_agent(trail, use_async=False):
    config = {"callbacks": [AuditCallbackHandler(trail)]}
    inputs = {"messages": [("user", "Refund 7 and 8")]}
    if use_async:
        return asyncio.run(scripted_agent().ainvoke(inputs, config))
    return scripted_agent().invoke(inputs, config)


@pytest.mark.parametrize(
    "use_async",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                sys.version_info < (3, 11), reason="LangChain does not report calls"
            ),
        ),
    ],
)
@pytest.mark.parametrize("inside_a_trace", [False, True])
def test_langchain_steps_name_their_trace(
    journal, traces, inside_a_trace, use_async  # noqa: F811
):
    run = traceable(run_agent) if inside_a_trace else run_agent
    run(AuditTrail(journal), use_async)
    run(AuditTrail(journal), use_async)
    first, second = linked(journal)[:8], linked(journal)[8:]
    assert len(first) == len(second) == 8
    assert len(set(first)) == len(set(second)) == 1
    assert {first[0], second[0]} == traces() and len(traces()) == 2


def test_a_model_called_on_its_own_names_its_trace(journal, traces):  # noqa: F811
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    handler = AuditCallbackHandler(AuditTrail(journal))
    FakeListChatModel(responses=["Hi"]).invoke("Hi", {"callbacks": [handler]})
    assert len(linked(journal)) == 2 and set(linked(journal)) == traces()


@pytest.mark.parametrize("use_async", [False, True])
@pytest.mark.parametrize("stream", [False, True])
def test_openai_calls_name_the_trace_around_them(
    server, journal, traces, use_async, stream  # noqa: F811
):
    trail = AuditTrail(journal)
    ask = {"model": "m", "messages": [{"role": "user", "content": "Hi"}]}

    @traceable
    def call():
        return audit_openai(OpenAI(**options(server)), trail).chat.completions.create(
            **ask, stream=stream
        )

    @traceable
    async def call_async():
        chat = audit_openai(AsyncOpenAI(**options(server)), trail).chat.completions
        return await chat.create(**ask, stream=stream)

    async def run_async():
        result = await call_async()
        if stream:
            async for _ in result:
                pass

    # The stream is read after the traced function has returned.
    if use_async:
        asyncio.run(run_async())
    else:
        list(call())
    assert len(linked(journal)) == 2 and set(linked(journal)) == traces()


@pytest.mark.parametrize("own_integration", [False, True])
def test_openai_agents_name_their_trace(journal, traces, own_integration):  # noqa: F811
    agents = pytest.importorskip("agents")
    from langsmith.integrations.openai_agents_sdk import OpenAIAgentsTracingProcessor

    from agent_memory_sdk import AuditRunHooks
    from tests.test_openai_agents_audit import build, refund_call, say

    async def ask():
        agent = build([], refund_call(7), say("Done"))
        hooks = AuditRunHooks(AuditTrail(journal))
        await agents.Runner.run(agent, "Refund", hooks=hooks)

    if own_integration:
        agents.set_trace_processors([OpenAIAgentsTracingProcessor()])
    else:
        agents.set_trace_processors([])
        ask = traceable(ask)
    try:
        asyncio.run(ask())
    finally:
        agents.set_trace_processors([])
    assert len(linked(journal)) == 6 and set(linked(journal)) == traces()


def test_a_review_names_the_trace_of_the_answer(journal, traces):  # noqa: F811
    trail = AuditTrail(journal)
    run = traceable(lambda: trail.record(input="a", output="b", model="m"))()
    outside = trail.record(input="a", output="b", model="m")

    @traceable
    def review(event_id):
        trail.review(event_id, reviewer="Dana", decision="approved")

    review(run.last_event_id)
    review(outside.last_event_id)
    ids = linked(journal)
    assert ids[0] == ids[1] == ids[4] is not None
    assert ids[2] is ids[3] is ids[5] is None


def test_nothing_is_linked_when_tracing_is_off(journal, traces):  # noqa: F811
    with tracing_context(enabled=False):
        run_agent(AuditTrail(journal))
        traceable(AuditTrail(journal).record)(input="a", output="b", model="m")
    assert set(linked(journal)) == {None} and not traces()


def test_a_langsmith_failure_does_not_stop_the_agent(
    journal, traces, monkeypatch  # noqa: F811
):
    def fail():
        raise RuntimeError("changed in a new version")

    monkeypatch.setattr("langsmith.run_helpers.get_current_run_tree", fail)
    AuditTrail(journal).record(input="a", output="b", model="m")
    assert linked(journal) == [None, None]


def test_the_report_shows_the_trace(journal, traces):  # noqa: F811
    run_agent(AuditTrail(journal))
    records = journal.chain_records()
    page = render_report(records, journal.verify_chain(), ("t", "a"))
    assert page.count(f"LangSmith trace {linked(journal)[0]}") == 1
