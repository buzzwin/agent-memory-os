"""Data contracts for explicitly recorded agent experiences."""

import json
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

EventType = Literal[
    "user_message",
    "agent_response",
    "observation",
    "tool_invocation",
    "tool_result",
    "decision",
    "action",
    "error",
    "correction",
    "verification",
    "outcome",
    "feedback",
    "memory_creation",
    "memory_supersession",
    "custom",
]


def utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("timestamps must include a time zone")
    return value.astimezone(timezone.utc)


def time_key(value: datetime) -> str:
    return utc(value).isoformat(timespec="microseconds")


def json_bytes(value) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


class EventDraft(BaseModel):
    """An observable event. The journal assigns scope and stream sequence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1, max_length=128)
    schema_version: Literal[1] = 1
    event_type: EventType
    timestamp: datetime
    session_id: str = Field(min_length=1, max_length=128)
    stream_id: str = Field(min_length=1, max_length=128)
    correlation_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    causation_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    payload: Dict[str, JsonValue]
    source: str = Field(min_length=1, max_length=128)
    provenance: Dict[str, JsonValue] = Field(default_factory=dict)
    classification: str = Field(default="internal", min_length=1, max_length=128)
    retention_policy: Optional[str] = Field(default=None, min_length=1, max_length=128)
    metadata: Dict[str, JsonValue] = Field(default_factory=dict)

    normalize_timestamp = field_validator("timestamp")(utc)


class RecordedEvent(EventDraft):
    tenant_id: str
    agent_id: str
    sequence: int
    position: int


class EventCursor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    timestamp: datetime
    position: int = Field(ge=1, le=2**63 - 1)

    normalize_timestamp = field_validator("timestamp")(utc)


class EventQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: Optional[str] = Field(default=None, min_length=1, max_length=256)
    session_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    stream_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    correlation_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    causation_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    event_type: Optional[EventType] = None
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    after: Optional[EventCursor] = None
    before: Optional[EventCursor] = None
    limit: int = Field(default=20, ge=1, le=100)

    @field_validator("start", "end")
    @classmethod
    def normalize_bound(cls, value):
        return utc(value) if value is not None else None


class EventPage(BaseModel):
    events: List[RecordedEvent]
    next_cursor: Optional[EventCursor] = None


class HistoricalContext(BaseModel):
    """Structured evidence for a caller that treats retrieved records as data."""

    trust: Literal["untrusted"] = "untrusted"
    events: List[Dict[str, JsonValue]]
    truncated: bool
