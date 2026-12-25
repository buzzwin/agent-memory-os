"""
MCP (Model Context Protocol) Server for Agent Memory OS

Implements the Model Context Protocol to expose memory capabilities
to MCP-compatible clients like Claude Desktop and other AI assistants.
"""

import asyncio
import json
from typing import Any, Dict, List, Literal, Optional

# Load environment variables from .env file
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    # dotenv not installed, continue without it
    pass

try:
    from mcp.server.mcpserver import MCPServer

    MCP_AVAILABLE = True
except ImportError:
    try:
        # mcp 1.x name for the same interface
        from mcp.server.fastmcp import FastMCP as MCPServer

        MCP_AVAILABLE = True
    except ImportError:
        MCP_AVAILABLE = False

from ...memory import MemoryManager
from ...models import MemoryType

MemoryTypeName = Literal["episodic", "semantic", "temporal"]


def _memory_type(name: Optional[str]) -> Optional[MemoryType]:
    return MemoryType(name) if name else None


class MemoryMCPServer:
    """
    MCP server that exposes Agent Memory OS capabilities through the Model Context Protocol.
    """

    def __init__(
        self,
        memory_manager: Optional[MemoryManager] = None,
        server_name: str = "agent-memory-os",
        **memory_kwargs,
    ):
        if not MCP_AVAILABLE:
            raise ImportError(
                "MCP SDK not available. Install with: pip install 'agentic-memory-os[mcp]'"
            )
        self.memory_manager = memory_manager or MemoryManager(**memory_kwargs)
        self.server = MCPServer(server_name)
        self._register_tools()
        self._register_resources()

    def _register_tools(self):
        manager = self.memory_manager

        @self.server.tool()
        def search_memories(
            query: str = "",
            memory_type: Optional[MemoryTypeName] = None,
            agent_id: Optional[str] = None,
            limit: int = 10,
            min_importance: Optional[float] = None,
            tags: Optional[List[str]] = None,
        ) -> Dict[str, Any]:
            """Search memories by text, type, agent, minimum importance (0-10), or tags."""
            memories = manager.search_memory(
                query,
                _memory_type(memory_type),
                limit=limit,
                agent_id=agent_id,
                min_importance=min_importance,
                tags=tags,
            )
            return {
                "memories": [m.to_dict() for m in memories],
                "total_count": len(memories),
            }

        @self.server.tool()
        def create_memory(
            content: str,
            memory_type: MemoryTypeName,
            agent_id: Optional[str] = None,
            importance: float = 5.0,
            tags: Optional[List[str]] = None,
            metadata: Optional[Dict[str, Any]] = None,
        ) -> Dict[str, Any]:
            """Create a new memory entry."""
            memory = manager.add_memory(
                content,
                MemoryType(memory_type),
                agent_id=agent_id,
                importance=importance,
                tags=tags,
                metadata=metadata,
            )
            return {"success": True, "memory": memory.to_dict()}

        @self.server.tool()
        def update_memory(
            memory_id: str,
            content: Optional[str] = None,
            importance: Optional[float] = None,
            tags: Optional[List[str]] = None,
            metadata: Optional[Dict[str, Any]] = None,
        ) -> Dict[str, Any]:
            """Update an existing memory. Fields left out keep their current value."""
            fields = {
                "content": content,
                "importance": importance,
                "tags": tags,
                "metadata": metadata,
            }
            memory = manager.update_memory(
                memory_id,
                **{name: value for name, value in fields.items() if value is not None},
            )
            if memory is None:
                return {
                    "success": False,
                    "message": f"Memory {memory_id} not found or could not be updated",
                }
            return {"success": True, "memory": memory.to_dict()}

        @self.server.tool()
        def delete_memory(memory_id: str) -> Dict[str, Any]:
            """Delete a specific memory by ID."""
            if manager.delete_memory(memory_id):
                return {
                    "success": True,
                    "message": f"Memory {memory_id} deleted successfully",
                }
            return {
                "success": False,
                "message": f"Memory {memory_id} not found or could not be deleted",
            }

        @self.server.tool()
        def get_memory_stats(
            memory_type: Optional[MemoryTypeName] = None,
            agent_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Count stored memories by type, agent, and importance."""
            return manager.get_memory_stats(_memory_type(memory_type), agent_id)

    def _register_resources(self):
        manager = self.memory_manager

        @self.server.resource("memory://summary", mime_type="application/json")
        def memory_summary() -> str:
            """Overview of all stored memories."""
            return json.dumps(manager.get_memory_stats(), indent=2)

        @self.server.resource("memory://{memory_id}", mime_type="application/json")
        def memory_by_id(memory_id: str) -> str:
            """One memory with its full metadata."""
            memory = manager.get_memory(memory_id)
            if memory is None:
                raise ValueError(f"Memory not found: {memory_id}")
            return json.dumps(memory.to_dict(), indent=2)

    async def run(self, host: str = "localhost", port: int = 8001):
        """Run the MCP server as an HTTP server (not supported)"""
        raise NotImplementedError(
            "HTTP mode not yet supported. Use stdio mode for MCP clients."
        )

    async def run_stdio(self):
        """Run the MCP server in stdio mode (for Claude Desktop and other MCP clients)"""
        await self.server.run_stdio_async()


def create_memory_mcp_server(
    memory_manager: Optional[MemoryManager] = None, **kwargs
) -> MemoryMCPServer:
    return MemoryMCPServer(memory_manager=memory_manager, **kwargs)


def main():
    """CLI entry point for the MCP server"""
    import argparse
    import sys
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Agent Memory OS MCP Server")
    parser.add_argument(
        "--stdio",
        action="store_true",
        help="Run in stdio mode (for Claude Desktop) - this is the default and only mode",
    )
    parser.add_argument(
        "--store-type",
        default="sqlite",
        choices=["sqlite", "pinecone", "postgresql"],
        help="Storage backend type (default: sqlite)",
    )
    parser.add_argument(
        "--db-path",
        default="agent_memory.db",
        help="SQLite database path (default: agent_memory.db)",
    )
    parser.add_argument("--api-key", help="Pinecone API key (for Pinecone store)")
    parser.add_argument(
        "--environment", help="Pinecone environment (for Pinecone store)"
    )
    parser.add_argument(
        "--index-name",
        default="agent-memory-os",
        help="Pinecone index name (default: agent-memory-os)",
    )
    parser.add_argument("--connection-string", help="PostgreSQL connection string")

    args = parser.parse_args()

    try:
        # Initialize memory manager with specified configuration
        memory_kwargs = {"store_type": args.store_type}

        if args.store_type == "sqlite":
            memory_kwargs["db_path"] = args.db_path
        elif args.store_type == "pinecone":
            memory_kwargs["api_key"] = args.api_key
            memory_kwargs["environment"] = args.environment
            memory_kwargs["index_name"] = args.index_name
        elif args.store_type == "postgresql":
            memory_kwargs["connection_string"] = args.connection_string

        # Create MCP server
        mcp_server = create_memory_mcp_server(**memory_kwargs)

        print(
            "🚀 Starting Agent Memory OS MCP Server in stdio mode...", file=sys.stderr
        )
        asyncio.run(mcp_server.run_stdio())

    except KeyboardInterrupt:
        print("\n👋 MCP server stopped", file=sys.stderr)
    except Exception as e:
        print(f"❌ Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
