# 0002 Share provenance across opt-in retrieval strategies

Applications choose a strategy by constructing or passing it for a given
application, agent, session, or request. The strategy instances share a result
contract that reports elapsed time, optional cost, and visible evidence.
The existing semantic manager remains the adapter for consolidated memory.
Its stores have no tenant column, so the application must supply one manager
per tenant. The adapter bounds candidate retrieval and filters agent and
session before returning results. Scoped results can be underfilled when many
of the top 100 semantic candidates belong to other agents or sessions.

Hybrid retrieval alternates semantic and direct hits. It resolves declared
source IDs in the scoped journal and suppresses items whose declared sources
are unavailable. Existing legacy records without declared evidence remain
usable. Source references attest availability and provenance. Applications
verify whether evidence supports a claim.

The projection store replays journal positions with a versioned, injected
projector. In the first implementation, each projector can emit one document
per source event. The checkpoint advances over tombstones, and a failed
projector rolls back its write batch or rebuild. Projectors should be local
and bounded because they run inside the write transaction. Validity and
supersession are explicit application fields. A foreign key removes
projected documents in the same transaction as journal redaction.

The PostgreSQL journal uses the same logical envelope and query API, a
dedicated schema, native text search, and a scoped transaction lock. Results
are ordered identically when records match. FTS5 and PostgreSQL tokenization
can differ on punctuation and non-English content.
