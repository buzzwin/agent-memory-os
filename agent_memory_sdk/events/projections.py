"""Replay retained SQLite events into optional, source-linked documents."""

import json
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from .journal import SQLJournal
from .models import RecordedEvent, json_bytes, time_key, utc


class ProjectionDefinition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1, le=2**31 - 1)
    algorithm: str = Field(min_length=1, max_length=128)
    model: Optional[str] = Field(default=None, min_length=1, max_length=128)


class ProjectionDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=1, max_length=128)
    content: Dict[str, JsonValue]
    valid_until: Optional[datetime] = None
    supersedes_event_id: Optional[str] = Field(
        default=None, min_length=1, max_length=128
    )

    @field_validator("valid_until")
    @classmethod
    def normalize_valid_until(cls, value):
        return utc(value) if value is not None else None


class ProjectedMemory(ProjectionDocument):
    definition: ProjectionDefinition
    source_event_id: str
    source_position: int
    generated_at: datetime


class ProjectionProgress(BaseModel):
    checkpoint: int
    processed: int
    generated: int
    has_more: bool


ProjectEvent = Callable[[RecordedEvent], Optional[ProjectionDocument]]


class ProjectionStore(Protocol):
    def build_projection(
        self,
        definition: ProjectionDefinition,
        project: ProjectEvent,
        *,
        batch_size: int = 100
    ) -> ProjectionProgress: ...

    def rebuild_projection(
        self, definition: ProjectionDefinition, project: ProjectEvent
    ) -> ProjectionProgress: ...

    def list_projections(
        self, definition: ProjectionDefinition, *, after: int = 0, limit: int = 20
    ) -> List[ProjectedMemory]: ...


class SQLProjectionStore:
    """Manage projections in the source journal's database and transaction."""

    def __init__(self, journal: SQLJournal):
        self._journal = journal

    def build_projection(self, definition, project, *, batch_size=100):
        if type(batch_size) is not int or not 1 <= batch_size <= 1000:
            raise ValueError("batch_size must be between 1 and 1000")
        with self._journal._transaction(write=True) as connection:
            return self._build(connection, definition, project, batch_size)

    def rebuild_projection(self, definition, project):
        tenant_id, agent_id = self._journal.scope
        with self._journal._transaction(write=True) as connection:
            self._checkpoint(connection, definition)
            connection.execute(
                """DELETE FROM journal_projections WHERE name = ? AND version = ?
                   AND source_row_id IN (
                       SELECT row_id FROM journal_content WHERE tenant_id = ? AND agent_id = ?
                   )""",
                (definition.name, definition.version, tenant_id, agent_id),
            )
            connection.execute(
                """DELETE FROM journal_projection_checkpoints
                   WHERE tenant_id = ? AND agent_id = ? AND name = ? AND version = ?""",
                (tenant_id, agent_id, definition.name, definition.version),
            )
            processed = generated = 0
            while True:
                progress = self._build(connection, definition, project, 100)
                processed += progress.processed
                generated += progress.generated
                if not progress.has_more:
                    return ProjectionProgress(
                        checkpoint=progress.checkpoint,
                        processed=processed,
                        generated=generated,
                        has_more=False,
                    )

    def _checkpoint(self, connection, definition):
        row = connection.execute(
            """SELECT algorithm, model, position FROM journal_projection_checkpoints
               WHERE tenant_id = ? AND agent_id = ? AND name = ? AND version = ?""",
            (*self._journal.scope, definition.name, definition.version),
        ).fetchone()
        if row is None:
            return 0
        if (row["algorithm"], row["model"]) != (definition.algorithm, definition.model):
            raise ValueError(
                "algorithm or model changed for an existing projection version"
            )
        return row["position"]

    def _build(self, connection, definition, project, batch_size):
        checkpoint = self._checkpoint(connection, definition)
        rows = connection.execute(
            """SELECT e.row_id, e.position, e.sequence, e.event_id, c.body
               FROM journal_events AS e LEFT JOIN journal_content AS c ON e.row_id = c.row_id
               WHERE e.tenant_id = ? AND e.agent_id = ? AND e.position > ?
               ORDER BY e.position LIMIT ?""",
            (*self._journal.scope, checkpoint, batch_size + 1),
        ).fetchall()
        processed = generated = 0
        now = time_key(datetime.now(timezone.utc))
        for row in rows[:batch_size]:
            processed += 1
            checkpoint = row["position"]
            if row["body"] is None:
                continue
            document = project(self._journal._record(row))
            if document is None:
                continue
            document = ProjectionDocument.model_validate(
                document.model_dump(mode="python")
            )
            packed = json_bytes(document.model_dump(mode="json"))
            if len(packed) > 64 * 1024:
                raise ValueError("projection document exceeds 64 KiB")
            connection.execute(
                "INSERT INTO journal_projections VALUES (?, ?, ?, ?, ?)",
                (
                    row["row_id"],
                    definition.name,
                    definition.version,
                    now,
                    packed.decode("utf-8"),
                ),
            )
            generated += 1
        connection.execute(
            """INSERT INTO journal_projection_checkpoints VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (tenant_id, agent_id, name, version)
               DO UPDATE SET position = excluded.position""",
            (
                *self._journal.scope,
                definition.name,
                definition.version,
                definition.algorithm,
                definition.model,
                checkpoint,
            ),
        )
        return ProjectionProgress(
            checkpoint=checkpoint,
            processed=processed,
            generated=generated,
            has_more=len(rows) > batch_size,
        )

    def list_projections(self, definition, *, after=0, limit=20):
        if type(after) is not int or not 0 <= after <= 2**63 - 1:
            raise ValueError("invalid projection position")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        with self._journal._transaction() as connection:
            self._checkpoint(connection, definition)
            rows = connection.execute(
                """SELECT p.document, p.generated_at, e.event_id, e.position
                   FROM journal_projections AS p
                   JOIN journal_events AS e ON e.row_id = p.source_row_id
                   WHERE e.tenant_id = ? AND e.agent_id = ? AND e.position > ?
                   AND p.name = ? AND p.version = ?
                   ORDER BY e.position LIMIT ?""",
                (
                    *self._journal.scope,
                    after,
                    definition.name,
                    definition.version,
                    limit,
                ),
            ).fetchall()
        return [
            ProjectedMemory(
                **json.loads(row["document"]),
                definition=definition,
                source_event_id=row["event_id"],
                source_position=row["position"],
                generated_at=row["generated_at"],
            )
            for row in rows
        ]


# Preserve the storage-specific entry point for local deployments.
SQLiteProjectionStore = SQLProjectionStore
