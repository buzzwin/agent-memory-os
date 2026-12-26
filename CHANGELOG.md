# Changelog

## Unreleased

### Added

- The audit trail can also keep records in the format of the IETF Internet-Draft [draft-sharif-agent-audit-trail-09](https://datatracker.ietf.org/doc/html/draft-sharif-agent-audit-trail-09), with `aat=AATProfile(...)`. `agent-memory-audit aat-export` and `aat-verify` export and check them. This is experimental and does not cover the whole draft. See [what is not covered](docs/agent-audit-trail-draft.md#what-is-not-covered).

### Changed

- Turning these records on upgrades the journal, and older versions cannot open it afterwards. Other journals stay as they are.

## 2.3.0

### Added

- The audit trail records three more agent libraries: `AuditRunHooks` for the OpenAI Agents SDK, `ClaudeAgentAudit` for the Claude Agent SDK and `audit_crew` for CrewAI. See the [audit trail guide](docs/audit-trail.md).
- Audit entries carry the ID of the LangSmith trace they ran in, and the HTML report shows it.

## 2.2.0

### Added

- The event journal links its entries in a hash chain, on SQLite and PostgreSQL. `verify_chain` finds events that were changed, dropped, reordered or added around the chain. Removing an event's content keeps the chain complete.
- Entries can be signed with an Ed25519 key, and keys can be rotated. This needs the new `audit` extra.
- `AuditTrail` records inputs, answers, tool calls, policy checks and human reviews. It can mask personal data, and by default stops an agent whose steps cannot be saved.
- `audit_openai` records calls made with an OpenAI client. `AuditCallbackHandler` records LangChain and LangGraph agents.
- `agent-memory-audit` makes keys, exports a journal and checks an export offline, with an HTML or JSON report. See the [audit trail guide](docs/audit-trail.md).

### Changed

- Opening a journal upgrades it, and older versions cannot open it afterwards. Events saved before the upgrade are not covered by the chain.

### Fixed

- The package metadata says Apache 2.0, like the `LICENSE` file. It said MIT.

## 2.1.0

### Added

- `MemoryMiddleware` gives agents built with LangChain's `create_agent` notes that last across conversations. It needs LangChain 1.1 or later.
- `AgentMemory` does the same for any LangGraph graph, through a prompt helper and two tools. Notes can be kept apart per user.
- `OpenAIAgentMemory` does the same for the OpenAI Agents SDK. It needs `openai-agents` 0.18.1 or later, which the new `openai-agents` extra installs.
- `CrewAIMemory` keeps notes in the `memory` setting of a CrewAI crew or agent, without an embedding model. It needs CrewAI 1.12.2 or later, from the new `crewai` extra. The `all` extra leaves it out, because CrewAI needs older `openai` and `mcp` packages.
- `ClaudeAgentMemory` adds notes to Claude Agent SDK agents. It needs `claude-agent-sdk` 0.2.101 or later, from the new `claude-agent-sdk` extra. The `all` extra leaves it out, because the SDK is a large download.
- Note search ranks notes by the words they share with the query, on SQLite and PostgreSQL. It used to need the exact phrase on SQLite and every word on PostgreSQL. It matches words, not meaning.

### Changed

- Search returns more notes than before, ordered by relevance instead of date.
- LangChain and LangGraph agents search only their own notes. To search across agents, call `MemoryManager.search_memory` without an `agent_id`.
- The `langchain` extra needs LangChain 1.1 and the `langgraph` extra needs LangGraph 1.0.2. Both need Python 3.10 or later. `langchain-classic` replaces `langchain-community`.
- `MemoryGraph` nodes receive a dictionary. Declare extra fields in `create_graph(state_fields)`.
- `MemoryNode` returns only the `memory_result` field instead of the whole state. It used to duplicate lists that LangGraph accumulates, and fail beside parallel nodes. Graphs built on a plain `dict` state must declare their fields, or later nodes see only `memory_result`.
- `checkpoint_dir` on `MemoryGraph` is deprecated. It never wrote files. Pass a checkpointer to `compile_graph`.
- `create_memory_tools` rejects an `agent_id` that is not a non-empty string.
- SQLite files get a search index the first time they are opened. This needs SQLite's FTS5. Version 2.0.1 can still use the same file.
- Choosing the Pinecone store raises `NotImplementedError`. It never worked, and the README no longer says it does.

### Fixed

- `MemoryGraph` passes its input to the graph. LangGraph dropped it before. It also recalls notes for chat messages.
- `MemoryAPIClient` and `AsyncMemoryAPIClient` can send requests with a memory type, such as creating a memory. These always failed before.
- `POSTGRESQL_CONNECTION_STRING` is used. The documentation described it, but nothing read it.
- `MemoryCallbackHandler` works inside `create_agent` and records tool results.
