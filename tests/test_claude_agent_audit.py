"""Record the real Claude Code program against a scripted API."""

import asyncio

import pytest

pytest.importorskip("claude_agent_sdk")

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, query

from agent_memory_sdk import ClaudeAgentAudit, ClaudeAgentMemory, MemoryManager
from agent_memory_sdk.events import AuditTrail, SQLiteEventJournal
from tests.test_claude_agent import SAVE, api, call, say  # noqa: F401


@pytest.fixture
def journal(tmp_path):
    return SQLiteEventJournal(tmp_path / "e.sqlite", tenant_id="t", agent_id="a")


@pytest.fixture
def notes(tmp_path):
    return MemoryManager(db_path=str(tmp_path / "notes.db"))


def ask(api, tmp_path, audit, notes, *, watch=True, **options):  # noqa: F811
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{api.server_port}",
        "ANTHROPIC_API_KEY": "not-a-real-key",
        "ANTHROPIC_AUTH_TOKEN": "",
        "CLAUDE_CODE_OAUTH_TOKEN": "",
        "CLAUDE_CONFIG_DIR": str(home),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "HOME": str(home),
        "NO_PROXY": "127.0.0.1",
    }
    base = ClaudeAgentOptions(
        cwd=str(home), env=env, setting_sources=[], model="scripted", **options
    )
    chosen = audit.add_to(ClaudeAgentMemory(notes, "ana").add_to(base))

    async def run():
        messages = query(prompt="I like tea", options=chosen)
        return [m async for m in (audit.watch(messages) if watch else messages)]

    return asyncio.run(asyncio.wait_for(run(), 60))


def test_every_step_is_recorded(api, tmp_path, journal, notes):  # noqa: F811
    seen = []

    async def own_hook(data, tool_use_id, context):
        seen.append(data["prompt"])
        return {}

    api.replies = [call(SAVE, content="Ana likes tea"), say("Noted")]
    hooks = {"UserPromptSubmit": [HookMatcher(hooks=[own_hook])]}
    audit = ClaudeAgentAudit(AuditTrail(journal))
    messages = ask(api, tmp_path, audit, notes, hooks=hooks)
    assert seen == ["I like tea"] and len(hooks["UserPromptSubmit"]) == 1

    events = journal.get_timeline().events
    assert [event.event_type for event in events] == [
        "observation",
        "tool_invocation",
        "tool_result",
        "agent_response",
        "outcome",
    ]
    prompt, started, finished, answer, outcome = events
    assert prompt.payload["input"] == "I like tea"
    assert started.payload["input"] == {"content": "Ana likes tea"}
    assert finished.payload["status"] == "success"
    assert answer.payload["output"] == "Noted"
    assert outcome.payload["models"] == ["scripted"]
    assert outcome.payload["tokens"]["output"] > 0
    for before, after in zip(events, events[1:]):
        assert after.causation_id == before.event_id
    assert {event.session_id for event in events} == {messages[-1].session_id}
    assert journal.verify_chain().intact


def test_failed_tools_are_recorded(api, tmp_path, journal, notes):  # noqa: F811
    api.replies = [call("Read", file_path="/no/such/file"), say("Sorry")]
    audit = ClaudeAgentAudit(AuditTrail(journal))
    ask(api, tmp_path, audit, notes, allowed_tools=["Read"])
    failed = journal.get_timeline().events[2].payload
    assert failed["tool"] == "Read" and failed["status"] == "error"


def test_refused_tools_are_recorded(api, tmp_path, journal, notes):  # noqa: F811
    api.replies = [call("Read", file_path="/no/such/file"), say("Sorry")]
    ask(api, tmp_path, ClaudeAgentAudit(AuditTrail(journal)), notes)
    events = journal.get_timeline().events
    assert events[1].event_type == "tool_invocation"
    (refused,) = events[-1].payload["refused_tools"]
    assert refused["tool_name"] == "Read"


@pytest.mark.parametrize("watch", [True, False])
@pytest.mark.parametrize(
    "saves_that_work, requests, notes_saved", [(0, 0, 0), (1, 1, 0), (2, 1, 1)]
)
def test_strict_mode_stops_the_agent(
    api,  # noqa: F811
    tmp_path,
    journal,
    notes,
    monkeypatch,
    watch,
    saves_that_work,
    requests,
    notes_saved,
):
    save, saved = journal.append_events, []

    def limited(events):
        if len(saved) == saves_that_work:  # one failure, then the disk recovers
            saved.append(0)
            raise OSError("disk full")
        saved.append(1)
        return save(events)

    monkeypatch.setattr(journal, "append_events", limited)
    api.replies = [
        call(SAVE, content="Ana likes tea"),
        call(SAVE, content="More"),
        say("Noted"),
    ]
    audit = ClaudeAgentAudit(AuditTrail(journal))
    if watch:
        with pytest.raises(OSError, match="disk full"):
            ask(api, tmp_path, audit, notes)
    else:
        ask(api, tmp_path, audit, notes, watch=False)
    if saves_that_work == 1:
        # The oldest supported version lets Claude go on, with every tool refused.
        assert requests <= len(api.requests) <= 3
    else:
        assert len(api.requests) == requests
    assert len(notes.get_all_memories()) == notes_saved


def test_permissive_mode_carries_on(
    api, tmp_path, journal, notes, monkeypatch  # noqa: F811
):
    def fail(events):
        raise OSError("disk full")

    monkeypatch.setattr(journal, "append_events", fail)
    api.replies = [call(SAVE, content="Ana likes tea"), say("Noted")]
    audit = ClaudeAgentAudit(AuditTrail(journal, mode="permissive"))
    assert ask(api, tmp_path, audit, notes)[-1].result == "Noted"
