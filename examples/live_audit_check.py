"""Check the audit trail against a real model. It makes a few small paid calls.

    python live_audit_check.py openai
    python live_audit_check.py anthropic

It runs a made-up support agent, then compares what the trail saved with what
your code saw. Set OPENAI_API_KEY or ANTHROPIC_API_KEY first. If LANGSMITH_TRACING
is on, it also looks up the agent's trace in LangSmith.

Needs: agentic-memory-os[audit,langchain] langchain openai langchain-openai
       langchain-anthropic
"""

import argparse
import os
import sys
import time
from pathlib import Path
from tempfile import mkdtemp

from agent_memory_sdk import AuditCallbackHandler, audit_openai
from agent_memory_sdk.events import (
    AATProfile,
    AuditTrail,
    EventQuery,
    Principal,
    SigningKey,
    SQLiteEventJournal,
    export_aat,
    export_journal,
    read_aat,
    verify_aat,
    verify_export,
)

KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
MODELS = {"openai": "gpt-5.5", "anthropic": "claude-opus-5-6"}
QUESTION = (
    "Look up order 1042 with the find_order tool. "
    "Then tell me its total in one short sentence."
)
failures = []


def check(name, passed, detail=""):
    print(f"  {'ok  ' if passed else 'FAIL'} {name}{'' if passed else f': {detail}'}")
    if not passed:
        failures.append(name)


def saved(journal, session_id):
    query = EventQuery(session_id=session_id, limit=100)
    return journal.search_events(query).events


def check_answer(event, text):
    payload = event.payload
    tokens = payload.get("tokens") or {}
    check("the saved answer is the one you got", payload.get("output") == text, payload)
    check(
        "token counts were saved", tokens.get("input") and tokens.get("output"), tokens
    )
    check("the model's name was saved", payload.get("model"), payload)


def openai_client(journal, model):
    from openai import OpenAI

    client = audit_openai(OpenAI(), AuditTrail(journal, session_id="client"))
    messages = [{"role": "user", "content": "Reply with the word ready."}]

    print("\nOpenAI client, chat completion")
    answer = client.chat.completions.create(model=model, messages=messages)
    check_answer(saved(journal, "client")[-1], answer.choices[0].message.content)

    print("\nOpenAI client, streamed chat completion")
    parts = client.chat.completions.create(
        model=model,
        messages=messages,
        stream=True,
        stream_options={"include_usage": True},
    )
    text = "".join(p.choices[0].delta.content or "" for p in parts if p.choices)
    check_answer(saved(journal, "client")[-1], text)

    print("\nOpenAI client, response")
    answer = client.responses.create(model=model, input="Reply with the word ready.")
    check_answer(saved(journal, "client")[-1], answer.output_text)
    check("all three questions were saved", len(saved(journal, "client")) == 6)


def chat_model(provider, model):
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model)
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(model=model, max_tokens=16000)


def agent(journal, provider, model):
    from langchain.agents import create_agent

    seen = []

    def find_order(order: int) -> str:
        """Look up an order by its number."""
        seen.append(order)
        return "Order 1042: total 480 euros, delivered 95 days ago"

    print("\nLangChain agent with a tool")
    trail = AuditTrail(journal, session_id="agent")
    options = {"callbacks": [AuditCallbackHandler(trail)]}
    question = {"messages": [{"role": "user", "content": QUESTION}]}
    built = create_agent(chat_model(provider, model), [find_order])
    answer = built.invoke(question, config=options)["messages"][-1]
    events = saved(journal, "agent")
    kinds = [event.event_type for event in events]
    if not seen:
        check("the model used the tool", False, "it answered without it; run again")
        return events
    check_answer(events[-1], answer.text)
    calls = [event for event in events if event.event_type == "tool_invocation"]
    check(
        "every tool call was saved with its input",
        [call.payload["input"].get("order") for call in calls] == seen,
        calls,
    )
    check(
        "every tool call has a result",
        kinds.count("tool_result") == len(calls),
        kinds,
    )
    causes = [e.event_type for e in journal.trace_causation(events[-1].event_id)]
    check(
        "the answer traces back through the tool to the question",
        "tool_invocation" in causes and causes[-1] == "observation",
        causes,
    )

    print("\nA call that fails")
    failing = AuditTrail(journal, session_id="failure")
    options = {"callbacks": [AuditCallbackHandler(failing)]}
    try:
        chat_model(provider, "no-such-model").invoke("Hello", config=options)
    except Exception as error:
        last = saved(journal, "failure")[-1]
        check(
            "the error was saved",
            last.event_type == "error"
            and last.payload["error"] == type(error).__name__,
            last,
        )
    else:
        check("a model that does not exist is refused", False, "it answered")
    return events


def langsmith(events):
    print("\nLangSmith")
    from langsmith import Client
    from langsmith.utils import tracing_is_enabled

    if not tracing_is_enabled():
        print("  skipped: LANGSMITH_TRACING is not on")
        return
    traces = {event.metadata.get("langsmith_trace_id") for event in events}
    check("every step has the same trace ID", len(traces) == 1 and all(traces), traces)
    trace = next(iter(traces))
    if not trace:
        return
    client, problem = Client(), None
    for _ in range(12):
        try:
            print(f"  {client.read_run(trace).url}")
            check("LangSmith has that trace", True)
            return
        except Exception as error:  # not uploaded yet, or no access
            problem = error
            time.sleep(5)
    check("LangSmith has that trace", False, problem)


def records(journal, key, folder, secret):
    print("\nThe saved files")
    keys = [key.verify_key]
    export = folder / "audit.jsonl"
    export_journal(journal, export)
    report = verify_export(export, trusted_keys=keys)
    check("the export is signed and unbroken", report.verdict == "signed", report)
    text = export.read_text(encoding="utf-8")
    check("your API key is not in it", secret not in text, "do not share this folder")
    changed = folder / "changed.jsonl"
    changed.write_text(text.replace("1042", "1043"), encoding="utf-8")
    report = verify_export(changed, trusted_keys=keys)
    check("an edited copy is found out", report.verdict == "broken", report.verdict)

    sessions = {session.session_id for session in journal.aat_sessions()}
    for session_id in sessions:
        journal.close_aat_session(session_id)
    for path in export_aat(journal, folder / "aat"):
        report = verify_aat(read_aat(path), trusted_keys=keys)
        check(
            "an Agent Audit Trail file is signed and complete",
            report.verdict == "signed" and report.complete,
            report,
        )


def main():
    parser = argparse.ArgumentParser(description="Check the trail on a real model.")
    parser.add_argument("provider", choices=KEYS)
    parser.add_argument("--model", help="a model your key can use")
    args = parser.parse_args()
    secret = os.environ.get(KEYS[args.provider])
    if not secret:
        parser.error(f"set {KEYS[args.provider]} first")
    model = args.model or MODELS[args.provider]
    folder = Path(mkdtemp(prefix="live-audit-", dir="."))
    key = SigningKey.generate()
    journal = SQLiteEventJournal(
        folder / "journal.sqlite",
        tenant_id="live",
        agent_id="check",
        signer=key,
        aat=AATProfile(
            agent_uri="urn:agent:live-check.example",
            agent_version="1.0.0",
            principal=Principal("service", "urn:service:live-check.example"),
            safe_tools=("find_order",),
        ),
    )
    print(f"Model: {model}")
    steps = [lambda: langsmith(agent(journal, args.provider, model))]
    if args.provider == "openai":
        steps.insert(0, lambda: openai_client(journal, model))
    steps.append(lambda: records(journal, key, folder, secret))
    for step in steps:
        try:
            step()
        except Exception as error:
            check("the step finished", False, f"{type(error).__name__}: {error}")
    print(f"\n{f'{len(failures)} checks failed' if failures else 'Everything passed'}.")
    print(f"Files: {folder.resolve()}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
