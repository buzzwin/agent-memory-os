"""SQLite storage and structured historical investigation."""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from itertools import islice
from time import monotonic
from typing import Any, ContextManager, Iterable, List, Optional, Tuple

from .migrations import migrate
from .models import (
    EventCursor,
    EventDraft,
    EventPage,
    EventQuery,
    HistoricalContext,
    RecordedEvent,
    json_bytes,
    time_key,
)

MAX_EVENT_BYTES = 64 * 1024
MAX_BATCH_SIZE = 100


class EventConflict(ValueError):
    """The scoped event ID is already reserved for different or removed content."""


class QueryBudgetExceeded(RuntimeError):
    """SQLite interrupted a history query after it reached its budget."""


def _identifier(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        raise ValueError("identifiers must be strings of 1 to 128 characters")
    return value


class SQLJournal:
    """Shared structured queries and persistence for relational journals."""

    _scope: Tuple[str, str]
    _may_redact: bool
    _text_match = "journal_search MATCH ?"

    def _transaction(self, *, write: bool = False) -> ContextManager[Any]:
        raise NotImplementedError

    def _search_terms(self, terms):
        return " AND ".join(f'"{term}"' for term in terms)

    def _insert_envelope(self, connection, parameters):
        return connection.execute(self._insert_envelope_sql, parameters).lastrowid

    _insert_envelope_sql = """INSERT INTO journal_events
        (tenant_id, agent_id, event_id, stream_id, sequence, position)
        VALUES (?, ?, ?, ?, ?, ?)"""

    @property
    def scope(self):
        """Tenant and agent bound to the journal handle."""
        return self._scope

    def append_event(self, event: EventDraft) -> RecordedEvent:
        return self.append_events([event])[0]

    def append_events(self, events: Iterable[EventDraft]) -> List[RecordedEvent]:
        """Append up to 100 events atomically, preserving caller order."""
        pending: List[Tuple[EventDraft, str]] = []
        for draft in islice(events, MAX_BATCH_SIZE + 1):
            if len(pending) == MAX_BATCH_SIZE:
                raise ValueError("event batch exceeds 100 events")
            event = EventDraft.model_validate(draft.model_dump(mode="python"))
            body = json_bytes(event.model_dump(mode="json"))
            if len(body) > MAX_EVENT_BYTES:
                raise ValueError("event exceeds 64 KiB")
            pending.append((event, body.decode("utf-8")))

        with self._transaction(write=True) as connection:
            return [self._append(connection, event, body) for event, body in pending]

    def _append(self, connection, event, body):
        existing = self._find(connection, event.event_id)
        if existing is not None:
            if existing["body"] != body:
                raise EventConflict("event ID is already reserved")
            return self._record(existing)

        sequence = connection.execute(
            """SELECT coalesce(max(sequence), 0) + 1 AS next_value FROM journal_events
               WHERE tenant_id = ? AND agent_id = ? AND stream_id = ?""",
            (*self._scope, event.stream_id),
        ).fetchone()["next_value"]
        position = connection.execute(
            """SELECT coalesce(max(position), 0) + 1 AS next_value FROM journal_events
               WHERE tenant_id = ? AND agent_id = ?""",
            self._scope,
        ).fetchone()["next_value"]
        row_id = self._insert_envelope(
            connection,
            (*self._scope, event.event_id, event.stream_id, sequence, position),
        )
        connection.execute(
            """INSERT INTO journal_content (
                   row_id, position, tenant_id, agent_id, timestamp, session_id, stream_id,
                   correlation_id, causation_id, event_type, body
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                row_id,
                position,
                *self._scope,
                time_key(event.timestamp),
                event.session_id,
                event.stream_id,
                event.correlation_id,
                event.causation_id,
                event.event_type,
                body,
            ),
        )
        connection.execute(
            "INSERT INTO journal_search(rowid, body) VALUES (?, ?)",
            (row_id, json_bytes(event.payload).decode("utf-8")),
        )
        return self._record({"position": position, "sequence": sequence, "body": body})

    def _find(self, connection, event_id):
        return connection.execute(
            """SELECT e.row_id, e.position, e.sequence, c.body FROM journal_events AS e
               LEFT JOIN journal_content AS c ON e.row_id = c.row_id
               WHERE e.tenant_id = ? AND e.agent_id = ? AND e.event_id = ?""",
            (*self._scope, _identifier(event_id)),
        ).fetchone()

    def _record(self, row):
        return RecordedEvent(
            **json.loads(row["body"]),
            tenant_id=self._scope[0],
            agent_id=self._scope[1],
            sequence=row["sequence"],
            position=row["position"],
        )

    def get_event(self, event_id: str) -> Optional[RecordedEvent]:
        with self._transaction() as connection:
            row = self._find(connection, event_id)
            return (
                self._record(row)
                if row is not None and row["body"] is not None
                else None
            )

    def search_events(self, query: Optional[EventQuery] = None) -> EventPage:
        """Search literal terms and return a UTC-ordered page of scoped evidence."""
        query = query or EventQuery()
        clauses = ["c.tenant_id = ?", "c.agent_id = ?"]
        parameters: List[Any] = list(self._scope)
        for field in (
            "session_id",
            "stream_id",
            "event_type",
            "correlation_id",
            "causation_id",
        ):
            value = getattr(query, field)
            if value is not None:
                clauses.append(f"c.{field} = ?")
                parameters.append(value)
        if query.start is not None:
            clauses.append("c.timestamp >= ?")
            parameters.append(time_key(query.start))
        if query.end is not None:
            clauses.append("c.timestamp < ?")
            parameters.append(time_key(query.end))
        if query.after is not None:
            clauses.append("(c.timestamp, c.position) > (?, ?)")
            parameters.extend((time_key(query.after.timestamp), query.after.position))
        if query.before is not None:
            clauses.append("(c.timestamp, c.position) < (?, ?)")
            parameters.extend((time_key(query.before.timestamp), query.before.position))
        join = ""
        if query.text is not None:
            terms = re.findall(r"[^\W_]+", query.text)
            if not 1 <= len(terms) <= 16:
                raise ValueError("search requires 1 to 16 terms")
            join = "JOIN journal_search ON journal_search.rowid = c.row_id"
            clauses.append(self._text_match)
            parameters.append(self._search_terms(terms))
        where = " AND ".join(clauses)
        with self._transaction() as connection:
            rows = connection.execute(
                f"""SELECT c.position, e.sequence, c.body FROM journal_content AS c
                    JOIN journal_events AS e ON e.row_id = c.row_id
                    {join} WHERE {where}
                    ORDER BY c.timestamp, c.position LIMIT ?""",
                (*parameters, query.limit + 1),
            ).fetchall()
        events = [self._record(row) for row in rows[: query.limit]]
        cursor = None
        if len(rows) > query.limit:
            cursor = EventCursor(
                timestamp=events[-1].timestamp, position=events[-1].position
            )
        return EventPage(events=events, next_cursor=cursor)

    def get_timeline(self, query: Optional[EventQuery] = None) -> EventPage:
        if query is not None and query.text is not None:
            raise ValueError("use search_events for full-text filters")
        return self.search_events(query)

    def trace_causation(self, event_id: str, *, limit: int = 20) -> List[RecordedEvent]:
        """Follow scoped causal ancestors, starting with the requested event."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("causation limit must be between 1 and 100")
        chain: List[RecordedEvent] = []
        seen = set()
        with self._transaction() as connection:
            while event_id is not None and event_id not in seen and len(chain) < limit:
                row = self._find(connection, event_id)
                if row is None or row["body"] is None:
                    break
                event = self._record(row)
                chain.append(event)
                seen.add(event_id)
                event_id = event.causation_id
        return chain

    def reconstruct_context(
        self, query: Optional[EventQuery] = None, *, max_bytes: int = 32768
    ) -> HistoricalContext:
        """Return a chronological prefix bounded by canonical JSON UTF-8 size."""
        context = HistoricalContext(events=[], truncated=False)
        size = len(json_bytes(context.model_dump(mode="json")))
        if type(max_bytes) is not int or not size <= max_bytes <= 1024 * 1024:
            raise ValueError(
                "context budget must fit the envelope and be at most 1 MiB"
            )
        page = self.search_events(query)
        for event in page.events:
            item = event.model_dump(mode="json")
            size += len(json_bytes(item)) + bool(context.events)
            if size > max_bytes:
                context.truncated = True
                return context
            context.events.append(item)
        context.truncated = page.next_cursor is not None
        return context

    def redact_event(self, event_id: str, *, actor: str, reason: str) -> bool:
        """Remove visible content and searchable text, preserving an audit entry."""
        if not self._may_redact:
            raise PermissionError("journal handle is not authorized for redaction")
        actor = _identifier(actor)
        reason = _identifier(reason)
        with self._transaction(write=True) as connection:
            row = self._find(connection, event_id)
            if row is None or row["body"] is None:
                return False
            connection.execute(
                "INSERT INTO journal_redactions VALUES (?, ?, ?, ?)",
                (row["row_id"], actor, reason, time_key(datetime.now(timezone.utc))),
            )
            connection.execute(
                "DELETE FROM journal_content WHERE row_id = ?", (row["row_id"],)
            )
            return True


class SQLiteEventJournal(SQLJournal):
    """Open a durable journal for one application-authorized tenant and agent."""

    def __init__(
        self, path, *, tenant_id: str, agent_id: str, may_redact: bool = False
    ):
        self._path = str(path)
        if self._path in ("", ":memory:"):
            raise ValueError("a durable journal file is required")
        self._scope = (_identifier(tenant_id), _identifier(agent_id))
        self._may_redact = may_redact
        with self._transaction(write=True) as connection:
            migrate(connection)

    @contextmanager
    def _transaction(self, *, write=False):
        with closing(sqlite3.connect(self._path, timeout=5)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            if write:
                connection.execute("PRAGMA secure_delete = ON")
            with connection:
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if not write:
                    deadline = monotonic() + 1
                    connection.set_progress_handler(
                        lambda: monotonic() >= deadline, 1000
                    )
                try:
                    yield connection
                except sqlite3.OperationalError as error:
                    if not write and str(error) == "interrupted":
                        raise QueryBudgetExceeded(
                            "history query exceeded its SQLite time budget"
                        ) from error
                    raise
                finally:
                    connection.set_progress_handler(None, 0)
