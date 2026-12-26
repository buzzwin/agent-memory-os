import os
import sqlite3
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from agent_memory_sdk.models import MemoryEntry, MemoryType
from agent_memory_sdk.store.sqlite_store import SQLiteStore
from agent_memory_sdk.store.text_search import search_terms

DARK = "The user prefers dark mode in the editor"
LIGHT = "The dashboard has a light theme"
PAINT = "Paint batch BX91-872 was used in the hallway"
AUTH = "Authentication uses short-lived tokens"


@pytest.fixture(params=["sqlite", "postgresql"])
def store(request, tmp_path):
    if request.param == "sqlite":
        yield SQLiteStore(str(tmp_path / "notes.db"))
        return
    dsn = os.getenv("TEST_EVENT_JOURNAL_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set TEST_EVENT_JOURNAL_POSTGRES_DSN for PostgreSQL tests")
    from psycopg2.extensions import make_dsn

    from agent_memory_sdk.store.postgresql_store import PostgreSQLStore

    schema = f"notes_{uuid4().hex}"
    import psycopg2

    connection = psycopg2.connect(dsn)
    connection.autocommit = True
    connection.cursor().execute(f"CREATE SCHEMA {schema}")
    try:
        yield PostgreSQLStore(make_dsn(dsn, options=f"-csearch_path={schema}"))
    finally:
        connection.cursor().execute(f"DROP SCHEMA {schema} CASCADE")
        connection.close()


def save(store, *contents, **fields):
    start = datetime(2026, 1, 1)
    notes = [
        MemoryEntry(
            content=content,
            memory_type=MemoryType.SEMANTIC,
            timestamp=start + timedelta(minutes=minute),
            **fields,
        )
        for minute, content in enumerate(contents)
    ]
    assert all(store.save_memory(note) for note in notes)
    return notes


def found(store, query, **filters):
    return [note.content for note in store.search_memories(query=query, **filters)]


@pytest.mark.parametrize(
    "query, expected",
    [
        ("dark mode", DARK),
        ("mode dark", DARK),
        ("editor preferences", DARK),
        ("does the user like dark themes?", DARK),
        ("BX91-872", PAINT),
        ("which paint did we use?", PAINT),
        ("DARK MODE", DARK),
        ("auth", AUTH),  # part of a word
        ("short-lived", AUTH),
    ],
)
def test_finds_the_note_first(store, query, expected):
    save(store, DARK, LIGHT, PAINT, AUTH)
    assert found(store, query)[0] == expected


def test_unrelated_queries_find_nothing(store):
    save(store, DARK, LIGHT, PAINT, AUTH)
    for query in ("what is the weather", "is it in the", "?!", "100%", "_"):
        assert found(store, query) == []


def test_ranking_and_limit(store):
    exact = "Ship the blue release on Friday"
    both = "The release notes mention a blue banner"
    one = "The release was late"
    save(store, exact, both, one)
    assert found(store, "blue release") == [exact, both, one]
    assert found(store, "blue release", limit=1) == [exact]


def test_whole_words_come_before_parts_of_words(store):
    save(store, "Modern art", "Plan the party")
    assert found(store, "art") == ["Modern art", "Plan the party"]
    assert found(store, "art", limit=1) == ["Modern art"]


def test_filters_apply_to_word_matches(store):
    save(store, "blue door", agent_id="a", session_id="one")
    save(store, "blue window", agent_id="b", session_id="two")
    assert found(store, "something blue", agent_id="a") == ["blue door"]
    assert found(store, "something blue", session_id="two") == ["blue window"]
    assert found(store, "something blue", memory_type=MemoryType.EPISODIC) == []


def test_index_follows_edits_and_deletes(store):
    (note,) = save(store, "The walls are green")
    note.content = "The walls are purple"
    store.save_memory(note)
    store.save_memory(note)
    assert found(store, "green paint") == []
    assert found(store, "purple paint") == ["The walls are purple"]
    assert store.delete_memory(note.id)
    assert found(store, "purple paint") == []


@pytest.mark.parametrize(
    "query",
    ["dark' OR 1=1 --", 'dark" OR "x', "dark AND (", "NEAR(dark", "dark:*", "dark\\"],
)
def test_query_syntax_is_treated_as_text(store, query):
    save(store, DARK)
    assert found(store, query) == [DARK]


def test_other_scripts_and_long_queries(store):
    save(store, "用户喜欢深色模式", "Le café est fermé", "हिन्दी भाषा")
    assert found(store, "深色") == ["用户喜欢深色模式"]
    assert found(store, "fermé le café") == ["Le café est fermé"]
    assert found(store, "भाषा हिन्दी") == ["हिन्दी भाषा"]
    long_query = " ".join(f"word{number}" for number in range(5000)) + " café"
    assert found(store, long_query) == ["Le café est fermé"]


def test_empty_query_lists_newest_first(store):
    save(store, DARK, LIGHT)
    assert found(store, "") == [LIGHT, DARK]


def test_existing_sqlite_notes_are_indexed(tmp_path):
    path = str(tmp_path / "old.db")
    store = SQLiteStore(path)
    save(store, DARK, LIGHT)
    with sqlite3.connect(path) as connection:  # as version 2.0.1 left it
        for trigger in ("insert", "update", "delete"):
            connection.execute(f"DROP TRIGGER memory_search_{trigger}")
        connection.execute("DROP TABLE memory_search")
        connection.execute("DROP TABLE memory_search_ids")
    store = SQLiteStore(path)
    assert found(store, "mode dark") == [DARK]
    connection = sqlite3.connect(path)
    connection.execute("DELETE FROM memories WHERE content = ?", (DARK,))
    connection.commit()
    connection.execute("VACUUM")
    connection.close()
    assert found(SQLiteStore(path), "theme light") == [LIGHT]
    assert found(store, "mode dark") == []


def test_search_terms():
    assert search_terms("What does the user's editor, EDITOR look like?") == [
        "user",
        "editor",
        "look",
        "like",
    ]
    assert search_terms("what is it?") == []
