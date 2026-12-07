# Retrieval and projections

Use `SemanticMemoryStrategy`, `EventHistoryStrategy`, or
`HybridMemoryStrategy` from `agent_memory_sdk.events.strategies`.
Each accepts a `RetrievalRequest` with text, an optional session ID, and a
result limit. The result provides items, scoped source evidence where
available, wall time, and nullable cost. Use the journal API directly for
more detailed temporal and causal investigation. The SDK returns untrusted
data in both interfaces.

Use `SQLProjectionStore` with a SQLite or PostgreSQL event journal. A named
`ProjectionDefinition` describes the version and algorithm (and optionally
the model). A projector returns a `ProjectionDocument` with a domain kind,
JSON content, and optional validity and supersession information. Call
`build_projection` repeatedly while `has_more` is true, or
`rebuild_projection` to atomically replace that version from retained
history. List documents by ascending source position and pass the last seen
position to paginate.

Existing SQLite V1 journals migrate automatically to V2 in one
transaction. The PostgreSQL provider initializes its own schema on first use.
Supply a dedicated database and trusted credential through your application,
and use an encrypted connection for remote deployments. The role must be able
to create the journal schema on first initialization.
