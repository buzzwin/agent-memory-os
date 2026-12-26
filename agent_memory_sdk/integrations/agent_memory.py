"""Long-term memory for LangGraph graphs, also used by MemoryMiddleware."""

import asyncio
from typing import Any, Callable, Sequence, Union

try:
    from langgraph.prebuilt import ToolRuntime
except ImportError as error:
    raise ImportError(
        "This needs LangGraph 1.0.2 or later: "
        f"pip install -U langgraph langgraph-prebuilt ({error})"
    ) from error
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

from ..memory import MemoryManager
from .notes import INSTRUCTIONS, AgentNotes


class AgentMemory:
    """
    Notes that last across conversations, for any LangGraph graph

    Give ``tools`` to the model and to a ToolNode, and put ``prompt(...)`` in
    the system message. For LangChain's create_agent, use MemoryMiddleware.

    Example:
        memory = AgentMemory(MemoryManager(), agent_id="assistant")
        model = model.bind_tools(memory.tools)

        def chat(state: MessagesState, runtime: Runtime):
            system = SystemMessage(memory.prompt(state["messages"], runtime))
            return {"messages": [model.invoke([system, *state["messages"]])]}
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
            agent_id: Whose notes to use. Pass a function of the runtime to
                keep notes apart per user, for example
                ``lambda runtime: runtime.context.user_id``.
            recall_limit: Most notes to add to the prompt. Use 0 to add none
                and leave recall to the search_memory tool.
            instructions: Tells the model when to use its memory tools
        """
        self.notes = AgentNotes(memory_manager, agent_id, recall_limit, instructions)

        @tool
        def save_memory(content: str, runtime: ToolRuntime) -> str:
            """Save a fact to remember in later conversations."""
            thread = runtime.config.get("configurable", {}).get("thread_id")
            return self.notes.save(content, runtime, thread)

        @tool
        def search_memory(query: str, runtime: ToolRuntime) -> str:
            """Search notes saved in earlier conversations by their words."""
            return self.notes.search(query, runtime)

        self.tools = [save_memory, search_memory]

    def prompt(self, messages: Sequence[Any], runtime: Any = None) -> str:
        """
        Write the system prompt text for one model call

        Args:
            messages: The conversation. Notes are chosen by the words of its
                latest user message.
            runtime: The LangGraph runtime, passed to agent_id when that is a
                function

        Returns:
            The instructions, followed by any related notes
        """
        question = next(
            (m.text for m in reversed(messages) if isinstance(m, HumanMessage)), ""
        )
        return self.notes.prompt(question, runtime)

    async def aprompt(self, messages: Sequence[Any], runtime: Any = None) -> str:
        """Write the prompt without blocking the event loop"""
        return await asyncio.to_thread(self.prompt, messages, runtime)
