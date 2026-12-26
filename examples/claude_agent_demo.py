"""
Long-term memory for a Claude Agent SDK agent, kept apart per user

This calls Claude, so set ANTHROPIC_API_KEY or sign in to Claude Code first.

    pip install "agentic-memory-os[claude-agent-sdk]"
    python examples/claude_agent_demo.py
"""

import asyncio
import os
import sys
import tempfile

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from agent_memory_sdk import ClaudeAgentMemory, MemoryManager


async def ask(manager, user, question):
    memory = ClaudeAgentMemory(manager, agent_id=user)
    options = memory.add_to(
        ClaudeAgentOptions(
            system_prompt="You are a helpful assistant. Answer in one sentence.",
            tools=[],  # no file or shell tools, only memory
            setting_sources=[],
        )
    )
    print(f"\n{user}: {question}")
    async for message in query(prompt=question, options=options):
        if isinstance(message, ResultMessage):
            print(f"  Claude: {message.result}")


async def main():
    with tempfile.TemporaryDirectory() as folder:
        manager = MemoryManager(db_path=os.path.join(folder, "notes.db"))
        await ask(manager, "ana", "I like green tea. Please remember that.")
        await ask(manager, "ana", "Which tea do I like?")
        await ask(manager, "ben", "Which tea do I like?")


if __name__ == "__main__":
    asyncio.run(main())
