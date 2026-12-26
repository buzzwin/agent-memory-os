"""Check the LangGraph wrapper and callbacks against current LangChain."""

import logging

import pytest

pytest.importorskip("langgraph")

from langgraph.graph import END

from agent_memory_sdk import MemoryManager, MemoryType
from agent_memory_sdk.integrations.langgraph import MemoryGraph


@pytest.fixture
def manager(tmp_path):
    return MemoryManager(db_path=str(tmp_path / "notes.db"))


def build(manager, node, state_fields=None):
    memory = MemoryGraph(manager, "a")
    graph = memory.create_graph(state_fields)
    graph.add_node("answer", node)
    graph.set_entry_point("memory")
    graph.add_edge("memory", "answer")
    graph.add_edge("answer", END)
    return memory


def test_state_and_memory_reach_the_nodes(manager):
    manager.add_memory("The office is in Oslo", MemoryType.SEMANTIC, agent_id="a")
    memory = build(
        manager,
        lambda state: {
            "output": f"{state['input']} {state['memory_context']} {state['city']}"
        },
        {"city": str},
    )
    result = memory.run({"input": "Where is the office?", "city": "Oslo?"})
    assert result["output"].startswith("Where is the office?")
    assert "The office is in Oslo" in result["output"]
    assert result["output"].endswith("Oslo?")
    assert "Graph output" in memory.search_memories("graph output")[0]


def test_memory_operations_and_default_fields(manager):
    memory = build(manager, lambda state: {"output": state["tone"]}, {"tone": "calm"})
    operation = {"type": "learn_fact", "fact": "Lunch is at noon"}
    result = memory.run({"input": "hi", "memory_operation": operation})
    assert result["memory_result"]["success"]
    assert result["output"] == "calm"
    assert memory.run({"input": "hi", "tone": "loud"})["output"] == "loud"
    assert memory.search_memories("lunch") == ["Lunch is at noon"]


def test_callbacks_record_create_agent_runs(manager, caplog):
    pytest.importorskip("langchain.agents.middleware")
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    from agent_memory_sdk.integrations.langchain import (
        MemoryCallbackHandler,
        MemoryTool,
    )

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    arguments = {"query": "learn_fact: The sky is blue"}
    use_tool = {"name": "memory_tool", "args": arguments, "id": "1"}
    agent = create_agent(
        Model(messages=iter([AIMessage("", tool_calls=[use_tool]), AIMessage("ok")])),
        tools=[MemoryTool(memory_manager=manager, agent_id="a")],
    )
    with caplog.at_level(logging.WARNING, logger="langchain_core.callbacks.manager"):
        agent.invoke(
            {"messages": [("user", "hi")]},
            config={"callbacks": [MemoryCallbackHandler(manager, "a")]},
        )
    assert caplog.messages == []
    notes = [note.content for note in manager.get_all_memories()]
    assert any(note.startswith("Tool output: Successfully learned") for note in notes)


def test_memory_aware_agent_points_to_the_middleware(manager):
    pytest.importorskip("langchain_classic")
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

    from agent_memory_sdk.integrations.langchain import MemoryAwareAgent

    agent = create_agent(GenericFakeChatModel(messages=iter([])))
    with pytest.raises(TypeError, match="MemoryMiddleware"):
        MemoryAwareAgent(agent, manager, "a")
