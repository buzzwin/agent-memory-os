"""Reading notes back from the PostgreSQL store."""

import os
from datetime import datetime
from uuid import uuid4

import pytest

from agent_memory_sdk import MemoryManager, MemoryType
from agent_memory_sdk.store.postgresql_store import PostgreSQLStore


def test_row_conversion_accepts_decoded_jsonb():
    """psycopg2 returns JSONB columns as Python values, not JSON text."""
    store = object.__new__(PostgreSQLStore)
    row = {
        "id": "memory-1",
        "content": "hello",
        "memory_type": "semantic",
        "agent_id": "agent",
        "session_id": None,
        "timestamp": datetime(2026, 1, 1),
        "metadata": {"source": "test"},
        "embedding": [0.5, 1.0],
        "importance": 7.0,
        "tags": ["a"],
        "last_accessed": None,
    }

    memory = store._row_to_memory(row)
    assert (memory.metadata, memory.embedding, memory.tags) == (
        {"source": "test"},
        [0.5, 1.0],
        ["a"],
    )

    empty = store._row_to_memory(
        {**row, "metadata": None, "embedding": None, "tags": None}
    )
    assert (empty.metadata, empty.embedding, empty.tags) == ({}, None, [])


def test_notes_round_trip():
    dsn = os.getenv("TEST_EVENT_JOURNAL_POSTGRES_DSN")
    if not dsn:
        pytest.skip(
            "configure TEST_EVENT_JOURNAL_POSTGRES_DSN for a disposable database"
        )

    agent = str(uuid4())
    manager = MemoryManager(store_type="postgresql", connection_string=dsn)
    first = manager.add_memory(
        "The paint batch is BX91-872",
        MemoryType.SEMANTIC,
        agent,
        "morning",
        metadata={"source": {"line": 4}},
        importance=8,
        tags=["paint", "batch"],
    )
    second = manager.add_memory("Handover complete", agent_id=agent)

    assert manager.get_memory(first.id) == first
    assert first in manager.search_memory("paint batch", MemoryType.SEMANTIC, limit=100)
    assert manager.get_memories_by_agent(agent) == [second, first]
    assert manager.get_episodic_memories(agent_id=agent) == [second]
    assert manager.get_timeline(agent_id=agent) == [first, second]

    updated = manager.update_memory(
        first.id, content="The paint batch is BX91-900", tags=[]
    )
    assert manager.get_memory(first.id) == updated

    assert manager.delete_memory(first.id)
    assert manager.get_memory(first.id) is None
    assert manager.get_memories_by_agent(agent) == [second]
    assert manager.delete_memory(second.id)


def test_connection_string_from_the_environment(monkeypatch):
    monkeypatch.setattr(PostgreSQLStore, "_ensure_table_exists", lambda self: None)
    monkeypatch.setenv("POSTGRESQL_CONNECTION_STRING", "postgresql://db.example/notes")
    assert PostgreSQLStore().connection_string == "postgresql://db.example/notes"
    assert "@other:" in PostgreSQLStore(host="other").connection_string
    assert PostgreSQLStore("postgresql://given").connection_string.endswith("given")


def test_pinecone_is_reported_as_unfinished():
    with pytest.raises(NotImplementedError, match="sqlite or postgresql"):
        MemoryManager(store_type="pinecone")
