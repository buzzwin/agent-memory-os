"""Call a running REST server through both Python clients."""

import asyncio
import inspect
import socket
import threading
import time

import pytest

pytest.importorskip("aiohttp")
uvicorn = pytest.importorskip("uvicorn")

from agent_memory_sdk import MemoryType
from agent_memory_sdk.api import AsyncMemoryAPIClient, MemoryAPIClient, create_app
from agent_memory_sdk.api.models import (
    MemoryCreateRequest,
    MemorySearchRequest,
    MemoryUpdateRequest,
)


@pytest.fixture
def url(tmp_path):
    app = create_app(str(tmp_path / "notes.db"))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        thread = threading.Thread(target=server.run, args=([listener],), daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        server.should_exit = True
        thread.join(10)


async def use(client):
    async def get(result):
        return await result if inspect.isawaitable(result) else result

    semantic = MemoryType.SEMANTIC
    note = await get(
        client.create_memory(
            MemoryCreateRequest(content="Ana likes tea", memory_type=semantic)
        )
    )
    assert note.memory_type == semantic
    await get(
        client.create_agent_memory(
            "ben", MemoryCreateRequest(content="Ben likes tea", memory_type=semantic)
        )
    )
    found = await get(
        client.search_memories(MemorySearchRequest(query="tea", memory_type=semantic))
    )
    assert len(found.memories) == 2
    changed = await get(
        client.update_memory(
            note.id, MemoryUpdateRequest(content="Ana likes coffee", importance=7)
        )
    )
    assert (changed.content, changed.importance) == ("Ana likes coffee", 7)
    assert (await get(client.get_memory(note.id))).content == "Ana likes coffee"
    assert len((await get(client.quick_search("coffee"))).memories) == 1
    assert len((await get(client.get_agent_memories("ben"))).memories) == 1
    await get(client.delete_memory(note.id))
    assert len((await get(client.list_memories()))["memories"]) == 1


def test_client(url):
    with MemoryAPIClient(url) as client:
        asyncio.run(use(client))


def test_async_client(url):
    async def main():
        async with AsyncMemoryAPIClient(url) as client:
            await use(client)

    asyncio.run(main())
