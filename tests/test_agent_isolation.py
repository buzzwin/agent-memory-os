"""Agents sharing one database must not see each other's notes."""

from types import SimpleNamespace

import pytest

from agent_memory_sdk import MemoryManager, MemoryType

MINE = "Refund budget is 50 dollars"
THEIRS = "Salary budget is 90k dollars"


@pytest.fixture
def manager(tmp_path):
    manager = MemoryManager(db_path=str(tmp_path / "notes.db"))
    manager.add_memory(MINE, MemoryType.SEMANTIC, agent_id="support")
    manager.add_memory(THEIRS, MemoryType.SEMANTIC, agent_id="hr")
    return manager


def check(result):
    assert MINE in str(result)
    assert THEIRS not in str(result)


def test_langgraph_searches_stay_with_the_agent(manager):
    pytest.importorskip("langgraph")
    from agent_memory_sdk.integrations.langgraph import MemoryGraph, MemoryNode
    from agent_memory_sdk.integrations.langgraph.memory_tool_node import (
        MemoryToolNode,
        create_memory_tools,
    )

    graph = MemoryGraph(manager, "support")
    check(graph._enhance_input_with_memory({"input": "what is the budget?"}))
    check(graph.search_memories("the budget"))
    assert graph.get_memory_stats()["semantic_memories"] == 1

    node = MemoryNode(manager, "support")
    search = {"memory_operation": {"type": "search", "query": "the budget"}}
    check(node(search)["memory_result"])
    stats = node({"memory_operation": {"type": "stats"}})["memory_result"]["stats"]
    assert stats["semantic_memories"] == 1

    toolsets = [
        MemoryToolNode(manager, "support")._tools,
        create_memory_tools(manager, "support"),
        graph.memory_tool_node.tools_by_name.values(),
    ]
    for tools in toolsets:
        tools = {tool.name: tool for tool in tools}
        check(tools["search_memories"].invoke({"query": "the budget"}))
        if "get_memory_stats" in tools:
            assert "Semantic Memories: 1" in tools["get_memory_stats"].invoke({})


def test_langgraph_state_stays_with_the_agent(manager):
    pytest.importorskip("langgraph")
    from agent_memory_sdk.integrations.langgraph.memory_state import MemoryState

    state = MemoryState(manager, "support")
    check(state.search_memories("the budget"))
    assert state.get_memory_stats()["semantic_memories"] == 1


def test_langchain_searches_stay_with_the_agent(manager):
    pytest.importorskip("langchain_community")  # brings the older chains
    from agent_memory_sdk.integrations.langchain import (
        MemoryAwareAgent,
        MemoryChain,
        MemoryTool,
    )

    tool = MemoryTool(memory_manager=manager, agent_id="support")
    check(tool.run("search_memories: the budget"))

    fields = dict(memory_manager=manager, agent_id="support", session_id="s")
    prompts = []
    llm = SimpleNamespace(invoke=lambda prompt: prompts.append(prompt) or "ok")

    chain = MemoryChain.model_construct(
        **fields,
        llm=llm,
        retrieve_memories=True,
        memory_limit=5,
        store_inputs=False,
        store_outputs=False,
    )
    check(chain.search_memories("the budget"))
    chain.invoke({"input": "what is the budget?"})
    check(prompts.pop())

    agent = object.__new__(MemoryAwareAgent)
    vars(agent).update(
        fields,
        executor=SimpleNamespace(
            invoke=lambda inputs: prompts.append(inputs) or {"text": "ok"}
        ),
    )
    check(agent.search_memories("the budget"))
    assert agent.get_memory_stats()["semantic_memories"] == 1
    agent.run("what is the budget?")
    check(prompts.pop())


def test_the_manager_can_still_search_every_agent(manager):
    assert len(manager.search_memory("budget")) == 2
