"""Run real OpenAI Agents SDK agents on a scripted model, offline."""

import asyncio
from dataclasses import dataclass

import pytest

pytest.importorskip("agents")

from agents import Agent, Model, ModelResponse, RunConfig, Runner, SQLiteSession, Usage
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from agent_memory_sdk import MemoryManager, OpenAIAgentMemory

OFFLINE = RunConfig(tracing_disabled=True)


@dataclass
class User:
    user_id: str


class ScriptedModel(Model):
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.instructions = []
        self.inputs = []

    async def get_response(self, system_instructions, input, *args, **kwargs):
        self.instructions.append(system_instructions)
        self.inputs.append(input)
        return ModelResponse([self.outputs.pop(0)], Usage(), None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def say(text):
    part = ResponseOutputText(type="output_text", text=text, annotations=[])
    return ResponseOutputMessage(
        id="m", type="message", role="assistant", status="completed", content=[part]
    )


def call(name, arguments):
    return ResponseFunctionToolCall(
        type="function_call", call_id="c", name=name, arguments=arguments
    )


def run(agent, message, **options):
    return asyncio.run(Runner.run(agent, message, run_config=OFFLINE, **options))


@pytest.fixture
def manager(tmp_path):
    return MemoryManager(db_path=str(tmp_path / "notes.db"))


def build(memory, model, base="Be brief."):
    return Agent(
        name="Assistant",
        instructions=memory.instructions(base),
        tools=memory.tools,
        model=model,
    )


def test_each_user_is_remembered_in_new_conversations(manager):
    memory = OpenAIAgentMemory(manager, lambda run: run.context.user_id)
    model = ScriptedModel(
        call("save_memory", '{"content": "Ana likes tea"}'),
        say("ok"),
        call("search_memory", '{"query": "tea"}'),
        say("tea"),
        call("search_memory", '{"query": "tea"}'),
        say("?"),
    )
    agent = build(memory, model)
    run(agent, "I like tea", context=User("ana"))
    run(agent, "What do I like?", context=User("ana"))
    run(agent, "What do I like?", context=User("ben"))

    assert model.instructions[0].startswith("Be brief.\n\nYou have long-term memory")
    # The note is there for both model calls of Ana's second run, never for Ben.
    assert ["Ana likes tea" in text for text in model.instructions] == (
        [False, True, True, True, False, False]
    )
    assert "Ana likes tea" in model.inputs[3][-1]["output"]
    assert model.inputs[5][-1]["output"] == "No saved notes match those words."
    (note,) = manager.get_all_memories()
    assert note.agent_id == "ana"


def test_latest_message_decides_which_notes_are_recalled(manager):
    manager.add_memory("Lunch is at noon", agent_id="a")
    manager.add_memory("The office is in Oslo", agent_id="a")
    model = ScriptedModel(say("noon"), say("Oslo"))
    agent = build(OpenAIAgentMemory(manager, "a"), model)
    session = SQLiteSession("one")
    run(agent, "When is lunch?", session=session)
    parts = [
        {"type": "input_text", "text": "Where is the office?"},
        {"type": "input_image", "image_url": "https://example.com/a.png"},
    ]
    run(agent, [*asyncio.run(session.get_items()), {"role": "user", "content": parts}])
    assert "noon" in model.instructions[0] and "Oslo" not in model.instructions[0]
    assert "Oslo" in model.instructions[1] and "noon" not in model.instructions[1]


def test_handoffs_keep_notes_apart(manager):
    manager.add_memory("Refunds take five days", agent_id="billing")
    model = ScriptedModel(call("transfer_to_billing", "{}"), say("five days"))
    billing = Agent(
        name="Billing",
        instructions=OpenAIAgentMemory(manager, "billing").instructions(),
        model=model,
    )
    front = Agent(
        name="Front",
        instructions=OpenAIAgentMemory(manager, "front").instructions(),
        model=model,
        handoffs=[billing],
    )
    run(front, "How long do refunds take?")
    assert ["five days" in text for text in model.instructions] == [False, True]


@pytest.mark.parametrize("is_async", [False, True])
def test_base_instructions_can_be_a_function(manager, is_async):
    def base(run, agent):
        return f"You are {agent.name}."

    async def async_base(run, agent):
        return base(run, agent)

    model = ScriptedModel(say("hi"))
    memory = OpenAIAgentMemory(manager, "a", instructions="")
    run(build(memory, model, async_base if is_async else base), "hello")
    assert model.instructions == ["You are Assistant."]


def test_a_missing_user_id_stops_the_run(manager):
    memory = OpenAIAgentMemory(manager, lambda run: run.context.user_id)
    with pytest.raises(ValueError, match="agent_id"):
        run(build(memory, ScriptedModel()), "hello", context=User(""))
    with pytest.raises(ValueError, match="agent_id"):
        OpenAIAgentMemory(manager, "")
