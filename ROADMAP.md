# V2 implementation backlog

| ID | Phase | Deliverable and acceptance gate | Dependencies |
| --- | --- | --- | --- |
| J1 | 1 | Versioned event envelope and transactional SQLite journal. Test reopen, concurrent ordering, atomic batches and replay. | Baseline and assessment |
| J2 | 1 | Bounded full-text search, timelines and causation via Python SDK. Test UTC ordering, pagination and offline operation. | J1 |
| J3 | 1 | Scope all reads and writes to tenant and agent. Test governed removal from the journal and index, and verify structured context treats historical records as data. | J1, J2 |
| S1 | 2 | Common strategy result, existing semantic adapter, event history and hybrid strategies, projection checkpoints and rebuild, PostgreSQL parity. Verify evidence and provider parity. | Phase 1 gate |
| B1 | 3 | Compare three strategies on identical fixtures with deterministic verification and repeated trials. Separate preparation from execution cost and validate AgentMeter mapping against its SDK. | S1 |
| G1 | 4 | Authenticated REST/MCP, framework integrations, retention, local deployments, and optional consolidation. Verify authorization and deletion across derived systems. | J3, S1, B1 |
| V1 | 5 | Optional dashboard for history, provenance, comparisons and cost. Verify read access and results against SDK metrics. | B1, G1 |

Run relevant tests, check acceptance criteria, review security, and document
outstanding gaps before advancing each phase.

## Status

The research MVP has an offline SQLite journal, provenance and causal queries,
a semantic adapter, three comparable strategies, an executable synthetic
benchmark, and basic cost telemetry. PostgreSQL journals and SQL projection
replay were also implemented and tested. See the
[initial benchmark report](docs/benchmarks/synthetic-v1.md).

The next governance and integration phase covers authenticated REST and MCP
entry points, framework adapters, configurable retention and consolidation.
Model-controlled experiments and an optional dashboard remain future work.
