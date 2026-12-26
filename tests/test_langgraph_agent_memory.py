"""Use AgentMemory and the LangGraph nodes inside real graphs."""

import asyncio
import operator
from dataclasses import dataclass
from typing import Annotated, TypedDict

import pytest

pytest.importorskip("langgraph")

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.runtime import Runtime

from agent_memory_sdk import AgentMemory, MemoryManager, MemoryType
from agent_memory_sdk.integrations.langgraph import (
    MemoryGraph,
    MemoryNode,
    create_memory_tools,
)


@dataclass
class User:
    user_id: str


@pytest.fixture
def manager(tmp_path):
    return MemoryManager(db_path=str(tmp_path / "notes.db"))


def chat_graph(memory, replies, prompts, run_async=False):
    replies = iter(replies)

    def chat(state: MessagesState, runtime: Runtime[User]):
        prompts.append(memory.prompt(state["messages"], runtime))
        return {"messages": [next(replies)]}

    async def achat(state: MessagesState, runtime: Runtime[User]):
        prompts.append(await memory.aprompt(state["messages"], runtime))
        return {"messages": [next(replies)]}

    graph = StateGraph(MessagesState, context_schema=User)
    graph.add_node("chat", achat if run_async else chat)
    graph.add_node("tools", ToolNode(memory.tools))
    graph.add_edge(START, "chat")
    graph.add_conditional_edges("chat", tools_condition)
    graph.add_edge("tools", "chat")
    return graph.compile(checkpointer=InMemorySaver())


def save(content):
    call = {"name": "save_memory", "args": {"content": content}, "id": "1"}
    return AIMessage("", tool_calls=[call])


@pytest.mark.parametrize("run_async", [False, True])
def test_each_user_is_remembered_across_threads(manager, run_async):
    prompts = []
    memory = AgentMemory(manager, lambda runtime: runtime.context.user_id)
    replies = [save("Ana likes tea"), AIMessage("ok"), AIMessage("tea"), AIMessage("?")]
    graph = chat_graph(memory, replies, prompts, run_async)

    def ask(text, user, thread):
        options = dict(
            config={"configurable": {"thread_id": thread}}, context=User(user)
        )
        state = {"messages": [HumanMessage(text)]}
        if run_async:
            return asyncio.run(graph.ainvoke(state, **options))
        return graph.invoke(state, **options)

    ask("I like tea", "ana", "one")
    ask("What do I like?", "ana", "two")
    assert '"Ana likes tea"' in prompts[-1]
    ask("What do I like?", "ben", "three")
    assert "Ana" not in prompts[-1]
    (note,) = manager.get_all_memories()
    assert (note.agent_id, note.session_id) == ("ana", "one")


def test_memory_node_updates_only_its_own_field(manager):
    class State(TypedDict, total=False):
        log: Annotated[list, operator.add]
        topic: str
        memory_operation: dict
        memory_result: dict

    manager.add_memory("The office is in Oslo", agent_id="a")
    graph = StateGraph(State)
    graph.add_node("memory", MemoryNode(manager, "a"))
    graph.add_node("other", lambda state: {"topic": "changed"})
    graph.add_edge(START, "memory")
    graph.add_edge(START, "other")
    result = graph.compile().invoke(
        {
            "log": ["one"],
            "topic": "first",
            "memory_operation": {"type": "search", "query": "office"},
        }
    )
    assert result["log"] == ["one"]
    assert result["topic"] == "changed"
    assert result["memory_result"]["results"] == ["The office is in Oslo"]


def test_memory_graph_recalls_from_chat_messages(manager):
    manager.add_memory("The office is in Oslo", MemoryType.SEMANTIC, agent_id="a")
    memory = MemoryGraph(manager, "a")
    graph = memory.create_graph()
    graph.add_node("chat", lambda state: {"output": state["memory_context"]})
    graph.add_edge(START, "chat")
    result = memory.run({"messages": [("user", "Where is the office?")]})
    assert "Oslo" in result["output"]


def test_unusable_settings_are_reported(manager, tmp_path):
    with pytest.raises(ValueError, match="AgentMemory"):
        create_memory_tools(manager, lambda runtime: "ana")
    with pytest.raises(ValueError):
        AgentMemory(manager, "")
    with pytest.warns(DeprecationWarning, match="checkpointer"):
        MemoryGraph(manager, "a", checkpoint_dir=str(tmp_path))
