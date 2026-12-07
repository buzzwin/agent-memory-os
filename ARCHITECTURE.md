# Agent Memory OS architecture

## Repository assessment

Baseline revision `42cc984` exposes mutable episodic and semantic memories through
`MemoryManager`, with timeline queries over timestamped memories. `StoreFactory`
selects SQLite, PostgreSQL, or Pinecone. The REST server constructs a SQLite
manager directly. MCP, LangChain, and LangGraph have separate integration modules.
The repository contains memory, regression, and integration tests. Client-backed
stores and integrations require runtime verification beyond source inspection.

Memory records combine stored knowledge and retrieval representation. The store
contract has no immutable journal, tenant-scoped stream positions, causal traversal,
or source-event provenance. Existing dependency and packaging configuration couples
the legacy SDK to optional integrations. Existing databases and public contracts
must remain usable as the journal is introduced.

## Phase 1 design

Add a separate Python SDK journal on an explicitly supplied SQLite file. Scope each
handle to a trusted application-assigned tenant and agent. Append transactions
write immutable records and searchable text together. Keep recorded UTC time and
commit order distinct. Use parameterized structured filters and native FTS5.
Governed deletion removes searchable content atomically and reserves event IDs
and stream positions. See the [Phase 1 specification](docs/specifications/event-journal.md)
and [roadmap](ROADMAP.md).

## Research foundation

Hatchery reports that direct historical search can benefit from stronger models
and that consolidation can help in some settings. Sutton's argument motivates
testing whether general search improves as inference resources grow. Future
experiments should hold evidence and task criteria constant while varying the
retrieval strategy. AgentMeter's documented task context takes explicitly recorded
model, tool, retry, and human intervention charges. Its successful-task metric
includes the cost of failed attempts in the numerator. The journal can operate
independently of these experiments and integrations.

- [Hatchery study](https://hatchery.build/blog/the-bitter-lesson-for-agent-memory)
- [Richard Sutton's essay](https://bitterlesson.org/)
- [AgentMeter SDK and metrics](https://github.com/buzzwin/agentmeter)

## Phase 1 verification

Python 3.13 with SQLite 3.54.1 ran 53 passing tests and two skips, including six
new journal tests. The unchanged baseline had 47 passing tests and two skips
using the same legacy integration versions. The offline demo verified a
persisted event after reopening the journal and searched its payload.

The initial unconstrained install failed because LangChain 1.x moved legacy
integration classes. Compatibility imports now resolve those classes from
the compatibility package on LangChain 1.x, and the fresh-install Phase 1
suite passes with 53 passing tests and two unconfigured backend skips.

## Phase 2 design

The SDK exposes explicit semantic, event history, and hybrid strategies.
SQLite and PostgreSQL both support source-linked projections and transactional
redaction. See the [strategy contract](docs/specifications/retrieval-strategies.md)
and [design decision](docs/architecture-decisions/0002-provenance-and-strategies.md).

## Phase 3 research MVP

The benchmark executes opt-in strategies with common limits and deterministic
verification. The cost ledger deduplicates charges by measurement ID, reports
estimated and measured costs distinctly, and includes unsuccessful attempts
in the numerator. AgentMeter integration is optional and consumes the same
itemized query costs through its public task API. See the
[benchmark guide and observed results](docs/benchmarks/README.md).

The final MVP check passed 61 tests against a disposable PostgreSQL 17 cluster
and the current LangChain dependency set, with AgentMeter installed from
revision `2764a9f`. The sole skip is a pre-existing Pinecone implementation
gap. The legacy class exposes low-level vector operations and leaves six
`BaseStore` methods abstract, so it cannot be instantiated through
`StoreFactory`. The MVP adds no Pinecone dependency or behavior changes.
