"""Run the real Claude Code program against a scripted API on this machine."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytest.importorskip("claude_agent_sdk")

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, ResultMessage, query

from agent_memory_sdk import ClaudeAgentMemory, MemoryManager

SAVE = "mcp__agent_memory__save_memory"
SEARCH = "mcp__agent_memory__search_memory"


class ScriptedAPI(ThreadingHTTPServer):
    """Answers agent requests from a list and keeps what was sent"""

    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.replies = []
        self.requests = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    do_GET = do_HEAD

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        if "messages" not in body or "count_tokens" in self.path:
            self.send_response(404)
            self.end_headers()
            return
        # Requests without tools are Claude Code's own, such as making a title.
        if body.get("tools"):
            self.server.requests.append(json.dumps(body["messages"]))
            block = self.server.replies.pop(0)
        else:
            block = {"type": "text", "text": "ok"}
        message = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
        reason = "tool_use" if block["type"] == "tool_use" else "end_turn"
        if not body.get("stream"):
            message.update(content=[block], stop_reason=reason)
            self.reply("application/json", json.dumps(message))
            return
        if reason == "tool_use":
            start = {**block, "input": {}}
            delta = {
                "type": "input_json_delta",
                "partial_json": json.dumps(block["input"]),
            }
        else:
            start = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": block["text"]}
        events = [
            {"type": "message_start", "message": message},
            {"type": "content_block_start", "index": 0, "content_block": start},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": reason, "stop_sequence": None},
                "usage": {"output_tokens": 1},
            },
            {"type": "message_stop"},
        ]
        self.reply(
            "text/event-stream",
            "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events),
        )

    def reply(self, kind, text):
        data = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def api():
    server = ScriptedAPI()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def manager(tmp_path):
    return MemoryManager(db_path=str(tmp_path / "notes.db"))


def say(text):
    return {"type": "text", "text": text}


def call(name, **arguments):
    return {"type": "tool_use", "id": "toolu_1", "name": name, "input": arguments}


def ask(api, tmp_path, memory, prompt, **options):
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

    async def run():
        async for message in query(prompt=prompt, options=memory.add_to(base)):
            if isinstance(message, ResultMessage):
                return message.result

    return asyncio.run(asyncio.wait_for(run(), 60))


def test_each_user_is_remembered_in_new_conversations(api, manager, tmp_path):
    ana, ben = ClaudeAgentMemory(manager, "ana"), ClaudeAgentMemory(manager, "ben")
    api.replies = [
        call(SAVE, content="Ana likes green tea"),
        say("ok"),
        call(SEARCH, query="tea"),
        say("green tea"),
        call(SEARCH, query="tea"),
        say("unknown"),
    ]
    assert ask(api, tmp_path, ana, "I like tea") == "ok"
    assert f"Call {SAVE}" in api.requests[0]
    (note,) = manager.get_all_memories()
    assert (note.content, note.agent_id) == ("Ana likes green tea", "ana")

    assert ask(api, tmp_path, ana, "Which tea do I like?") == "green tea"
    assert api.requests[2].count("Ana likes green tea") == 1  # recalled
    assert api.requests[3].count("Ana likes green tea") == 2  # and searched for

    ask(api, tmp_path, ben, "Which tea do I like?")
    assert "Ana likes" not in api.requests[4] + api.requests[5]
    assert "No saved notes match" in api.requests[5]


def test_other_options_are_kept(api, manager, tmp_path):
    seen = []

    async def own_hook(data, tool_use_id, context):
        seen.append(data["prompt"])
        return {}

    api.replies = [say("ok")]
    hooks = {"UserPromptSubmit": [HookMatcher(hooks=[own_hook])]}
    memory = ClaudeAgentMemory(manager, "a")
    ask(api, tmp_path, memory, "hello", hooks=hooks, allowed_tools=["Read"])
    assert seen == ["hello"]
    assert len(hooks["UserPromptSubmit"]) == 1  # the caller's options are not changed

    options = ClaudeAgentOptions(
        allowed_tools=["Read"], mcp_servers={"own": {"command": "x"}}
    )
    added = memory.add_to(options)
    assert added.allowed_tools == ["Read", SAVE, SEARCH]
    assert list(added.mcp_servers) == ["own", "agent_memory"]
    assert options.allowed_tools == ["Read"] and list(options.mcp_servers) == ["own"]


def test_unusable_settings_are_reported(manager):
    with pytest.raises(ValueError, match="string"):
        ClaudeAgentMemory(manager, lambda run: "ana")
    with pytest.raises(ValueError):
        ClaudeAgentMemory(manager, "")
    memory = ClaudeAgentMemory(manager, "a")
    with pytest.raises(ValueError, match="dictionary"):
        memory.add_to(ClaudeAgentOptions(mcp_servers="servers.json"))
    with pytest.raises(ValueError, match="already"):
        memory.add_to(memory.add_to())
