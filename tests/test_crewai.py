"""Run real CrewAI crews on a scripted model, offline."""

import os

import pytest

os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"
os.environ["CREWAI_TRACING_ENABLED"] = "false"
pytest.importorskip("crewai")

from crewai import Agent, BaseLLM, Crew, Task

from agent_memory_sdk import CrewAIMemory, MemoryManager


class ScriptedLLM(BaseLLM):
    def __init__(self, *replies):
        super().__init__(model="scripted")
        self._replies = list(replies)
        self._prompts = []

    @property
    def prompts(self):
        return self._prompts

    def call(self, messages, *args, **kwargs):
        self._prompts.append("\n".join(str(m["content"]) for m in messages))
        return self._replies.pop(0)

    def supports_function_calling(self):
        return False


def act(tool, arguments):
    return f"Thought: use a tool\nAction: {tool}\nAction Input: {arguments}"


def answer(text):
    return f"Thought: I now can give a great answer\nFinal Answer: {text}"


def agent(llm, **options):
    return Agent(role="Host", goal="Help", backstory="Kind", llm=llm, **options)


def crew(llm, question, **options):
    host = agent(llm)
    task = Task(description=question, expected_output="One line", agent=host)
    return Crew(agents=[host], tasks=[task], **options)


@pytest.fixture
def manager(tmp_path):
    return MemoryManager(db_path=str(tmp_path / "notes.db"))


def test_a_crew_remembers_across_runs(manager):
    llm = ScriptedLLM(
        act("save_to_memory", '{"contents": ["Ana likes green tea"]}'),
        answer("ok"),
        act("search_memory", '{"queries": ["tea"]}'),
        answer("green tea"),
        act("search_memory", '{"queries": ["tea"]}'),
        answer("unknown"),
    )
    crew(llm, "I like tea", memory=CrewAIMemory(manager, "ana")).kickoff()
    (note,) = manager.get_all_memories()  # task results are not saved
    assert (note.content, note.agent_id) == ("Ana likes green tea", "ana")

    question = "Which tea do I like?"
    crew(llm, question, memory=CrewAIMemory(manager, "ana")).kickoff()
    assert '"Ana likes green tea"' in llm.prompts[2]  # recalled for the task
    assert llm.prompts[3].count('"Ana likes green tea"') == 2  # and by the tool

    crew(llm, question, memory=CrewAIMemory(manager, "ben")).kickoff()
    assert "Ana likes" not in llm.prompts[4] + llm.prompts[5]


def test_an_agent_can_have_its_own_notes(manager):
    CrewAIMemory(manager, "host").remember("The door code is blue")
    CrewAIMemory(manager, "crew").remember("The door is locked")
    llm = ScriptedLLM(answer("ok"))
    host = agent(llm, memory=CrewAIMemory(manager, "host"))
    task = Task(description="Open the door", expected_output="ok", agent=host)
    shared = CrewAIMemory(manager, "crew")
    Crew(agents=[host], tasks=[task], memory=shared).kickoff()
    assert "blue" in llm.prompts[0] and "locked" not in llm.prompts[0]


def test_copied_crews_share_notes(manager):
    llm = ScriptedLLM(
        act("save_to_memory", '{"contents": ["Tea is at four"]}'),
        answer("ok"),
        answer("four"),
    )
    team = crew(llm, "Say when {what} is", memory=CrewAIMemory(manager, "a"))
    team.kickoff_for_each([{"what": "tea"}, {"what": "the tea"}])
    assert '"Tea is at four"' in llm.prompts[2]


def test_read_only_memory_saves_nothing(manager):
    CrewAIMemory(manager, "a").remember("Tea is at four")
    memory = CrewAIMemory(manager, "a", read_only=True)
    assert memory.remember("Tea is at five") is None
    assert [m.record.content for m in memory.recall("tea")] == ["Tea is at four"]


def test_unsupported_requests_are_refused(manager):
    with pytest.raises(ValueError, match="string"):
        CrewAIMemory(manager, lambda run: "ana")
    with pytest.raises(ValueError):
        CrewAIMemory(manager, "")
    memory = CrewAIMemory(manager, "a")
    memory.remember("Tea is at four")
    with pytest.raises(ValueError, match="scope"):
        memory.recall("tea", scope="/private")
    with pytest.raises(ValueError, match="private"):
        memory.remember("A secret", private=True)
    with pytest.raises(AttributeError, match="memory_manager"):
        memory.reset()
    assert len(manager.get_all_memories()) == 1
    assert memory.memory_manager is manager


def test_a_failed_save_is_reported(manager, monkeypatch):
    monkeypatch.setattr(manager, "get_memory", lambda note_id: None)
    with pytest.raises(RuntimeError, match="could not be saved"):
        CrewAIMemory(manager, "a").remember("Tea is at four")
