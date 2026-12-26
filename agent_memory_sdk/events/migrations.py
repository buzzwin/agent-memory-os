"""Versioned SQLite journal schema. Migrations run in a write transaction."""

import sqlite3

from .aat import AAT_SCHEMA, SQLITE_AAT_TRIGGERS
from .chain import CHAIN_SCHEMA, SQLITE_CHAIN_TRIGGERS

APPLICATION_ID = 0x414D4F53
SCHEMA_VERSION = 3
# Used only once Agent Audit Trail records are turned on. Versions that cannot
# write those records then refuse the file, so none can go missing.
AAT_SCHEMA_VERSION = 4

INITIAL_SCHEMA = (
    """CREATE TABLE journal_events (
        row_id INTEGER PRIMARY KEY,
        position INTEGER NOT NULL,
        tenant_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        event_id TEXT NOT NULL,
        stream_id TEXT NOT NULL,
        sequence INTEGER NOT NULL,
        UNIQUE (tenant_id, agent_id, position),
        UNIQUE (tenant_id, agent_id, event_id),
        UNIQUE (tenant_id, agent_id, stream_id, sequence)
    )""",
    """CREATE TABLE journal_content (
        row_id INTEGER PRIMARY KEY REFERENCES journal_events(row_id),
        tenant_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        position INTEGER NOT NULL,
        session_id TEXT NOT NULL,
        stream_id TEXT NOT NULL,
        correlation_id TEXT,
        causation_id TEXT,
        event_type TEXT NOT NULL,
        body TEXT NOT NULL
    )""",
    """CREATE INDEX journal_timeline
       ON journal_content (tenant_id, agent_id, timestamp, position)""",
    """CREATE INDEX journal_causation
       ON journal_content (tenant_id, agent_id, causation_id, timestamp, position)""",
    """CREATE INDEX journal_correlation
       ON journal_content (tenant_id, agent_id, correlation_id, timestamp, position)""",
    "CREATE VIRTUAL TABLE journal_search USING fts5(body, tokenize='unicode61')",
    """CREATE TABLE journal_redactions (
        row_id INTEGER PRIMARY KEY REFERENCES journal_events(row_id),
        actor TEXT NOT NULL,
        reason TEXT NOT NULL,
        timestamp TEXT NOT NULL
    )""",
    """CREATE TRIGGER journal_event_no_update BEFORE UPDATE ON journal_events
       BEGIN SELECT RAISE(ABORT, 'journal events are immutable'); END""",
    """CREATE TRIGGER journal_event_no_delete BEFORE DELETE ON journal_events
       BEGIN SELECT RAISE(ABORT, 'journal event identifiers are reserved'); END""",
    """CREATE TRIGGER journal_content_no_update BEFORE UPDATE ON journal_content
       BEGIN SELECT RAISE(ABORT, 'journal content is immutable'); END""",
    """CREATE TRIGGER journal_content_governed_delete BEFORE DELETE ON journal_content
       WHEN NOT EXISTS (SELECT 1 FROM journal_redactions WHERE row_id = OLD.row_id)
       BEGIN SELECT RAISE(ABORT, 'journal deletion requires an audit record'); END""",
    """CREATE TRIGGER journal_content_index_delete AFTER DELETE ON journal_content
       BEGIN DELETE FROM journal_search WHERE rowid = OLD.row_id; END""",
    """CREATE TRIGGER journal_audit_no_update BEFORE UPDATE ON journal_redactions
       BEGIN SELECT RAISE(ABORT, 'journal audit entries are immutable'); END""",
    """CREATE TRIGGER journal_audit_no_delete BEFORE DELETE ON journal_redactions
       BEGIN SELECT RAISE(ABORT, 'journal audit entries are reserved'); END""",
)


PROJECTION_SCHEMA = (
    """CREATE TABLE journal_projection_checkpoints (
        tenant_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        name TEXT NOT NULL,
        version INTEGER NOT NULL,
        algorithm TEXT NOT NULL,
        model TEXT,
        position INTEGER NOT NULL,
        PRIMARY KEY (tenant_id, agent_id, name, version)
    )""",
    """CREATE TABLE journal_projections (
        source_row_id INTEGER NOT NULL REFERENCES journal_content(row_id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        version INTEGER NOT NULL,
        generated_at TEXT NOT NULL,
        document TEXT NOT NULL,
        PRIMARY KEY (source_row_id, name, version)
    )""",
)


def migrate(connection, *, aat=False) -> bool:
    """Bring the file up to date. Return whether it holds Agent Audit Trail records."""
    application_id = connection.execute("PRAGMA application_id").fetchone()[0]
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if application_id == APPLICATION_ID and version == AAT_SCHEMA_VERSION:
        return True
    if application_id == 0 and version == 0:
        existing = connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        if existing:
            raise ValueError(
                "expected an empty SQLite file or a supported journal database"
            )
        try:
            for statement in INITIAL_SCHEMA:
                connection.execute(statement)
        except sqlite3.OperationalError as error:
            if "no such module: fts5" in str(error):
                raise RuntimeError(
                    "the journal requires SQLite compiled with FTS5"
                ) from error
            raise
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        version = 1
    elif application_id != APPLICATION_ID or version not in (1, 2, 3):
        raise ValueError(
            "expected an empty SQLite file or a supported journal database"
        )

    if version == 1:
        for statement in PROJECTION_SCHEMA:
            connection.execute(statement)
    if version < SCHEMA_VERSION:
        for statement in (*CHAIN_SCHEMA, *SQLITE_CHAIN_TRIGGERS):
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    if aat:
        for statement in (*AAT_SCHEMA, *SQLITE_AAT_TRIGGERS):
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {AAT_SCHEMA_VERSION}")
    return aat
