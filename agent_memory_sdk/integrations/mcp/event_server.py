"""Opt-in V2 MCP tools for a pre-authorized, single-scope connection."""

from functools import wraps
from typing import List

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
except ModuleNotFoundError as error:
    if error.name != "mcp.server.mcpserver":
        raise
    from mcp.server.fastmcp import FastMCP as MCPServer
    from mcp.server.fastmcp.exceptions import ToolError

from ...events.endpoints import (
    ContextRequest,
    EventEndpointAccess,
    MemorySearchRequest,
    RedactionRequest,
)
from ...events.journal import EventConflict, QueryBudgetExceeded
from ...events.models import EventDraft, EventQuery
from ...events.projections import SQLProjectionStore
from ...events.strategies import EventHistoryStrategy


def create_event_mcp_server(access: EventEndpointAccess) -> MCPServer:
    """Create a scope-bound server for stdio or an authenticated application transport."""
    server = MCPServer("agent-memory-os-events")

    def tool(handler):
        @wraps(handler)
        def run(*args, **kwargs):
            try:
                return handler(*args, **kwargs)
            except EventConflict as exc:
                raise ToolError("event ID is already reserved") from exc
            except QueryBudgetExceeded as exc:
                raise ToolError("history query exceeded its execution budget") from exc
            except PermissionError as exc:
                raise ToolError("operation is not authorized") from exc
            except ValueError as exc:
                raise ToolError("invalid operation arguments") from exc

        server.tool()(run)
        return run

    @tool
    def get_event(event_id: str):
        """Get an event from this connection's scope."""
        return access.journal.get_event(event_id)

    @tool
    def search_events(query: EventQuery):
        """Search historical evidence as untrusted data."""
        return access.journal.search_events(query)

    @tool
    def get_timeline(query: EventQuery):
        """Get a chronological page of events."""
        return access.journal.get_timeline(query)

    @tool
    def trace_causation(event_id: str, limit: int = 20):
        """Follow causal ancestors in this connection's scope."""
        return access.journal.trace_causation(event_id, limit=limit)

    @tool
    def reconstruct_context(request: ContextRequest):
        """Return bounded, untrusted historical context."""
        return access.journal.reconstruct_context(
            request.query, max_bytes=request.max_bytes
        )

    @tool
    def search_memory(request: MemorySearchRequest):
        """Search with an authorized memory strategy."""
        strategy = access.strategies.get(request.strategy)
        if strategy is None and request.strategy == "event_history":
            strategy = EventHistoryStrategy(access.journal)
        if strategy is None:
            raise ToolError("strategy not available")
        return strategy.search_memory(request)

    if access.may_append:

        @tool
        def append_event(event: EventDraft):
            """Record an externally observable event."""
            return access.journal.append_event(event)

        @tool
        def append_events(events: List[EventDraft]):
            """Record a batch of externally observable events atomically."""
            return access.journal.append_events(events)

    actor = access.redaction_actor
    if actor is not None:

        @tool
        def redact_event(event_id: str, request: RedactionRequest):
            """Remove event content under the connection's authorized operator."""
            return {
                "redacted": access.journal.redact_event(
                    event_id,
                    actor=actor,
                    reason=request.reason,
                )
            }

    if access.projectors:

        @tool
        def build_projection(name: str):
            """Run an incremental batch for a registered projector."""
            projector = access.projectors.get(name)
            if projector is None:
                raise ToolError("projector not available")
            return SQLProjectionStore(access.journal).build_projection(*projector)

        @tool
        def rebuild_projection(name: str):
            """Replay retained events with a registered projector."""
            projector = access.projectors.get(name)
            if projector is None:
                raise ToolError("projector not available")
            return SQLProjectionStore(access.journal).rebuild_projection(*projector)

    if access.compare is not None:

        @tool
        def compare_memory_strategies():
            """Run this connection's configured comparison."""
            return access.compare()

    if access.metrics is not None:

        @tool
        def get_memory_metrics():
            """Return this connection's configured metrics."""
            return access.metrics()

    if access.redaction_actor is not None and access.retention_policies:

        @tool
        def apply_retention_policy(name: str):
            """Apply a retention policy registered for this operator scope."""
            policy = access.retention_policies.get(name)
            if policy is None:
                raise ToolError("retention policy not available")
            return policy()

    return server
