"""Application-authorized scope and registered operations for V2 transports."""

from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from .journal import SQLJournal
from .models import EventQuery
from .projections import ProjectEvent, ProjectionDefinition
from .strategies import MemoryStrategy, RetrievalRequest


class ContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: EventQuery = Field(default_factory=EventQuery)
    max_bytes: int = Field(default=32768, ge=1, le=1024 * 1024)


class MemorySearchRequest(RetrievalRequest):
    strategy: str = Field(default="event_history", min_length=1, max_length=128)


class RedactionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=128)


@dataclass(frozen=True)
class EventEndpointAccess:
    """Construct with authenticated scope and only the permissions granted to it."""

    journal: SQLJournal
    may_append: bool = False
    redaction_actor: Optional[str] = None
    strategies: Mapping[str, MemoryStrategy] = field(default_factory=dict)
    projectors: Mapping[str, Tuple[ProjectionDefinition, ProjectEvent]] = field(
        default_factory=dict
    )
    compare: Optional[Callable] = None
    metrics: Optional[Callable] = None
    retention_policies: Mapping[str, Callable] = field(default_factory=dict)
