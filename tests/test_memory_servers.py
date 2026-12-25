"""Notes over the REST API and the MCP server, driven the way clients use them."""

import asyncio
import json
import sys
from datetime import date

import pytest
from fastapi.testclient import TestClient

from agent_memory_sdk import MemoryManager, MemoryType
from agent_memory_sdk.api.server import create_app


def test_filters_apply_before_the_limit(tmp_path):
    manager = MemoryManager(db_path=str(tmp_path / "memory.db"))
    wanted = manager.add_memory(
        "note", MemoryType.SEMANTIC, "a", importance=9, tags=["keep"]
    )
    for _ in range(3):
        manager.add_memory("note", MemoryType.SEMANTIC, "b", importance=1)

    assert manager.search_memory("note", limit=1, min_importance=8) == [wanted]
    assert manager.search_memory("note", limit=1, tags=["keep", "other"]) == [wanted]
    assert manager.search_memory("note", limit=1, agent_id="a") == [wanted]
    assert len(manager.search_memory("note", limit=2, min_importance=0)) == 2
    assert manager.get_memory_stats()["by_agent"] == {"a": 1, "b": 3}
    assert (
        manager.get_memory_stats(agent_id="a")["importance_distribution"]["high"] == 1
    )


def test_rest_search_and_timeline(tmp_path):
    with TestClient(create_app(str(tmp_path / "api.db"))) as client:

        def create(content, agent, importance, tags):
            return client.post(
                "/memories",
                json={
                    "content": content,
                    "memory_type": "semantic",
                    "agent_id": agent,
                    "importance": importance,
                    "tags": tags,
                },
            ).json()["id"]

        first = create("paint batch", "a", 8, ["paint"])
        second = create("paint order", "b", 2, [])

        def found(response, key="memories"):
            assert response.status_code == 200, response.text
            return [item["id"] for item in response.json()[key]]

        assert found(client.post("/memories/search", json={"query": "paint"})) == [
            second,
            first,
        ]
        assert found(
            client.post("/memories/search", json={"query": "paint", "tags": ["paint"]})
        ) == [first]
        assert found(
            client.get("/memories/search", params={"q": "paint", "agent_id": "b"})
        ) == [second]
        assert found(
            client.get("/memories/search", params={"q": "paint", "min_importance": 5})
        ) == [first]

        today = date.today().isoformat()
        assert found(client.get("/memories/timeline"), "timeline") == [first, second]
        assert found(
            client.get("/memories/timeline", params={"start": today, "end": today}),
            "timeline",
        ) == [first, second]
        assert (
            found(
                client.get("/memories/timeline", params={"end": "2000-01-01"}),
                "timeline",
            )
            == []
        )
        assert (
            client.get("/memories/timeline", params={"start": "soon"}).status_code
            == 422
        )

        assert client.get(f"/memories/{first}").json()["content"] == "paint batch"
        assert client.get("/stats").json()["total_memories"] == 2


def test_mcp_server_over_stdio(tmp_path):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "agent_memory_sdk.integrations.mcp.memory_mcp_server",
            "--db-path",
            str(tmp_path / "mcp.db"),
        ],
    )

    async def scenario():
        async with stdio_client(server) as streams, ClientSession(
            *streams[:2]
        ) as session:
            await session.initialize()

            async def call(name, **arguments):
                return json.loads(
                    (await session.call_tool(name, arguments)).content[0].text
                )

            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert tools == {
                "search_memories",
                "create_memory",
                "update_memory",
                "delete_memory",
                "get_memory_stats",
            }
            memory = (
                await call(
                    "create_memory",
                    content="paint batch",
                    memory_type="semantic",
                    agent_id="a",
                    tags=["paint"],
                )
            )["memory"]
            assert (
                await call(
                    "search_memories", query="paint", agent_id="a", tags=["paint"]
                )
            )["memories"] == [memory]
            assert (await call("search_memories", query="paint", min_importance=9))[
                "memories"
            ] == []

            updated = await call(
                "update_memory", memory_id=memory["id"], content="paint order"
            )
            assert (updated["memory"]["content"], updated["memory"]["tags"]) == (
                "paint order",
                ["paint"],
            )
            assert (await call("get_memory_stats"))["by_type"] == {"semantic": 1}

            by_id = await session.read_resource(f"memory://{memory['id']}")
            assert json.loads(by_id.contents[0].text)["content"] == "paint order"
            summary = await session.read_resource("memory://summary")
            assert json.loads(summary.contents[0].text)["total_memories"] == 1

            assert (await call("delete_memory", memory_id=memory["id"]))["success"]
            assert not (await call("delete_memory", memory_id=memory["id"]))["success"]
            assert not (await call("update_memory", memory_id="missing", content="x"))[
                "success"
            ]

    asyncio.run(asyncio.wait_for(scenario(), 40))
