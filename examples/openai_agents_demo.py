"""
Long-term memory for an OpenAI Agents SDK agent, kept apart per user

Runs offline: a scripted model stands in for a real one. To use a real one,
remove model=..., set OPENAI_API_KEY and ask your own questions.

    pip install "agentic-memory-os[openai-agents]"
    python examples/openai_agents_demo.py
"""

import os
import sys
import tempfile
from dataclasses import dataclass

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents import Agent, Model, ModelResponse, RunConfig, Runner, Usage
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from agent_memory_sdk import MemoryManager, OpenAIAgentMemory


@dataclass
class User:
    user_id: str


class ScriptedModel(Model):
    """Saves a note first, then answers from the notes in its instructions"""

    def __init__(self):
        self.saved = False

    async def get_response(self, system_instructions, input, *args, **kwargs):
        notes = [x for x in system_instructions.splitlines() if x.startswith("- ")]
        print(f"  notes given to the model: {notes or 'none'}")
        if not self.saved:
            self.saved = True
            output = ResponseFunctionToolCall(
                type="function_call",
                call_id="1",
                name="save_memory",
                arguments='{"content": "Likes green tea"}',
            )
        else:
            text = "Green tea." if notes else "I don't know yet."
            part = ResponseOutputText(type="output_text", text=text, annotations=[])
            output = ResponseOutputMessage(
                id="1",
                type="message",
                role="assistant",
                status="completed",
                content=[part],
            )
        return ModelResponse([output], Usage(), None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def main():
    with tempfile.TemporaryDirectory() as folder:
        memory = OpenAIAgentMemory(
            MemoryManager(db_path=os.path.join(folder, "notes.db")),
            agent_id=lambda run: run.context.user_id,
        )
        agent = Agent(
            name="Assistant",
            instructions=memory.instructions("You are a helpful assistant."),
            tools=memory.tools,
            model=ScriptedModel(),
        )
        for user, question in [
            ("ana", "I like green tea"),
            ("ana", "Which tea do I like?"),
            ("ben", "Which tea do I like?"),
        ]:
            print(f"\n{user}: {question}")
            result = Runner.run_sync(
                agent,
                question,
                context=User(user),
                run_config=RunConfig(tracing_disabled=True),
            )
            print(f"  agent: {result.final_output}")


if __name__ == "__main__":
    main()
