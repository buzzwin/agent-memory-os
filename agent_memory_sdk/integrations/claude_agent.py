"""Long-term memory for agents built with the Claude Agent SDK."""

import asyncio
from dataclasses import replace
from typing import Any, Dict, Optional

try:
    from claude_agent_sdk import (
        ClaudeAgentOptions,
        HookMatcher,
        create_sdk_mcp_server,
        tool,
    )
except ImportError as error:
    raise ImportError(
        "ClaudeAgentMemory needs the Claude Agent SDK: "
        f"pip install -U claude-agent-sdk ({error})"
    ) from error

from ..memory import MemoryManager
from .notes import INSTRUCTIONS, AgentNotes

SERVER = "agent_memory"
TOOLS = [f"mcp__{SERVER}__save_memory", f"mcp__{SERVER}__search_memory"]


class ClaudeAgentMemory:
    """
    Notes that last across conversations, for Claude Agent SDK agents

    Notes related to each user message are added beside it, and Claude gets a
    tool to save notes and one to search them.

    Example:
        memory = ClaudeAgentMemory(MemoryManager(), agent_id="ana")
        options = memory.add_to(ClaudeAgentOptions(system_prompt="Be brief."))
        async for message in query(prompt="I like green tea", options=options):
            ...
    """

    def __init__(
        self,
        memory_manager: MemoryManager,
        agent_id: str,
        *,
        recall_limit: int = 5,
        instructions: Optional[str] = None,
    ):
        """
        Initialize the memory

        Args:
            memory_manager: Where notes are kept
            agent_id: Whose notes to use. For notes per user, make one memory
                per user with that user's ID.
            recall_limit: Most notes to add to a message. Use 0 to add none
                and leave recall to the search_memory tool.
            instructions: Tells Claude when to use its memory tools, in place
                of the usual text
        """
        if callable(agent_id):
            raise ValueError(
                "The Claude Agent SDK has no run context, so agent_id must be a string"
            )
        if instructions is None:
            instructions = INSTRUCTIONS
            for name in TOOLS:  # Claude sees the tools under their full names
                instructions = instructions.replace(name.split("__")[-1], name)
        self.notes = AgentNotes(memory_manager, agent_id, recall_limit, instructions)

    def add_to(self, options: Optional[ClaudeAgentOptions] = None):
        """
        Return a copy of the options with memory added

        Args:
            options: The agent's other options, which are kept as they are

        Returns:
            Options for ``query`` or ``ClaudeSDKClient``
        """
        options = options or ClaudeAgentOptions()
        servers = options.mcp_servers or {}
        if not isinstance(servers, dict):
            raise ValueError(
                "Pass mcp_servers as a dictionary, not a file or JSON text, "
                "so that the memory tools can be added to it"
            )
        if SERVER in servers:
            raise ValueError(f"The options already have an {SERVER} MCP server")
        hooks: Dict[Any, Any] = dict(options.hooks or {})
        hooks["UserPromptSubmit"] = [
            *hooks.get("UserPromptSubmit", []),
            HookMatcher(hooks=[self._recall]),
        ]
        return replace(
            options,
            mcp_servers={**servers, SERVER: self._server()},
            allowed_tools=[*options.allowed_tools, *TOOLS],
            hooks=hooks,
        )

    async def _recall(self, data: Any, tool_use_id: Any, context: Any) -> Any:
        """Add the instructions and related notes beside a user message"""
        text = await asyncio.to_thread(self.notes.prompt, data["prompt"], None)
        if not text:
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": text,
            }
        }

    def _server(self) -> Any:
        @tool(
            "save_memory",
            "Save a fact to remember in later conversations.",
            {"content": str},
        )
        async def save_memory(args):
            return _reply(
                await asyncio.to_thread(self.notes.save, args["content"], None)
            )

        @tool(
            "search_memory",
            "Search notes saved in earlier conversations by their words.",
            {"query": str},
        )
        async def search_memory(args):
            return _reply(
                await asyncio.to_thread(self.notes.search, args["query"], None)
            )

        return create_sdk_mcp_server(SERVER, tools=[save_memory, search_memory])


def _reply(text: str) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
