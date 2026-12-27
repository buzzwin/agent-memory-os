"""SQLite storage and structured historical investigation."""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from itertools import islice
from time import monotonic
from typing import Any, ContextManager, Iterable, List, Optional, Tuple

from .aat import AATProfile, AATSession, AATWriter
from .chain import (
    GENESIS,
    ChainProblem,
    ChainRecord,
    ChainReport,
    Checkpoint,
    content_hash,
    new_salt,
    parse_entry,
    seal,
    verify_records,
)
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
CHAIN_PAGE_SIZE = 500


class EventConflict(ValueError):
    """The scoped event ID is already reserved for different or removed content."""


class QueryBudgetExceeded(RuntimeError):
    """SQLite interrupted a history query after it reached its budget."""


def _identifier(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        raise ValueError("identifiers must be strings of 1 to 128 characters")
    return value


def _kinds(records):
    """Pair each readable entry with its kind."""
    for record in records:
        try:
            yield record, parse_entry(record).get("kind")
        except ValueError:
            yield record, None


def _columns_match(row, record) -> bool:
    """Queries use the columns, so they must agree with the chained entry."""
    try:
        entry = parse_entry(record)
        body = json.loads(record.body) if record.body is not None else None
    except ValueError:
        return False
    if entry.get("kind") != row["kind"] or entry.get("number") != row["number"]:
        return False
    names = ["event_id", "position"]
    if row["kind"] == "event":
        names += ["stream_id", "sequence"]
    if any(entry.get(name) != row[name] for name in names):
        return False
    if body is None:
        return True
    columns = ("session_id", "event_type", "correlation_id", "causation_id")
    return (
        all(body.get(name) == row[name] for name in columns)
        and body.get("stream_id") == row["c_stream"]
        and time_key(datetime.fromisoformat(body["timestamp"].replace("Z", "+00:00")))
        == row["timestamp"]
    )


class SQLJournal:
    """Shared structured queries and persistence for relational journals."""

    _scope: Tuple[str, str]
    _may_redact: bool
    _signer: Any = None
    _aat: Optional[AATWriter] = None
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
        salt = new_salt()
        connection.execute("INSERT INTO journal_salts VALUES (?, ?)", (row_id, salt))
        self._extend_chain(
            connection,
            row_id,
            "event",
            event_id=event.event_id,
            position=position,
            stream_id=event.stream_id,
            sequence=sequence,
            content_hash=content_hash(salt, body),
            recorded_at=time_key(datetime.now(timezone.utc)),
        )
        if self._aat is not None:
            self._aat.add(connection, row_id, event)
        return self._record({"position": position, "sequence": sequence, "body": body})

    def _extend_chain(self, connection, row_id, kind, **fields):
        head = self._chain_head(connection)
        number = head.number + 1 if head else 1
        entry, digest, signature = seal(
            {
                "kind": kind,
                "tenant_id": self._scope[0],
                "agent_id": self._scope[1],
                **fields,
            },
            number,
            head.hash if head else GENESIS,
            self._signer,
        )
        connection.execute(
            "INSERT INTO journal_chain VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (*self._scope, number, row_id, kind, entry, digest, signature),
        )

    def _chain_head(self, connection) -> Optional[Checkpoint]:
        row = connection.execute(
            """SELECT number, hash FROM journal_chain
               WHERE tenant_id = ? AND agent_id = ? ORDER BY number DESC LIMIT 1""",
            self._scope,
        ).fetchone()
        return Checkpoint(row["number"], row["hash"]) if row else None

    def checkpoint(self) -> Optional[Checkpoint]:
        """Return the newest chain entry, to store away from this journal."""
        with self._transaction() as connection:
            return self._chain_head(connection)

    def chain_records(self) -> List[ChainRecord]:
        """Return the whole chain, with the content that has not been removed."""
        return self._read_chain()[0]

    def verify_chain(
        self, *, trusted_keys=None, checkpoint: Optional[Checkpoint] = None
    ) -> ChainReport:
        """Check that no recorded event was changed, dropped or reordered.

        Events recorded before the journal had a chain are counted in
        `unchained`. Nothing can be shown about those.
        """
        records, unchained, problems = self._read_chain()
        report = verify_records(
            records,
            scope=self._scope,
            trusted_keys=trusted_keys,
            checkpoint=checkpoint,
            unchained=unchained,
        )
        report.problems.extend(problems)
        return report

    def _read_chain(self):
        records: List[ChainRecord] = []
        problems: List[ChainProblem] = []
        first_position = None
        after = 0
        while True:
            with self._transaction() as connection:
                rows = connection.execute(
                    """SELECT h.number, h.kind, h.entry, h.hash, h.signature,
                              s.salt, c.body, e.event_id, e.stream_id, e.sequence,
                              e.position, c.timestamp, c.session_id, c.event_type,
                              c.correlation_id, c.causation_id, c.stream_id AS c_stream
                       FROM journal_chain AS h
                       LEFT JOIN journal_events AS e ON e.row_id = h.row_id
                       LEFT JOIN journal_content AS c ON c.row_id = h.row_id
                       LEFT JOIN journal_salts AS s ON s.row_id = h.row_id
                       WHERE h.tenant_id = ? AND h.agent_id = ? AND h.number > ?
                       ORDER BY h.number LIMIT ?""",
                    (*self._scope, after, CHAIN_PAGE_SIZE),
                ).fetchall()
            for row in rows:
                has_content = row["kind"] == "event" and row["body"] is not None
                record = ChainRecord(
                    entry=row["entry"],
                    hash=row["hash"],
                    signature=row["signature"],
                    salt=row["salt"] if has_content else None,
                    body=row["body"] if has_content else None,
                )
                records.append(record)
                if not _columns_match(row, record):
                    problems.append(
                        ChainProblem(
                            row["number"],
                            "The stored columns do not match the recorded event.",
                        )
                    )
                if row["kind"] == "event" and first_position is None:
                    first_position = row["position"]
            if len(rows) < CHAIN_PAGE_SIZE:
                break
            after = rows[-1]["number"]

        # Content removed while the pages were read is no longer this handle's
        # to return.
        removed = {
            json.loads(record.entry).get("position")
            for record, kind in _kinds(records)
            if kind == "removal"
        }
        records = [
            (
                ChainRecord(record.entry, record.hash, record.signature)
                if kind == "event"
                and json.loads(record.entry).get("position") in removed
                else record
            )
            for record, kind in _kinds(records)
        ]
        with self._transaction() as connection:
            loose = connection.execute(
                """SELECT e.position, e.event_id FROM journal_events AS e
                   LEFT JOIN journal_chain AS h
                     ON h.row_id = e.row_id AND h.kind = 'event'
                   WHERE e.tenant_id = ? AND e.agent_id = ? AND h.row_id IS NULL
                   ORDER BY e.position""",
                self._scope,
            ).fetchall()
        unchained = 0
        for row in loose:
            if first_position is not None and row["position"] > first_position:
                problems.append(
                    ChainProblem(
                        0, f"Event {row['event_id']!r} was added outside the chain."
                    )
                )
            else:
                unchained += 1
        return records, unchained, problems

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
            removed_at = time_key(datetime.now(timezone.utc))
            connection.execute(
                "INSERT INTO journal_redactions VALUES (?, ?, ?, ?)",
                (row["row_id"], actor, reason, removed_at),
            )
            self._extend_chain(
                connection,
                row["row_id"],
                "removal",
                event_id=event_id,
                position=row["position"],
                actor=actor,
                reason=reason,
                recorded_at=removed_at,
            )
            if self._aat is not None:
                self._aat.erase(
                    connection, row["row_id"], reason=reason, removed_at=removed_at
                )
            connection.execute(
                "DELETE FROM journal_content WHERE row_id = ?", (row["row_id"],)
            )
            return True

    def close_aat_session(self, session_id: str) -> bool:
        """End a session's Agent Audit Trail records, so that a check can tell
        whether the newest are missing. Later events begin a new chain. Return
        False if there was nothing to close."""
        if self._aat is None:
            return False
        with self._transaction(write=True) as connection:
            return self._aat.close(connection, session_id)

    def aat_sessions(self, session_id: Optional[str] = None) -> List[AATSession]:
        """List the Agent Audit Trail chains, or those of one session."""
        if self._aat is None:
            return []
        with self._transaction() as connection:
            rows = self._aat.sessions(connection, session_id)
        return [
            AATSession(**{**dict(row), "closed": bool(row["closed"])}) for row in rows
        ]

    def aat_records(self, session: AATSession) -> List[dict]:
        """Return one chain's records, first to last."""
        if self._aat is None:
            return []
        with self._transaction() as connection:
            rows = self._aat._rows(connection, session.session_id, session.generation)
        return [json.loads(row["record"]) for row in rows]


class SQLiteEventJournal(SQLJournal):
    """Open a durable journal for one application-authorized tenant and agent."""

    def __init__(
        self,
        path,
        *,
        tenant_id: str,
        agent_id: str,
        may_redact: bool = False,
        signer=None,
        aat: Optional[AATProfile] = None,
    ):
        self._path = str(path)
        if self._path in ("", ":memory:"):
            raise ValueError("a durable journal file is required")
        self._scope = (_identifier(tenant_id), _identifier(agent_id))
        self._may_redact = may_redact
        self._signer = signer
        writer = AATWriter(self._scope, aat, signer)
        with self._transaction(write=True) as connection:
            if migrate(connection, aat=aat is not None):
                self._aat = writer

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
