# Changelog

## 2.1.0

### Added

- `MemoryMiddleware` gives agents built with LangChain's `create_agent` notes that last across conversations. It needs LangChain 1.1 or later.
- Note search ranks notes by the words they share with the query, on SQLite and PostgreSQL. It used to need the exact phrase on SQLite and every word on PostgreSQL. It matches words, not meaning.

### Changed

- Search returns more notes than before, ordered by relevance instead of date.
- LangChain and LangGraph agents search only their own notes. To search across agents, call `MemoryManager.search_memory` without an `agent_id`.
- The `langchain` extra needs LangChain 1.1 and the `langgraph` extra needs LangGraph 1.0. Both need Python 3.10 or later. `langchain-classic` replaces `langchain-community`.
- `MemoryGraph` nodes receive a dictionary. Declare extra fields in `create_graph(state_fields)`.
- SQLite files get a search index the first time they are opened. This needs SQLite's FTS5. Version 2.0.1 can still use the same file.
- Choosing the Pinecone store raises `NotImplementedError`. It never worked, and the README no longer says it does.

### Fixed

- `MemoryGraph` passes its input to the graph. LangGraph dropped it before.
- `POSTGRESQL_CONNECTION_STRING` is used. The documentation described it, but nothing read it.
- `MemoryCallbackHandler` works inside `create_agent` and records tool results.
