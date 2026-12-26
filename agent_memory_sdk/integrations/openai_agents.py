"""Long-term memory for agents built with the OpenAI Agents SDK."""

import asyncio
import inspect
from typing import Any, Callable, Union

try:
    from agents import RunContextWrapper, function_tool
    from agents.tool_context import ToolContext
except ImportError as error:
    raise ImportError(
        "OpenAIAgentMemory needs the OpenAI Agents SDK: "
        f"pip install -U openai-agents ({error}). If it is installed, check that "
        "your project has no folder or file of its own named agents."
    ) from error

from ..memory import MemoryManager
from .notes import INSTRUCTIONS, AgentNotes


class OpenAIAgentMemory:
    """
    Notes that last across conversations, for OpenAI Agents SDK agents

    This keeps facts an agent chose to save. A session keeps the messages of
    one conversation. They work together.

    Example:
        memory = OpenAIAgentMemory(MemoryManager(), agent_id="assistant")
        agent = Agent(
            name="Assistant",
            instructions=memory.instructions("You are a helpful assistant."),
            tools=memory.tools,
        )
    """

    def __init__(
        self,
        memory_manager: MemoryManager,
        agent_id: Union[str, Callable[[Any], str]],
        *,
        recall_limit: int = 5,
        instructions: str = INSTRUCTIONS,
    ):
        """
        Initialize the memory

        Args:
            memory_manager: Where notes are kept
            agent_id: Whose notes to use. Pass a function of the run context
                to keep notes apart per user, for example
                ``lambda run: run.context.user_id``.
            recall_limit: Most notes to add to the instructions. Use 0 to add
                none and leave recall to the search_memory tool.
            instructions: Tells the model when to use its memory tools
        """
        self.notes = AgentNotes(memory_manager, agent_id, recall_limit, instructions)

        @function_tool
        async def save_memory(run: ToolContext[Any], content: str) -> str:
            """Save a fact to remember in later conversations."""
            return await asyncio.to_thread(self.notes.save, content, run)

        @function_tool
        async def search_memory(run: ToolContext[Any], query: str) -> str:
            """Search notes saved in earlier conversations by their words."""
            return await asyncio.to_thread(self.notes.search, query, run)

        self.tools = [save_memory, search_memory]

    def instructions(self, base: Union[str, Callable[..., Any], None] = None):
        """
        Make instructions that include memory, for ``Agent(instructions=...)``

        Args:
            base: The agent's own instructions, as text or as the function of
                the run context and agent that the SDK accepts

        Returns:
            A function the SDK calls before each model call. Notes are chosen
            by the words of the latest user message.
        """

        async def with_memory(run: RunContextWrapper[Any], agent: Any) -> str:
            text = base(run, agent) if callable(base) else base
            if inspect.isawaitable(text):
                text = await text
            memory = await asyncio.to_thread(
                self.notes.prompt, _question(run.turn_input), run
            )
            return "\n\n".join(part for part in (text, memory) if part)

        return with_memory


def _question(items: Any) -> str:
    """Return the text of the latest user message"""
    for item in reversed(items):
        if isinstance(item, dict) and item.get("role") == "user":
            content = item.get("content") or ""
            if isinstance(content, str):
                return content
            return "\n".join(
                part["text"] for part in content if part.get("type") == "input_text"
            )
    return ""
