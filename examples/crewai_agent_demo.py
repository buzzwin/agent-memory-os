"""
Long-term memory for a CrewAI crew, kept apart per user

Runs offline: a scripted model stands in for a real one. To use a real one,
pass llm="provider/model" to the agent and set that provider's API key.

    pip install "agentic-memory-os[crewai]"
    python examples/crewai_agent_demo.py
"""

import os
import sys
import tempfile

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")

from crewai import Agent, BaseLLM, Crew, Task

from agent_memory_sdk import CrewAIMemory, MemoryManager


class ScriptedLLM(BaseLLM):
    """Saves a note first, then answers from the notes in its prompt"""

    def call(self, messages, *args, **kwargs):
        prompt = "\n".join(str(message["content"]) for message in messages)
        if "I like green tea" in prompt and "Saved to memory" not in prompt:
            return (
                "Thought: worth remembering\nAction: save_to_memory\n"
                'Action Input: {"contents": ["Likes green tea"]}'
            )
        reply = "Green tea." if "Likes green tea" in prompt else "I don't know yet."
        return f"Thought: I now can give a great answer\nFinal Answer: {reply}"

    def supports_function_calling(self):
        return False


def ask(manager, user, question):
    host = Agent(
        role="Host",
        goal="Look after guests",
        backstory="You remember what guests like.",
        llm=ScriptedLLM(model="scripted"),
    )
    task = Task(description=question, expected_output="One line", agent=host)
    memory = CrewAIMemory(manager, agent_id=user)
    result = Crew(agents=[host], tasks=[task], memory=memory).kickoff()
    print(f"{user}: {question}\n  crew: {result.raw}")


def main():
    with tempfile.TemporaryDirectory() as folder:
        manager = MemoryManager(db_path=os.path.join(folder, "notes.db"))
        ask(manager, "ana", "I like green tea")
        ask(manager, "ana", "Which tea do I like?")
        ask(manager, "ben", "Which tea do I like?")


if __name__ == "__main__":
    main()
