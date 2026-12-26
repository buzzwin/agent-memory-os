"""Recording through the real OpenAI client, LangChain and LangGraph."""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
import threading

import pytest

from agent_memory_sdk.events import AuditTrail, SQLiteEventJournal

openai = pytest.importorskip("openai")
pytest.importorskip("langchain")
from agent_memory_sdk import AuditCallbackHandler, audit_openai  # noqa: E402

CALL = {"name": "refund", "arguments": '{"order": 7}'}
CHAT = {
    "id": "chat-1",
    "object": "chat.completion",
    "created": 1,
    "model": "served-model",
    "choices": [
        {
            "index": 0,
            "finish_reason": "stop",
            "message": {
                "role": "assistant",
                "content": "Hello there",
                "tool_calls": [{"id": "c1", "type": "function", "function": CALL}],
            },
        }
    ],
    "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
}
RESPONSE = {
    "id": "resp-1",
    "object": "response",
    "created_at": 1,
    "model": "served-model",
    "status": "completed",
    "output": [
        {
            "type": "message",
            "id": "m1",
            "role": "assistant",
            "status": "completed",
            "content": [
                {"type": "output_text", "text": "Hello there", "annotations": []}
            ],
        },
        {
            "type": "function_call",
            "id": "f1",
            "call_id": "c1",
            "status": "completed",
            **CALL,
        },
    ],
    "parallel_tool_calls": True,
    "tool_choice": "auto",
    "tools": [],
    "usage": {
        "input_tokens": 5,
        "output_tokens": 2,
        "total_tokens": 7,
        "input_tokens_details": {"cached_tokens": 0},
        "output_tokens_details": {"reasoning_tokens": 0},
    },
}


def chunk(delta, reason=None):
    return {
        "id": "chat-1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "served-model",
        "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
    }


CHAT_STREAM = [
    chunk({"role": "assistant", "content": "Hello "}),
    chunk({"content": "there"}),
    chunk(
        {
            "tool_calls": [
                {
                    "index": 0,
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "refund", "arguments": '{"order"'},
                }
            ]
        }
    ),
    chunk({"tool_calls": [{"index": 0, "function": {"arguments": ": 7}"}}]}, "stop"),
    {**chunk({}), "choices": [], "usage": CHAT["usage"]},
]
RESPONSE_STREAM = [
    {
        "type": "response.created",
        "sequence_number": 0,
        "response": {**RESPONSE, "status": "in_progress", "output": []},
    },
    {"type": "response.completed", "sequence_number": 1, "response": RESPONSE},
]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.requests += 1
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        chat = self.path.endswith("/chat/completions")
        if body["model"] == "fail":
            return self.reply(400, "application/json", '{"error": {"message": "No"}}')
        if body.get("stream"):
            events = CHAT_STREAM if chat else RESPONSE_STREAM
            lines = [
                ("" if chat else f"event: {event['type']}\n")
                + f"data: {json.dumps(event)}\n\n"
                for event in events
            ]
            return self.reply(200, "text/event-stream", "".join(lines))
        self.reply(200, "application/json", json.dumps(CHAT if chat else RESPONSE))

    def reply(self, status, kind, text):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(text.encode())))
        self.end_headers()
        self.wfile.write(text.encode())


@pytest.fixture
def server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.requests = 0
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def journal(tmp_path):
    return SQLiteEventJournal(tmp_path / "e.sqlite", tenant_id="t", agent_id="a")


def options(server):
    url = f"http://127.0.0.1:{server.server_port}/v1"
    return {"base_url": url, "api_key": "k", "max_retries": 0}


def events(journal):
    found = journal.get_timeline().events
    assert journal.verify_chain().intact or not found
    return found


def check_answer(journal):
    asked, answered = events(journal)
    assert asked.event_type == "observation" and "Hi" in json.dumps(asked.payload)
    assert asked.payload["model"] == "asked-model"
    assert answered.causation_id == asked.event_id
    payload = answered.payload
    assert payload["output"] == "Hello there"
    assert payload["model"] == "served-model"
    assert payload["tokens"] == {"input": 5, "output": 2}
    assert payload["tool_calls"][0]["name"] == "refund"
    assert '{"order": 7}' in payload["tool_calls"][0].values()
    assert "incomplete" not in payload


CHAT_ARGS = {"model": "asked-model", "messages": [{"role": "user", "content": "Hi"}]}
RESPONSE_ARGS = {"model": "asked-model", "input": "Hi"}


def read_stream(client, resource, args):
    with resource.stream(**args) as stream:
        for _ in stream:
            pass


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.chat.completions.create(**CHAT_ARGS),
        lambda c: c.chat.completions.parse(**CHAT_ARGS),
        lambda c: c.chat.completions.with_raw_response.create(**CHAT_ARGS).parse(),
        lambda c: list(c.chat.completions.create(**CHAT_ARGS, stream=True)),
        lambda c: read_stream(c, c.chat.completions, CHAT_ARGS),
        lambda c: c.responses.create(**RESPONSE_ARGS),
        lambda c: c.responses.parse(**RESPONSE_ARGS),
        lambda c: list(c.responses.create(**RESPONSE_ARGS, stream=True)),
        lambda c: read_stream(c, c.responses, RESPONSE_ARGS),
        lambda c: c.with_options(timeout=5).responses.create(**RESPONSE_ARGS),
    ],
)
def test_openai_calls_are_recorded(server, journal, call):
    client = audit_openai(openai.OpenAI(**options(server)), AuditTrail(journal))
    call(client)
    check_answer(journal)


@pytest.mark.parametrize("resource", ["chat", "responses"])
@pytest.mark.parametrize("stream", [False, True])
def test_async_openai_calls_are_recorded(server, journal, resource, stream):
    async def run():
        plain = openai.AsyncOpenAI(**options(server))
        client = audit_openai(plain, AuditTrail(journal))
        if resource == "chat":
            result = await client.chat.completions.create(**CHAT_ARGS, stream=stream)
        else:
            result = await client.responses.create(**RESPONSE_ARGS, stream=stream)
        if stream:
            assert [item async for item in result]
        await plain.close()

    asyncio.run(run())
    check_answer(journal)


def test_original_client_is_left_alone(server, journal):
    client = openai.OpenAI(**options(server))
    audit_openai(client, AuditTrail(journal))
    client.chat.completions.create(**CHAT_ARGS)
    assert events(journal) == []


def test_openai_errors_and_abandoned_streams(server, journal):
    client = audit_openai(openai.OpenAI(**options(server)), AuditTrail(journal))
    with pytest.raises(openai.BadRequestError):
        client.chat.completions.create(**{**CHAT_ARGS, "model": "fail"})
    assert events(journal)[-1].payload["error"] == "BadRequestError"

    stream = client.chat.completions.create(**CHAT_ARGS, stream=True)
    next(iter(stream))
    stream.close()
    del stream
    last = events(journal)[-1].payload
    assert last["output"] == "Hello " and last["incomplete"] is True


def test_strict_mode_does_not_call_a_model_it_cannot_record(
    server, journal, monkeypatch
):
    def fail(drafts):
        raise OSError("disk full")

    monkeypatch.setattr(journal, "append_events", fail)
    plain = openai.OpenAI(**options(server))
    with pytest.raises(OSError):
        audit_openai(plain, AuditTrail(journal)).chat.completions.create(**CHAT_ARGS)
    assert server.requests == 0
    relaxed = audit_openai(plain, AuditTrail(journal, mode="permissive"))
    assert relaxed.chat.completions.create(**CHAT_ARGS).choices
    assert server.requests == 1


def scripted_agent(fail=False):
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import (
        GenericFakeChatModel,
    )
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool

    @tool
    def refund(order: int) -> str:
        """Refund an order."""
        if fail:
            raise RuntimeError("no such order")
        return f"refunded {order}"

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    calls = [
        {"name": "refund", "args": {"order": number}, "id": f"c{number}"}
        for number in (7, 8)
    ]
    replies = [AIMessage(content="", tool_calls=calls), AIMessage(content="Done")]
    return create_agent(Model(messages=iter(replies)), [refund])


@pytest.mark.parametrize("use_async", [False, True])
def test_langchain_agent_steps_are_recorded(journal, use_async):
    handler = AuditCallbackHandler(AuditTrail(journal))
    config = {"callbacks": [handler], "configurable": {"thread_id": "chat-9"}}
    inputs = {"messages": [("user", "Refund 7 and 8")]}
    agent = scripted_agent()
    if use_async and sys.version_info < (3, 11):
        # Model calls would be missing, so strict mode refuses to start.
        with pytest.raises(RuntimeError, match="Python 3.11"):
            asyncio.run(agent.ainvoke(inputs, config))
        relaxed = AuditCallbackHandler(AuditTrail(journal, mode="permissive"))
        with pytest.warns(RuntimeWarning, match="missing"):
            asyncio.run(agent.ainvoke(inputs, {"callbacks": [relaxed]}))
        return
    if use_async:
        asyncio.run(agent.ainvoke(inputs, config))
    else:
        agent.invoke(inputs, config)

    found = events(journal)
    assert sorted(event.event_type for event in found) == [
        "agent_response",
        "agent_response",
        "observation",
        "observation",
        "tool_invocation",
        "tool_invocation",
        "tool_result",
        "tool_result",
    ]
    assert len({event.correlation_id for event in found}) == 1
    assert {event.session_id for event in found} == {"chat-9"}
    asked = next(event for event in found if event.event_type == "agent_response")
    assert len(asked.payload["tool_calls"]) == 2
    by_id = {event.event_id: event for event in found}
    for event in found:
        if event.event_type == "tool_invocation":
            assert event.causation_id == asked.event_id
        if event.event_type == "tool_result":
            started = by_id[event.causation_id]
            assert str(started.payload["input"]["order"]) in event.payload["output"]
    assert found[-1].payload["output"] == "Done"
    first = journal.trace_causation(found[-1].event_id)[-1]
    assert "Refund 7 and 8" in json.dumps(first.payload)
    assert not handler._runs and not handler._causes


def test_langchain_tool_errors_are_recorded(journal):
    handler = AuditCallbackHandler(AuditTrail(journal))
    with pytest.raises(RuntimeError):
        scripted_agent(fail=True).invoke(
            {"messages": [("user", "Refund")]}, {"callbacks": [handler]}
        )
    errors = [event for event in events(journal) if event.event_type == "error"]
    assert errors and errors[0].payload["message"] == "no such order"


def test_langchain_strict_mode_stops_the_agent(journal, monkeypatch):
    def fail(drafts):
        raise OSError("disk full")

    monkeypatch.setattr(journal, "append_events", fail)
    inputs = {"messages": [("user", "Refund")]}
    with pytest.raises(OSError):
        strict = AuditCallbackHandler(AuditTrail(journal))
        scripted_agent().invoke(inputs, {"callbacks": [strict]})
    relaxed = AuditCallbackHandler(AuditTrail(journal, mode="permissive"))
    assert scripted_agent().invoke(inputs, {"callbacks": [relaxed]})
