"""Opt-in REST endpoints for an application-authorized V2 journal."""

from functools import wraps
from typing import Callable, List

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from ..events.endpoints import (
    ContextRequest,
    EventEndpointAccess,
    MemorySearchRequest,
    RedactionRequest,
)
from ..events.journal import EventConflict, QueryBudgetExceeded
from ..events.models import (
    EventDraft,
    EventPage,
    EventQuery,
    HistoricalContext,
    RecordedEvent,
)
from ..events.projections import ProjectionProgress, SQLProjectionStore
from ..events.strategies import EventHistoryStrategy, RetrievalResult


def _endpoint(handler):
    @wraps(handler)
    def run(*args, **kwargs):
        try:
            return handler(*args, **kwargs)
        except EventConflict as exc:
            raise HTTPException(409, "event ID is already reserved") from exc
        except PermissionError as exc:
            raise HTTPException(403, "operation is not authorized") from exc
        except QueryBudgetExceeded as exc:
            raise HTTPException(
                503, "history query exceeded its execution budget"
            ) from exc
        except ValueError as exc:
            raise HTTPException(422, "invalid operation arguments") from exc

    return run


def create_event_router(authorize: Callable) -> APIRouter:
    """Authorize each request with a FastAPI dependency returning EventEndpointAccess."""
    router = APIRouter(prefix="/v2", tags=["Event journal"])
    scope = Depends(authorize)
    event_id_path = Path(..., min_length=1, max_length=128)

    @router.post("/events", response_model=RecordedEvent)
    @_endpoint
    def append_event(event: EventDraft, access: EventEndpointAccess = scope):
        if not access.may_append:
            raise PermissionError()
        return access.journal.append_event(event)

    @router.post("/events/batch", response_model=List[RecordedEvent])
    @_endpoint
    def append_events(events: List[EventDraft], access: EventEndpointAccess = scope):
        if not access.may_append:
            raise PermissionError()
        return access.journal.append_events(events)

    @router.post("/events/search", response_model=EventPage)
    @_endpoint
    def search_events(query: EventQuery, access: EventEndpointAccess = scope):
        return access.journal.search_events(query)

    @router.post("/events/timeline", response_model=EventPage)
    @_endpoint
    def get_timeline(query: EventQuery, access: EventEndpointAccess = scope):
        return access.journal.get_timeline(query)

    @router.post("/events/context", response_model=HistoricalContext)
    @_endpoint
    def reconstruct_context(
        request: ContextRequest, access: EventEndpointAccess = scope
    ):
        return access.journal.reconstruct_context(
            request.query, max_bytes=request.max_bytes
        )

    @router.get("/events/{event_id}", response_model=RecordedEvent)
    @_endpoint
    def get_event(event_id: str = event_id_path, access: EventEndpointAccess = scope):
        event = access.journal.get_event(event_id)
        if event is None:
            raise HTTPException(404, "event not found")
        return event

    @router.get("/events/{event_id}/causation", response_model=List[RecordedEvent])
    @_endpoint
    def trace_causation(
        event_id: str = event_id_path,
        limit: int = Query(20, ge=1, le=100),
        access: EventEndpointAccess = scope,
    ):
        return access.journal.trace_causation(event_id, limit=limit)

    @router.post("/events/{event_id}/redact")
    @_endpoint
    def redact_event(
        request: RedactionRequest,
        event_id: str = event_id_path,
        access: EventEndpointAccess = scope,
    ):
        if access.redaction_actor is None:
            raise PermissionError()
        return {
            "redacted": access.journal.redact_event(
                event_id,
                actor=access.redaction_actor,
                reason=request.reason,
            )
        }

    @router.post("/memory/search", response_model=RetrievalResult)
    @_endpoint
    def search_memory(
        request: MemorySearchRequest, access: EventEndpointAccess = scope
    ):
        strategy = access.strategies.get(request.strategy)
        if strategy is None and request.strategy == "event_history":
            strategy = EventHistoryStrategy(access.journal)
        if strategy is None:
            raise HTTPException(404, "strategy not available")
        return strategy.search_memory(request)

    @router.post("/projections/{name}/build", response_model=ProjectionProgress)
    @_endpoint
    def build_projection(name: str, access: EventEndpointAccess = scope):
        projector = access.projectors.get(name)
        if projector is None:
            raise HTTPException(404, "projector not available")
        return SQLProjectionStore(access.journal).build_projection(*projector)

    @router.post("/projections/{name}/rebuild", response_model=ProjectionProgress)
    @_endpoint
    def rebuild_projection(name: str, access: EventEndpointAccess = scope):
        projector = access.projectors.get(name)
        if projector is None:
            raise HTTPException(404, "projector not available")
        return SQLProjectionStore(access.journal).rebuild_projection(*projector)

    @router.post("/memory/compare")
    @_endpoint
    def compare_memory_strategies(access: EventEndpointAccess = scope):
        if access.compare is None:
            raise HTTPException(404, "comparison not available")
        return access.compare()

    @router.get("/memory/metrics")
    @_endpoint
    def get_memory_metrics(access: EventEndpointAccess = scope):
        if access.metrics is None:
            raise HTTPException(404, "metrics not available")
        return access.metrics()

    @router.post("/retention/{name}/apply")
    @_endpoint
    def apply_retention_policy(name: str, access: EventEndpointAccess = scope):
        policy = access.retention_policies.get(name)
        if access.redaction_actor is None or policy is None:
            raise HTTPException(404, "retention policy not available")
        return policy()

    return router
