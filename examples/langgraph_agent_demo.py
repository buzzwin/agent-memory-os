"""
Long-term memory in a LangGraph chat graph, kept apart per user

Runs offline: scripted replies stand in for a model. With a real one, use
model.bind_tools(memory.tools) and the lines marked below.

    pip install "agentic-memory-os[langgraph]"
    python examples/langgraph_agent_demo.py
"""

import os
import sys
import tempfile
from dataclasses import dataclass

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.runtime import Runtime

from agent_memory_sdk import AgentMemory, MemoryManager


@dataclass
class User:
    user_id: str


def build(memory, replies):
    def chat(state: MessagesState, runtime: Runtime[User]):
        prompt = memory.prompt(state["messages"], runtime)
        notes = [line for line in prompt.splitlines() if line.startswith("- ")]
        print(f"  notes given to the model: {notes or 'none'}")
        # With a real model:
        # reply = model.invoke([SystemMessage(prompt), *state["messages"]])
        return {"messages": [next(replies)]}

    graph = StateGraph(MessagesState, context_schema=User)
    graph.add_node("chat", chat)
    graph.add_node("tools", ToolNode(memory.tools))
    graph.add_edge(START, "chat")
    graph.add_conditional_edges("chat", tools_condition)
    graph.add_edge("tools", "chat")
    return graph.compile(checkpointer=InMemorySaver())


def main():
    save = {"name": "save_memory", "args": {"content": "Likes green tea"}, "id": "1"}
    replies = iter(
        [
            AIMessage("", tool_calls=[save]),
            AIMessage("I'll remember that."),
            AIMessage("Green tea."),
            AIMessage("I don't know yet."),
        ]
    )
    with tempfile.TemporaryDirectory() as folder:
        manager = MemoryManager(db_path=os.path.join(folder, "notes.db"))
        memory = AgentMemory(manager, agent_id=lambda run: run.context.user_id)
        graph = build(memory, replies)
        conversations = [
            ("ana", "I like green tea"),
            ("ana", "Which tea do I like?"),
            ("ben", "Which tea do I like?"),
        ]
        for thread, (user, question) in enumerate(conversations):
            print(f"\n{user}: {question}")
            result = graph.invoke(
                {"messages": [("user", question)]},
                config={"configurable": {"thread_id": str(thread)}},
                context=User(user),
            )
            print(f"  agent: {result['messages'][-1].text}")


if __name__ == "__main__":
    main()
