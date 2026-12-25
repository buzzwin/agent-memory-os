import sqlite3

import pytest

from agent_memory_sdk import MemoryManager, MemoryType
from agent_memory_sdk.events import SQLiteEventJournal
from agent_memory_sdk.events.migrations import APPLICATION_ID, INITIAL_SCHEMA
from agent_memory_sdk.events.projections import (
    ProjectionDefinition,
    ProjectionDocument,
    SQLiteProjectionStore,
)
from agent_memory_sdk.events.strategies import (
    EventHistoryStrategy,
    HybridMemoryStrategy,
    RetrievalRequest,
    SemanticMemoryStrategy,
)
from tests.test_events import draft


def test_projections_replay_migrate_and_redact(tmp_path):
    path = tmp_path / "events.sqlite"
    with sqlite3.connect(path) as connection:
        for statement in INITIAL_SCHEMA:
            connection.execute(statement)
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        connection.execute("PRAGMA user_version = 1")
    journal = SQLiteEventJournal(
        path, tenant_id="tenant", agent_id="agent", may_redact=True
    )
    store = SQLiteProjectionStore(journal)
    definition = ProjectionDefinition(name="observations", version=1, algorithm="copy")

    def project(event):
        return ProjectionDocument(kind="episodic", content=event.payload)

    journal.append_events([draft("one"), draft("two")])
    first = store.build_projection(definition, project, batch_size=1)
    assert (first.checkpoint, first.processed, first.generated, first.has_more) == (
        1,
        1,
        1,
        True,
    )
    assert store.build_projection(definition, project).checkpoint == 2
    assert store.build_projection(definition, project).processed == 0
    assert [row.source_event_id for row in store.list_projections(definition)] == [
        "one",
        "two",
    ]

    def fail(event):
        raise RuntimeError("projector failed")

    before = store.list_projections(definition)
    with pytest.raises(RuntimeError, match="projector failed"):
        store.rebuild_projection(definition, fail)
    assert store.list_projections(definition) == before

    assert journal.redact_event("two", actor="admin", reason="privacy")
    assert [row.source_event_id for row in store.list_projections(definition)] == [
        "one"
    ]
    rebuilt = store.rebuild_projection(definition, project)
    assert (rebuilt.checkpoint, rebuilt.processed, rebuilt.generated) == (2, 2, 1)
    other = SQLiteProjectionStore(
        SQLiteEventJournal(path, tenant_id="other", agent_id="agent")
    )
    assert other.list_projections(definition) == []
    with pytest.raises(ValueError, match="changed"):
        store.rebuild_projection(
            definition.model_copy(update={"algorithm": "different"}), project
        )


def test_all_strategies_use_common_response_and_validate_evidence(tmp_path):
    journal = SQLiteEventJournal(
        tmp_path / "events.sqlite",
        tenant_id="tenant",
        agent_id="agent",
        may_redact=True,
    )
    journal.append_event(draft("one", payload={"fact": "coffee"}))
    manager = MemoryManager(
        store_type="sqlite", db_path=str(tmp_path / "memory.sqlite")
    )
    memory = manager.add_memory(
        "coffee preference",
        MemoryType.SEMANTIC,
        agent_id="agent",
        session_id="first",
        metadata={"evidence": "one"},
    )
    manager.add_memory("coffee private", MemoryType.SEMANTIC, agent_id="other")
    semantic = SemanticMemoryStrategy(
        manager,
        tenant_id="tenant",
        agent_id="agent",
        source_event_id=lambda record: record.metadata.get("evidence"),
    )
    direct = EventHistoryStrategy(journal)
    hybrid = HybridMemoryStrategy(semantic, journal)
    request = RetrievalRequest(text="coffee", session_id="first")
    assert [item.id for item in semantic.search_memory(request).items] == [memory.id]
    assert [item.id for item in direct.search_memory(request).items] == ["one"]
    result = hybrid.search_memory(request)
    assert [item.id for item in result.items] == [memory.id, "one"]
    assert result.evidence["one"].payload == {"fact": "coffee"}
    assert result.latency_seconds >= 0
    assert result.trust == "untrusted"
    assert result.cost is None
    assert journal.redact_event("one", actor="admin", reason="privacy")
    assert hybrid.search_memory(request).items == []


def test_postgresql_journal_and_projections():
    import os
    from concurrent.futures import ThreadPoolExecutor

    from agent_memory_sdk.events.models import EventQuery
    from agent_memory_sdk.events.postgresql import PostgreSQLEventJournal
    from agent_memory_sdk.events.projections import SQLProjectionStore

    dsn = os.getenv("TEST_EVENT_JOURNAL_POSTGRES_DSN")
    if not dsn:
        pytest.skip(
            "configure TEST_EVENT_JOURNAL_POSTGRES_DSN for a disposable database"
        )

    from uuid import uuid4

    tenant = str(uuid4())
    journal = PostgreSQLEventJournal(
        dsn, tenant_id=tenant, agent_id="agent", may_redact=True
    )
    outsiders = PostgreSQLEventJournal(
        dsn, tenant_id=tenant + "-other", agent_id="agent"
    )
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(
            executor.map(
                lambda index: journal.append_event(draft(str(index % 4))),
                range(8),
            )
        )
    assert sorted({result.sequence for result in results}) == [1, 2, 3, 4]
    assert results[:4] == results[4:]
    assert len(journal.search_events(EventQuery(text="coffee tuesday")).events) == 4
    assert not outsiders.search_events(EventQuery(text="coffee")).events
    assert outsiders.get_event("0") is None

    definition = ProjectionDefinition(name="copy", version=1, algorithm="copy")
    store = SQLProjectionStore(journal)
    assert (
        store.build_projection(
            definition,
            lambda event: ProjectionDocument(kind="fact", content=event.payload),
        ).generated
        == 4
    )
    assert journal.redact_event("0", actor="operator", reason="test")
    assert journal.get_event("0") is None
    assert len(journal.search_events(EventQuery(text="coffee")).events) == 3
    assert all(
        value.source_event_id != "0" for value in store.list_projections(definition)
    )
