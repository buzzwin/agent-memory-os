"""Long-term memory for agents built with LangChain's create_agent."""

from typing import Any, Callable, List, Union

try:
    from langchain.agents.middleware import AgentMiddleware, ModelRequest

    if not hasattr(ModelRequest, "system_prompt"):  # LangChain 1.0
        raise ImportError("ModelRequest has no system_message")
except ImportError as error:
    raise ImportError(
        "MemoryMiddleware needs LangChain 1.1 or later and a matching LangGraph: "
        f"pip install -U langchain langgraph ({error})"
    ) from error
from langchain_core.messages import SystemMessage

from ...memory import MemoryManager
from ..agent_memory import AgentMemory
from ..notes import INSTRUCTIONS


class MemoryMiddleware(AgentMiddleware):
    """
    Give a create_agent agent notes that last across conversations

    Notes related to the user's latest message are added to the system prompt
    for each model call, without being written to the conversation. The agent
    also gets a save_memory and a search_memory tool.

    Example:
        agent = create_agent(
            "openai:gpt-5.5",
            middleware=[MemoryMiddleware(MemoryManager(), agent_id="assistant")],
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
        Initialize the middleware

        Args:
            memory_manager: Where notes are kept
            agent_id: Whose notes to use. Pass a function of the LangChain
                runtime to keep notes apart per user, for example
                ``lambda runtime: runtime.context.user_id``.
            recall_limit: Most notes to add to the prompt. Use 0 to add none
                and leave recall to the search_memory tool.
            instructions: Tells the model when to use its memory tools
        """
        super().__init__()
        self.memory = AgentMemory(
            memory_manager,
            agent_id,
            recall_limit=recall_limit,
            instructions=instructions,
        )
        self.tools = self.memory.tools

    @staticmethod
    def _with_prompt(request, text):
        if not text:
            return request
        blocks: List[Any] = []
        if request.system_message is not None:
            blocks = list(request.system_message.content_blocks)
            text = f"\n\n{text}"
        blocks.append({"type": "text", "text": text})
        return request.override(system_message=SystemMessage(content=blocks))

    def wrap_model_call(self, request, handler):
        """Add memory to the system prompt of one model call"""
        text = self.memory.prompt(request.messages, request.runtime)
        return handler(self._with_prompt(request, text))

    async def awrap_model_call(self, request, handler):
        """Add memory to the system prompt of one async model call"""
        text = await self.memory.aprompt(request.messages, request.runtime)
        return await handler(self._with_prompt(request, text))
