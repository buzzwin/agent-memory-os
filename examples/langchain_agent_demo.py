"""
Long-term memory for a LangChain create_agent agent

Runs offline: a scripted model stands in for a real one. To use a real model,
pass its name to create_agent instead, for example "openai:gpt-5.5".

    pip install "agentic-memory-os[langchain]"
    python examples/langchain_agent_demo.py
"""

import os
import sys
import tempfile

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent_memory_sdk import MemoryManager, MemoryMiddleware


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        print(f"\n--- What the model receives ---\n{messages[0].text}")
        return super()._generate(messages, *args, **kwargs)


def main():
    save = {
        "name": "save_memory",
        "args": {"content": "The user prefers dark mode in the editor"},
        "id": "call_1",
    }
    replies = [
        AIMessage("", tool_calls=[save]),
        AIMessage("I'll remember that."),
        AIMessage("You prefer dark mode."),
    ]
    with tempfile.TemporaryDirectory() as folder:
        memory = MemoryManager(db_path=os.path.join(folder, "notes.db"))
        agent = create_agent(
            ScriptedModel(messages=iter(replies)),
            middleware=[MemoryMiddleware(memory, agent_id="assistant")],
        )
        # Two separate conversations. Only the saved note connects them.
        for question in ("I like my editor dark", "Which editor mode do I like?"):
            result = agent.invoke({"messages": [("user", question)]})
            print(f"\nUser: {question}\nAgent: {result['messages'][-1].text}")


if __name__ == "__main__":
    main()
