"""Opt-in retrieval strategies with a common response contract."""

from decimal import Decimal
from time import perf_counter
from typing import (
    TYPE_CHECKING,
    Callable,
    Dict,
    List,
    Literal,
    Optional,
    Protocol,
    Tuple,
)

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from ..models import MemoryEntry, MemoryType
from .models import EventPage, EventQuery, RecordedEvent

if TYPE_CHECKING:
    from ..memory import MemoryManager


class RetrievalRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1, max_length=256)
    session_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    limit: int = Field(default=10, ge=1, le=100)


class RetrievalItem(BaseModel):
    kind: Literal["memory", "event"]
    id: str
    content: JsonValue
    source_event_ids: List[str] = Field(default_factory=list)


class RetrievalResult(BaseModel):
    strategy: str
    trust: Literal["untrusted"] = "untrusted"
    items: List[RetrievalItem]
    evidence: Dict[str, RecordedEvent] = Field(default_factory=dict)
    latency_seconds: float
    cost: Optional[Decimal] = None


class HistoricalJournal(Protocol):
    @property
    def scope(self) -> Tuple[str, str]: ...

    def get_event(self, event_id: str) -> Optional[RecordedEvent]: ...

    def search_events(self, query: Optional[EventQuery] = None) -> EventPage: ...


class MemoryStrategy(Protocol):
    def search_memory(self, request: RetrievalRequest) -> RetrievalResult: ...


def _event_item(event: RecordedEvent) -> RetrievalItem:
    return RetrievalItem(
        kind="event",
        id=event.event_id,
        content=event.payload,
        source_event_ids=[event.event_id],
    )


class SemanticMemoryStrategy:
    """Adapt existing semantic retrieval. Use a manager dedicated to one tenant."""

    def __init__(
        self,
        manager: "MemoryManager",
        *,
        tenant_id: str,
        agent_id: str,
        source_event_id: Optional[Callable[[MemoryEntry], Optional[str]]] = None,
    ):
        self._manager = manager
        self.scope = (tenant_id, agent_id)
        self._source_event_id = source_event_id

    def search_memory(self, request: RetrievalRequest) -> RetrievalResult:
        started = perf_counter()
        candidates = self._manager.search_memory(
            request.text,
            memory_type=MemoryType.SEMANTIC,
            agent_id=self.scope[1],
            # The manager cannot filter on session, so look past the first page.
            limit=100 if request.session_id is None else 10000,
        )
        items = []
        for candidate in candidates:
            if candidate.agent_id != self.scope[1]:
                continue
            if (
                request.session_id is not None
                and candidate.session_id != request.session_id
            ):
                continue
            source = self._source_event_id(candidate) if self._source_event_id else None
            items.append(
                RetrievalItem(
                    kind="memory",
                    id=candidate.id,
                    content=candidate.content,
                    source_event_ids=[source] if source else [],
                )
            )
            if len(items) == request.limit:
                break
        return RetrievalResult(
            strategy="semantic",
            items=items,
            latency_seconds=perf_counter() - started,
        )


class EventHistoryStrategy:
    def __init__(self, journal: HistoricalJournal):
        self._journal = journal

    def search_memory(self, request: RetrievalRequest) -> RetrievalResult:
        started = perf_counter()
        page = self._journal.search_events(
            EventQuery(
                text=request.text,
                session_id=request.session_id,
                limit=request.limit,
            )
        )
        return RetrievalResult(
            strategy="event_history",
            items=[_event_item(event) for event in page.events],
            evidence={event.event_id: event for event in page.events},
            latency_seconds=perf_counter() - started,
        )


class HybridMemoryStrategy:
    """Combine semantic hits with visible source evidence and direct history."""

    def __init__(self, semantic: SemanticMemoryStrategy, journal: HistoricalJournal):
        if semantic.scope != journal.scope:
            raise ValueError("semantic manager and journal scopes must match")
        self._semantic = semantic
        self._journal = journal
        self._history = EventHistoryStrategy(journal)

    def search_memory(self, request: RetrievalRequest) -> RetrievalResult:
        started = perf_counter()
        semantic = self._semantic.search_memory(request)
        history = self._history.search_memory(request)
        items: List[RetrievalItem] = []
        evidence: Dict[str, RecordedEvent] = {}
        for index in range(max(len(semantic.items), len(history.items))):
            for result in (semantic, history):
                if len(items) == request.limit or index >= len(result.items):
                    continue
                item = result.items[index]
                sources = {}
                for source_id in item.source_event_ids:
                    source = evidence.get(source_id) or self._journal.get_event(
                        source_id
                    )
                    if source is not None and (
                        request.session_id is None
                        or source.session_id == request.session_id
                    ):
                        sources[source_id] = source
                if len(sources) == len(item.source_event_ids):
                    evidence.update(sources)
                    items.append(item)
        return RetrievalResult(
            strategy="hybrid",
            items=items,
            evidence=evidence,
            latency_seconds=perf_counter() - started,
        )
