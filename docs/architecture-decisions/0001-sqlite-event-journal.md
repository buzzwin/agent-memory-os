# 0001 Separate SQLite event journal

Phase 1 uses Python's SQLite driver and FTS5. Transactions keep ordering,
records and the index consistent. A separate file lets existing deployments
adopt event ingestion incrementally. Explicitly captured events have reliable
provenance, while importing old memories as historical experiences would
require provenance the legacy store may lack.
