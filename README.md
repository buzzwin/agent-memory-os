# agent-memory-os

Agent Memory OS is an open-source memory layer for AI agents — providing persistent, semantic + episodic memory that spans time, tools, and multi-agent systems.

## Audit trail: why did my agent do that?

Record what an agent was given, what it did and who reviewed it, in your own
SQLite or PostgreSQL database. A check shows whether anyone changed the records
later, and which one.

Try it without an API key. In the demo, a scripted support agent refunds an order
that is 95 days old when the limit is 30, and then someone edits the record:

```sh
git clone https://github.com/buzzwin/agent-memory-os
cd agent-memory-os
python -m pip install '.[audit]'
python -m examples.audit_trail_demo demo
```

```text
SIGNED: 9 entries
...
Someone edits the file to hide the late refund:
BROKEN: 9 entries
  Entry 6: The event was changed after it was written.
```

Open `demo/report.html` and `demo/changed.html` to see both reports.

It records OpenAI, OpenAI Agents SDK, Claude Agent SDK, LangChain, LangGraph and
CrewAI agents. It detects changes and does not prevent them, and it cannot show
that the agent recorded the truth. The [audit trail guide](https://github.com/buzzwin/agent-memory-os/blob/main/docs/audit-trail.md)
covers setup, signing and the other limits.

# 🧠 Agent Memory OS

- [What Agent Memory OS does](docs/FEATURES.md) — a plain-language guide to the repo’s features.
- [What should an AI agent remember?](https://gunjanvi.medium.com/what-should-an-ai-agent-remember-40a4ad5b3318) — the Medium post on V2’s architecture and first benchmark.

## Overview

Modern LLM agents are smart — but forgetful.

They can answer questions, write code, and simulate workflows, but as soon as the session ends, they forget everything. This creates brittle experiences, limits long-term learning, and makes it hard to scale AI assistants in real-world use cases.

**Agent Memory OS** solves this by offering a plug-and-play memory architecture that adds persistent, structured memory to your AI agents — across sessions, across tasks, and even across teams of agents.

---

## 🚧 The Problem

LLM agents today lack true long-term memory.

- ❌ Agents forget previous conversations or context unless manually re-fed.
- ❌ Developers have to rebuild memory pipelines from scratch for every app.
- ❌ No standard for sharing memory across agents or workflows.
- ❌ Vector search ≠ structured memory with episodic or semantic context.
- ❌ No temporal awareness — agents don't "remember what happened when."

This results in fragile systems and poor user experience.

---

## ✅ The Solution

**Agent Memory OS** is a developer-first memory framework for agentic systems.

- 🧩 Unified **episodic**, **semantic**, and **temporal** memory
- 🔁 Works across **LangChain**, **CrewAI**, **LangGraph**, **REST API**, and custom agents
- 🧠 Designed for **multi-agent collaboration** with shared context
- 📚 Easily plug into your LLM pipeline via a simple SDK, API, or HTTP
- ⏱️ Supports time-aware memory recall and timeline reconstruction

---

## 🛠️ Who It's For

- AI engineers building assistants, copilots, and autonomous workflows
- Teams using LangGraph, CrewAI, LangChain, or REST APIs
- Developers building apps that need persistent, evolving memory

---

## 📋 Implementation Status

### ✅ **Fully Implemented**

#### Core Memory System

- **MemoryManager** - Main interface for memory operations
- **MemoryEntry** - Data model for individual memories
- **MemoryType** - Enum for episodic, semantic, and temporal memory types
- **SQLiteStore** - Persistent storage backend with full CRUD operations
- **AuditTrail** - Records agent activity in a signed event journal that shows later changes, and links each step to its LangSmith trace. See the [audit trail guide](https://github.com/buzzwin/agent-memory-os/blob/main/docs/audit-trail.md). It can also keep [records in an IETF draft format](https://github.com/buzzwin/agent-memory-os/blob/main/docs/agent-audit-trail-draft.md) (experimental)
- **Basic embedding generation** - Hash-based embeddings for demo purposes

#### Memory Operations

- ✅ Add memories with metadata and timestamps
- ✅ Search memories by content (ranked word search, with stemming)
- ✅ LangChain and LangGraph agents search only their own memories. To search across agents, call `MemoryManager.search_memory` without an `agent_id`
- ✅ Filter memories by type, agent_id, session_id
- ✅ Retrieve episodic memories for specific agents/sessions
- ✅ Get chronological timeline of memories
- ✅ Memory persistence across sessions

#### Utilities

- ✅ Time utilities for timestamp formatting and parsing
- ✅ Embedding utilities with cosine similarity calculations
- ✅ Memory serialization (to_dict/from_dict)

#### Testing & Examples

- ✅ Unit and integration tests, run in CI on Python 3.10, 3.11 and 3.12
- ✅ Memory persistence demonstration

#### LangChain Integration ✅ **COMPLETE**

- ✅ **MemoryMiddleware** - Notes across conversations for `create_agent` agents (LangChain 1.1+)
- ✅ **MemoryChain** - LangChain chain with automatic memory storage and retrieval
- ✅ **MemoryTool** - LangChain tool for agents to store facts and search memories
- ✅ **MemoryCallbackHandler** - Automatic memory storage during chain/agent execution
- ✅ **MemoryAwareAgent** - Wrapper for any LangChain agent with memory capabilities
- ✅ **Complete integration demo** - Working example with all components
- ✅ **Memory persistence** - Memories survive across sessions and agent restarts
- ✅ **Memory search** - Ranked word search for relevant memories
- ✅ **Timeline retrieval** - Get chronological history of agent activities

#### Claude Agent SDK Integration

- ✅ **ClaudeAgentMemory** - Notes across conversations, per agent or per user

#### CrewAI Integration

- ✅ **CrewAIMemory** - Notes across runs, per crew, agent or user

#### OpenAI Agents SDK Integration

- ✅ **OpenAIAgentMemory** - Notes across conversations, per agent or per user

#### LangGraph Integration ✅ **NEW - COMPLETE**

- ✅ **AgentMemory** - Notes across conversations for any graph, per agent or per user
- ✅ **MemoryGraph** - Complete memory-aware LangGraph workflow wrapper
- ✅ **MemoryState** - State class with memory capabilities for LangGraph
- ✅ **MemoryNode** - Node that provides memory operations in workflows
- ✅ **MemoryToolNode** - Tools that can be used in any LangGraph workflow
- ✅ **create_memory_tools** - Helper function to create memory tools
- ✅ **Complete integration demo** - 4 comprehensive demos showing different usage patterns
- ✅ **Memory persistence** - Memories survive across graph executions
- ✅ **Agent-specific memory isolation** - Each agent/workflow has isolated memory
- ✅ **ToolNode compatibility** - Works with latest LangGraph ToolNode API
- ✅ **Dict-based state management** - Maximum compatibility with LangGraph

#### REST API Integration ✅ **NEW - COMPLETE**

- ✅ **FastAPI-based REST API** for remote memory access
- ✅ **Full CRUD**: create, update, delete, search, and list memories
- ✅ **Agent-specific endpoints** and statistics
- ✅ **Health and status endpoints**
- ✅ **Python client library** (`MemoryAPIClient`, `AsyncMemoryAPIClient`)
- ✅ **Comprehensive demo** (`examples/api_demo.py`)
- ✅ **Interactive docs** at `/docs` and `/redoc`

#### Web UI Integration ✅ **NEW - COMPLETE**

- ✅ **Modern web interface** for memory visualization and management
- ✅ **Real-time statistics** and memory type breakdowns
- ✅ **Interactive search and filtering** by type, agent, and importance
- ✅ **Memory detail views** with full metadata
- ✅ **Create and delete memories** directly from the UI
- ✅ **Responsive design** that works on desktop and mobile
- ✅ **Auto-refresh** and live updates
- ✅ **Sample data demo** (`examples/web_ui_demo.py`)

#### MCP (Model Context Protocol) Integration ✅ **NEW - COMPLETE**

- ✅ **Complete MCP server implementation** for Claude Desktop integration
- ✅ **Memory tools**: search, create, update, delete, and get statistics
- ✅ **Memory resources**: individual memories and summary overview
- ✅ **Multiple storage backends**: SQLite and PostgreSQL
- ✅ **CLI interface**: `agent-memory-mcp` command with full configuration options
- ✅ **stdio mode**: Works with Claude Desktop and other local MCP clients
- ✅ **Configuration files**: Ready-to-use configs for Claude Desktop
- ✅ **Comprehensive demo** (`examples/mcp_server_demo.py`)

### 🚧 **Partially Implemented**

#### Search

- ✅ **Ranked word search** for SQLite and PostgreSQL. It matches shared words, not meaning
- ❌ **Search by meaning**. Embeddings are placeholders made from a hash, and search does not use them
- ❌ **Pinecone**. The store is unfinished and cannot be created yet

#### LangChain Integration

- ⚠️ **Older classes** - `MemoryChain` and `MemoryAwareAgent` use LangChain's older chains and `AgentExecutor`. Use `MemoryMiddleware` for new agents

### ❌ **Not Yet Implemented**

#### Advanced Features

- ❌ Vector similarity search using embeddings
- ❌ Integration with proper embedding models (OpenAI, sentence-transformers)
- ❌ Memory compression and summarization
- ❌ Memory importance scoring
- ❌ Automatic memory cleanup/archival
- ❌ Multi-agent memory sharing protocols

#### Storage Backends

- ✅ **PostgreSQL Integration** - Production-ready relational database
  - ✅ Full-text search with PostgreSQL's tsvector/tsquery
  - ✅ JSONB support for flexible metadata storage
  - ✅ ACID compliance and transaction support
  - ✅ High-performance indexing and querying
  - ✅ Scalable for large memory datasets
- ✅ **Store Factory** - Adapter pattern for multiple backends
- ❌ Pinecone (started, not usable yet)
- ❌ Redis backend
- ❌ Other vector databases (Weaviate, Qdrant, etc.)
- ❌ Cloud storage options

#### Advanced Memory Features

- ❌ Memory relationships and linking
- ❌ Memory versioning and history
- ❌ Memory privacy and access control
- ❌ Memory export/import functionality
- ❌ Memory analytics and insights

---

## 🔍 MVP Goal

Enable a basic CrewAI, LangChain, LangGraph, or REST API agent to:

- ✅ Remember key facts across sessions
- ✅ Recall specific past interactions (episodic)
- ✅ Retrieve relevant info when prompted (ranked word search)
- ✅ Track events across time
- ✅ Access and manage memory remotely via HTTP or Python client

**✅ MVP COMPLETED** - All core memory functionality is working with LangChain, LangGraph, and REST API integrations!

---

## 📦 Project Structure

```
agent-memory-os/
├── agent_memory_sdk/          # Core SDK
│   ├── __init__.py
│   ├── memory.py              # MemoryManager class
│   ├── models.py              # Data models (MemoryEntry, MemoryType)
│   ├── store/                 # Storage backends
│   │   ├── __init__.py
│   │   ├── base_store.py      # Abstract base class
│   │   ├── sqlite_store.py    # SQLite storage implementation
│   │   ├── pinecone_store.py  # Pinecone storage (unfinished)
│   │   └── store_factory.py   # Store factory for backend selection
│   ├── utils/                 # Utility functions
│   │   ├── __init__.py
│   │   ├── embedding_utils.py # Embedding generation and similarity
│   │   └── time_utils.py      # Time formatting utilities
│   ├── api/                   # REST API (FastAPI server, client, models)
│   │   ├── __init__.py
│   │   ├── server.py          # FastAPI app and endpoints
│   │   ├── models.py          # Pydantic models for API
│   │   ├── client.py          # Python/async client for API
│   │   └── static/            # Web UI static files
│   │       ├── index.html     # Main web UI page
│   │       ├── styles.css     # Web UI styles
│   │       └── app.js         # Web UI JavaScript
│   └── integrations/          # Framework integrations
│       ├── __init__.py
│       ├── notes.py           # Save, search and prompt logic they share
│       ├── agent_memory.py    # AgentMemory for LangGraph graphs
│       ├── openai_agents.py   # OpenAIAgentMemory
│       ├── crewai.py          # CrewAIMemory
│       ├── claude_agent.py    # ClaudeAgentMemory
│       ├── langchain/         # LangChain integration
│       │   ├── __init__.py
│       │   ├── memory_chain.py        # MemoryChain class
│       │   ├── memory_tool.py         # MemoryTool class
│       │   ├── memory_callback.py     # MemoryCallbackHandler
│       │   └── memory_agent.py        # MemoryAwareAgent wrapper
│       ├── langgraph/         # LangGraph integration
│       │   ├── __init__.py
│       │   ├── memory_graph.py        # MemoryGraph class
│       │   ├── memory_state.py        # MemoryState class
│       │   ├── memory_node.py         # MemoryNode class
│       │   └── memory_tool_node.py    # MemoryToolNode class
│       └── mcp/               # MCP (Model Context Protocol) integration
│           ├── __init__.py
│           └── memory_mcp_server.py   # MCP server implementation
├── examples/                  # Integration examples
│   ├── crewai_memory_demo.py  # Core memory demo
│   ├── langchain_agent_demo.py  # LangChain create_agent demo
│   ├── langchain_memory_demo.py # Older LangChain chains demo
│   ├── langgraph_memory_demo.py # LangGraph integration demo
│   ├── mcp_server_demo.py     # MCP server demo
│   ├── api_demo.py            # REST API demo (HTTP, client, async)
│   └── web_ui_demo.py         # Web UI demo with sample data
├── tests/                     # Unit tests
│   ├── __init__.py
│   └── test_memory.py         # Comprehensive test suite
├── requirements.txt           # Dependencies
└── README.md                 # This file
```

---

## 🚀 Quick Start

### Installation

```bash
git clone <repository>
cd agent-memory-os
pip install -r requirements.txt
```

### Run the REST API Server

```bash
# Run from the project root directory
python run_api.py --host 127.0.0.1 --port 8000
```

**API Endpoints:**

- 📚 **Docs**: http://127.0.0.1:8000/docs (Interactive API documentation)
- 🔍 **ReDoc**: http://127.0.0.1:8000/redoc (Alternative API docs)
- ❤️ **Health**: http://127.0.0.1:8000/health (Server status)
- 🎨 **Web UI**: http://127.0.0.1:8000 (Interactive web interface)

**Features:**

- Full CRUD operations for memories
- Ranked word search and filtering
- Agent-specific endpoints
- Real-time statistics and health monitoring

### Use the Python Client

```python
from agent_memory_sdk.api import MemoryAPIClient
from agent_memory_sdk.api.models import MemoryCreateRequest
from agent_memory_sdk.models import MemoryType

with MemoryAPIClient("http://localhost:8000") as client:
    req = MemoryCreateRequest(content="Hello", memory_type=MemoryType.SEMANTIC)
    memory = client.create_memory(req)
    print(memory)
```

### Use the Async Python Client

```python
import asyncio
from agent_memory_sdk.api import AsyncMemoryAPIClient
from agent_memory_sdk.api.models import MemoryCreateRequest
from agent_memory_sdk.models import MemoryType

async def main():
    async with AsyncMemoryAPIClient("http://localhost:8000") as client:
        req = MemoryCreateRequest(content="Async hello", memory_type=MemoryType.EPISODIC)
        memory = await client.create_memory(req)
        print(memory)

asyncio.run(main())
```

### Try the REST API Demo

```bash
python examples/api_demo.py
```

### Try the Web UI Demo

```bash
# Run from any directory - the script will automatically find the project root
python examples/web_ui_demo.py
```

This will:

1. **Create sample memory data** with various types and agents
2. **Launch the web UI server** at http://localhost:8000
3. **Open your browser** automatically to the web interface
4. **Show interactive features** like search, filtering, and memory management

**Web UI Features:**

- 📊 Real-time memory statistics and breakdowns
- 🔍 Interactive search and filtering by type, agent, and importance
- 📝 Create and delete memories directly from the interface
- 📱 Responsive design for desktop and mobile
- 🔄 Auto-refresh and live updates

### Basic Usage (SDK)

```python
from agent_memory_sdk import MemoryManager, MemoryType

# Initialize memory manager (uses a local SQLite file by default)
memory_manager = MemoryManager()

# Add memories
memory_manager.add_memory(
    content="User prefers Python programming",
    memory_type=MemoryType.SEMANTIC,
    agent_id="my_agent",
    importance=8.0,
    tags=["preference", "programming"]
)

# Search memories by their words, best match first
results = memory_manager.search_memory("Python")
```

### Storage Backends

The system supports multiple storage backends:

#### SQLite (Default - Local)

```python
# Local SQLite storage
memory_manager = MemoryManager(store_type="sqlite", db_path="memories.db")
```

#### PostgreSQL (Production - Relational Database)

```bash
# Set environment variables
export POSTGRESQL_HOST="localhost"
export POSTGRESQL_PORT="5432"
export POSTGRESQL_DATABASE="agent_memory"
export POSTGRESQL_USER="postgres"
export POSTGRESQL_PASSWORD="your_password"

# OR use connection string
export POSTGRESQL_CONNECTION_STRING="postgresql://user:pass@host:port/db"
```

```python
# PostgreSQL storage with full-text search
memory_manager = MemoryManager(store_type="postgresql")

# Or with explicit connection parameters
memory_manager = MemoryManager(
    store_type="postgresql",
    host="localhost",
    port="5432",
    database="agent_memory",
    user="postgres",
    password="your_password"
)
```

### LangChain Integration

`MemoryMiddleware` gives an agent built with `create_agent` notes that last across conversations. It needs LangChain 1.1 or later.

```python
from agent_memory_sdk import MemoryManager, MemoryMiddleware
from langchain.agents import create_agent

agent = create_agent(
    "openai:gpt-5.5",
    middleware=[MemoryMiddleware(MemoryManager(), agent_id="assistant")],
)
agent.invoke({"messages": [("user", "I like my editor dark")]})
```

- **Recall:** notes that share words with the user's latest message are added to the system prompt. They are not written to the conversation.
- **Tools:** the agent gets `save_memory` and `search_memory`, and decides what is worth saving.

To keep notes apart per user, pass a function of the runtime instead of a fixed ID:

```python
from dataclasses import dataclass

@dataclass
class User:
    user_id: str

agent = create_agent(
    "openai:gpt-5.5",
    middleware=[MemoryMiddleware(MemoryManager(), agent_id=lambda runtime: runtime.context.user_id)],
    context_schema=User,
)
agent.invoke({"messages": [("user", "Hello")]}, context=User("ana"))
```

Middleware works alongside a LangGraph checkpointer, which keeps the messages of one conversation. Run `python examples/langchain_agent_demo.py` for a demo that needs no API key.

`MemoryChain`, `MemoryTool`, `MemoryCallbackHandler` and `MemoryAwareAgent` still work with LangChain's older chains and `AgentExecutor`. LangChain 1.0 moved those to the `langchain-classic` package.

### LangGraph Integration

`AgentMemory` adds notes that last across conversations to any LangGraph graph. It needs LangGraph 1.0.2 or later.

```python
from dataclasses import dataclass

from agent_memory_sdk import AgentMemory, MemoryManager
from langchain.chat_models import init_chat_model
from langchain_core.messages import SystemMessage
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.runtime import Runtime

@dataclass
class User:
    user_id: str

memory = AgentMemory(MemoryManager(), agent_id=lambda runtime: runtime.context.user_id)
model = init_chat_model("openai:gpt-5.5").bind_tools(memory.tools)

def chat(state: MessagesState, runtime: Runtime[User]):
    system = SystemMessage(memory.prompt(state["messages"], runtime))
    return {"messages": [model.invoke([system, *state["messages"]])]}

graph = StateGraph(MessagesState, context_schema=User)
graph.add_node("chat", chat)
graph.add_node("tools", ToolNode(memory.tools))
graph.add_edge(START, "chat")
graph.add_conditional_edges("chat", tools_condition)
graph.add_edge("tools", "chat")
agent = graph.compile()

agent.invoke({"messages": [("user", "I like green tea")]}, context=User("ana"))
```

- **`memory.prompt(...)`** returns instructions plus the notes that share words with the user's latest message. In an async node, use `await memory.aprompt(...)`.
- **`memory.tools`** lets the model save and search notes.
- **`agent_id`** can be a fixed string when every user shares the same notes.

Run `python examples/langgraph_agent_demo.py` for a demo that needs no API key.

`MemoryGraph`, `MemoryNode` and `create_memory_tools` are also available, for one fixed agent ID. `MemoryNode` updates only the `memory_result` field, so declare that field in your state.

### OpenAI Agents SDK Integration

`OpenAIAgentMemory` adds notes that last across conversations to an OpenAI Agents SDK agent. It needs `openai-agents` 0.18.1 or later.

```bash
pip install "agentic-memory-os[openai-agents]"
```

```python
from dataclasses import dataclass

from agent_memory_sdk import MemoryManager, OpenAIAgentMemory
from agents import Agent, Runner

@dataclass
class User:
    user_id: str

memory = OpenAIAgentMemory(MemoryManager(), agent_id=lambda run: run.context.user_id)
agent = Agent(
    name="Assistant",
    instructions=memory.instructions("You are a helpful assistant."),
    tools=memory.tools,
)
Runner.run_sync(agent, "I like green tea", context=User("ana"))
```

- **`memory.instructions(...)`** adds the notes that share words with the user's latest message. It takes text or an instructions function.
- **`memory.tools`** lets the model save and search notes.
- **`agent_id`** can be a fixed string when every user shares the same notes.
- An SDK session keeps the messages of one conversation. These notes carry facts between conversations, so you can use both.

Run `python examples/openai_agents_demo.py` for a demo that needs no API key.

### CrewAI Integration

`CrewAIMemory` goes in the `memory` setting of a CrewAI crew or agent. It needs CrewAI 1.12.2 or later, and Python 3.10 to 3.13.

```bash
pip install "agentic-memory-os[crewai]"
```

```python
from agent_memory_sdk import CrewAIMemory, MemoryManager
from crewai import Agent, Crew, Task

host = Agent(role="Host", goal="Look after guests", backstory="You remember what guests like.")
task = Task(description="I like green tea", expected_output="One line", agent=host)
memory = CrewAIMemory(MemoryManager(), agent_id="ana")
Crew(agents=[host], tasks=[task], memory=memory).kickoff()
```

- CrewAI adds related notes to each task, and gives its agents tools to search and save notes.
- It needs no embedding model and makes no extra model calls. Search matches words, not meaning.
- Only what an agent chooses to save is kept. Task results are not saved automatically.
- Agents in a crew share its notes. Set `memory` on an agent to give it notes of its own. For notes per user, build the crew with that user's ID.
- CrewAI's scopes, categories and private memories are not supported. Asking for them raises an error.
- The `all` extra leaves CrewAI out, because it needs older `openai` and `mcp` packages than the other integrations.

Run `python examples/crewai_agent_demo.py` for a demo that needs no API key.

### Claude Agent SDK Integration

`ClaudeAgentMemory` adds notes that last across conversations to a Claude Agent SDK agent. It needs `claude-agent-sdk` 0.2.101 or later.

```bash
pip install "agentic-memory-os[claude-agent-sdk]"
```

```python
import asyncio

from agent_memory_sdk import ClaudeAgentMemory, MemoryManager
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

memory = ClaudeAgentMemory(MemoryManager(), agent_id="ana")
options = memory.add_to(ClaudeAgentOptions(system_prompt="Be brief."))

async def main():
    async for message in query(prompt="I like green tea", options=options):
        if isinstance(message, ResultMessage):
            print(message.result)

asyncio.run(main())
```

- **`memory.add_to(options)`** returns a copy of your options with memory added. Your own tools, hooks and MCP servers are kept.
- Notes that share words with each user message are added beside it, and Claude gets tools to save and search notes. The tools run without a permission prompt.
- For notes per user, make one `ClaudeAgentMemory` per user with that user's ID.
- The `all` extra leaves it out, because the SDK is a large download that includes Claude Code.

`examples/claude_agent_demo.py` calls Claude, so it needs an API key or a Claude Code sign-in.

### MCP (Model Context Protocol) Integration

Agent Memory OS provides a complete MCP server implementation that allows AI assistants like Claude Desktop to access and manage memories through the standardized Model Context Protocol.

#### Quick Start with Claude Desktop

1. **Install the MCP server:**

```bash
pip install 'agentic-memory-os[mcp]'
```

2. **Add to Claude Desktop configuration:**

   Copy the configuration from `mcp-server-config.json` to your Claude Desktop config:

   ```json
   {
     "mcpServers": {
       "agent-memory-os": {
         "command": "agent-memory-mcp",
         "args": ["--stdio"],
         "env": {
           "STORE_TYPE": "sqlite",
           "DB_PATH": "agent_memory.db"
         }
       }
     }
   }
   ```

3. **Restart Claude Desktop** and start using memory capabilities!

#### Available MCP Tools

The MCP server provides these tools to AI assistants:

- **`search_memories`** - Search for memories by their words, with filters
- **`create_memory`** - Create new memory entries with metadata
- **`get_memory_stats`** - Get statistics about stored memories
- **`delete_memory`** - Delete specific memories by ID
- **`update_memory`** - Update existing memory content and metadata

#### Available MCP Resources

- **`memory://*`** - Individual memory resources with full metadata
- **`memory://summary`** - Overview of all stored memories and statistics

#### CLI Usage

```bash
# Run in stdio mode (for Claude Desktop and other MCP clients)
agent-memory-mcp --stdio

# Use different storage backends
agent-memory-mcp --stdio --store-type postgresql --connection-string "postgresql://user:pass@localhost:5432/memories"
```

#### Advanced Configuration

For different storage backends, use the advanced configuration:

```json
{
  "mcpServers": {
    "agent-memory-os-postgresql": {
      "command": "agent-memory-mcp",
      "args": ["--stdio", "--store-type", "postgresql"],
      "env": {
        "POSTGRESQL_CONNECTION_STRING": "postgresql://user:password@localhost:5432/agent_memory"
      }
    }
  }
}
```

#### Try the MCP Demo

```bash
# Run the MCP server demo
python examples/mcp_server_demo.py

# Run in stdio mode for Claude Desktop
python examples/mcp_server_demo.py --stdio
```

**MCP Demo Features:**

- 🧠 **Memory Management**: Create, search, and manage memories through MCP
- 🔗 **Claude Desktop Integration**: Works seamlessly with Claude Desktop
- 📊 **Multiple Storage Backends**: SQLite and PostgreSQL
- 🌐 **HTTP and stdio modes**: Flexible deployment options
- 🛠️ **Rich Tool Set**: Complete memory operations through MCP tools

### Run Demos

```bash
# All demos can be run from any directory - they'll automatically find the project root

# Core memory demo (SQLite backend)
python examples/crewai_memory_demo.py

# LangChain integration demo
python examples/langchain_agent_demo.py

# Older LangChain chains and AgentExecutor
python examples/langchain_memory_demo.py

# LangGraph integration demo
python examples/langgraph_agent_demo.py
python examples/langgraph_memory_demo.py

# OpenAI Agents SDK demo
python examples/openai_agents_demo.py

# CrewAI demo
python examples/crewai_agent_demo.py

# Claude Agent SDK demo (calls Claude)
python examples/claude_agent_demo.py

# MCP server demo (for Claude Desktop integration)
python examples/mcp_server_demo.py

# REST API demo (tests HTTP client and async client)
python examples/api_demo.py

# Web UI demo (creates sample data and launches web interface)
python examples/web_ui_demo.py

# PostgreSQL integration demo (requires PostgreSQL server)
python examples/postgresql_memory_demo.py
```

**Demo Features:**

- 🧠 **Core Demo**: Basic memory operations with SQLite
- 🔗 **LangChain Demo**: Memory-aware chains, tools, and agents
- 📊 **LangGraph Demo**: Memory integration with workflows and state
- 🔌 **MCP Demo**: Claude Desktop integration with memory tools
- 🌐 **API Demo**: HTTP client, async client, and REST endpoints
- 🎨 **Web UI Demo**: Interactive web interface with sample data
- 🐘 **PostgreSQL Demo**: Full-text search with relational database

### Run Tests

```bash
python -m pytest tests/ -v
```

### Troubleshooting

**Common Issues:**

1. **"run_api.py not found" error**

   - ✅ **Fixed**: All demo scripts now automatically find the project root
   - Run demos from any directory: `python examples/web_ui_demo.py`

2. **PostgreSQL connection errors**

   - Install driver: `pip install psycopg2-binary`
   - Set environment variables: `export POSTGRESQL_HOST="localhost"`
   - Create database: `createdb agent_memory`
   - Check connection: `psql -h localhost -U postgres -d agent_memory`

3. **API server startup errors**

   - ✅ **Fixed**: MemoryManager initialization now properly handles store types
   - Ensure you're in the project root: `python run_api.py --host 127.0.0.1 --port 8000`

4. **Memory search returning 0 results**
   - Check if memories were saved successfully
   - Search matches words, not meaning. Try a word that appears in the memory
   - Check stderr. The stores print errors there and return no results

---

## 🔗 Status

🚀 **MVP Complete** — Memory works with SQLite and PostgreSQL storage, ranked word search, LangChain, LangGraph, OpenAI Agents SDK, CrewAI, Claude Agent SDK, MCP and REST API integrations, and persists across sessions.

**Current Capabilities:**

- ✅ Persistent memory storage and retrieval
- ✅ LangChain integration with chains, tools, and agents
- ✅ LangGraph integration with workflows, state management, and tools
- ✅ MCP integration for Claude Desktop and other AI assistants
- ✅ REST API for remote memory access (HTTP, Python, async)
- ✅ Web UI for memory visualization and management
- ✅ Memory-aware responses with context
- ✅ Timeline and ranked word search
- ✅ Cross-session memory persistence
- ✅ Agent-specific memory isolation
- ✅ **Robust demo scripts** that work from any directory

**Next Milestones:**

1. Optional embeddings, to search by meaning
2. Implement memory compression and summarization
3. Add memory importance scoring

---

## 📬 Stay in the Loop

Want to contribute or test it early? Reach out or open an issue!

## V2 event journal

The distribution is named `agentic-memory-os`, and Python imports still use
`agent_memory_sdk`. To install V2 directly from GitHub:

```sh
python -m pip install 'agentic-memory-os[journal] @ git+https://github.com/buzzwin/agent-memory-os.git'
```

`[journal]` adds the PostgreSQL driver to the base install, which requires
Pydantic. For SQLite only, omit the extra. Use `[legacy]` for the existing
`MemoryManager`, `[api]` or `[mcp]` for server integrations, or `[all]` for
all runtime integrations except CrewAI
and the Claude Agent SDK. See the [PyPI release guide](PYPI_DISTRIBUTION.md).

The opt-in `agent_memory_sdk.events` SDK records durable agent experiences
and retrieves them with full-text, timeline, correlation, and causal queries.
It uses a separate SQLite file and needs a Python SQLite build with FTS5.
Event ingestion and search operate offline and make no model calls.

From an environment with the SDK dependencies installed, run
`python -m examples.event_journal_demo` for an offline example.
For persistent deployment, provision an application-owned writable directory
and supply a distinct journal path when constructing `SQLiteEventJournal`.
Bind each handle to the authenticated tenant and agent in your application.
Opening a fresh file applies the journal schema automatically. Existing users
can introduce explicit new event capture alongside their memory store.

The [audit trail guide](https://github.com/buzzwin/agent-memory-os/blob/main/docs/audit-trail.md) shows how to record agents built
with OpenAI, the OpenAI Agents SDK, the Claude Agent SDK, LangChain, LangGraph or
CrewAI, sign the records, and check whether anyone changed them. Try it with `python -m examples.audit_trail_demo`.

See the [architecture](ARCHITECTURE.md), [journal contract](docs/specifications/event-journal.md),
[security guidance](docs/security/event-journal.md), and [roadmap](ROADMAP.md).

The [retrieval and projection guide](docs/specifications/retrieval-strategies.md)
covers the opt-in semantic, event history, and hybrid SDK strategies, optional
projection replay, and PostgreSQL journals.

Run the three-strategy comparison with `python -m benchmarks.run`. See the
[benchmark protocol and economics](docs/benchmarks/README.md).

The [V2 endpoint guide](docs/specifications/event-endpoints.md) covers opt-in
REST routes and MCP tools, including application-provided authorization.
