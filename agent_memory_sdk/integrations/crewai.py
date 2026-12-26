"""Long-term memory for CrewAI agents and crews."""

from typing import Any, Dict, List, Optional

try:
    from crewai.memory.types import MemoryMatch, MemoryRecord
    from crewai.memory.unified_memory import Memory

    if "read_only" not in getattr(Memory, "model_fields", {}):  # saves would fail
        raise ImportError("Memory has no read_only")
except ImportError as error:
    raise ImportError(
        f"CrewAIMemory needs CrewAI 1.12.2 or later: pip install -U crewai ({error})"
    ) from error
from pydantic import PrivateAttr

from ..memory import MemoryManager
from ..models import MemoryEntry
from .notes import AgentNotes, format_notes


class _NoStorage:
    """Stands in for CrewAI's vector store, which these notes do not use"""

    def __getattr__(self, name):
        raise AttributeError(
            f"CrewAIMemory only saves and recalls notes, so it has no {name}. "
            "Use its memory_manager for anything else."
        )


class _NoteMatch(MemoryMatch):
    def format(self) -> str:
        """Write the note on one line, quoted so it cannot look like a prompt"""
        note = MemoryEntry(
            content=self.record.content, timestamp=self.record.created_at
        )
        return format_notes([note])


class CrewAIMemory(Memory):
    """
    Notes that last across runs, for the ``memory`` setting of CrewAI

    CrewAI recalls related notes for each task and gives its agents tools to
    search and save notes. Nothing else is saved, and no embedding model or
    extra model call is needed.

    Example:
        memory = CrewAIMemory(MemoryManager(), agent_id="research")
        crew = Crew(agents=[...], tasks=[...], memory=memory)
    """

    _notes: AgentNotes = PrivateAttr()

    def __init__(
        self,
        memory_manager: MemoryManager,
        agent_id: str,
        *,
        read_only: bool = False,
    ):
        """
        Initialize the memory

        Args:
            memory_manager: Where notes are kept
            agent_id: Whose notes to use. On a crew, its agents share them.
                Set memory on an agent to give it notes of its own. For notes
                per user, build the crew with that user's ID.
            read_only: Recall notes but never save any
        """
        if callable(agent_id):
            raise ValueError("CrewAI has no run context, so agent_id must be a string")
        notes = AgentNotes(memory_manager, agent_id)
        super().__init__(storage=_NoStorage(), read_only=read_only)
        self._notes = notes

    def __deepcopy__(self, memo: Optional[Dict[int, Any]] = None) -> "CrewAIMemory":
        """Share the notes when CrewAI copies a crew, as kickoff_for_each does"""
        return self

    @property
    def memory_manager(self) -> MemoryManager:
        """Where notes are kept"""
        return self._notes.memory_manager

    def extract_memories(self, content: str) -> List[str]:
        """Find nothing to save in task results. Agents choose what to save."""
        return []

    def remember(  # type: ignore[override]
        self, content: str, scope: Optional[str] = None, **options: Any
    ) -> Optional[MemoryRecord]:
        """Save one note"""
        records = self.remember_many([content], scope, **options)
        return records[0] if records else None

    def remember_many(  # type: ignore[override]
        self,
        contents: List[str],
        scope: Optional[str] = None,
        *,
        metadata: Optional[Dict[str, Any]] = None,
        agent_role: Optional[str] = None,
        **options: Any,
    ) -> List[MemoryRecord]:
        """Save notes, before returning"""
        _reject(scope=scope, private=options.get("private"))
        if self.read_only:
            return []
        details = dict(metadata or {})
        if agent_role:
            details["agent_role"] = agent_role
        records = []
        for content in contents:
            note = self._notes.add(content, metadata=details)
            if note is None:
                raise RuntimeError("The note could not be saved.")
            records.append(_record(note))
        return records

    def recall(  # type: ignore[override]
        self,
        query: str,
        scope: Optional[str] = None,
        *,
        limit: int = 10,
        **options: Any,
    ) -> List[MemoryMatch]:
        """Return the notes that share words with the query, best match first"""
        _reject(scope=scope, categories=options.get("categories"))
        notes = self._notes.find(query, limit=limit)
        # Search ranks notes without a score, so give each a score by its place.
        return [
            _NoteMatch(record=_record(note), score=1 / place)
            for place, note in enumerate(notes, 1)
        ]


def _reject(**options: Any) -> None:
    """Refuse limits on who sees a note, rather than ignore them"""
    for name, value in options.items():
        if value:
            raise ValueError(
                f"CrewAIMemory does not support {name}. "
                "Use another agent_id to keep notes apart."
            )


def _record(note: MemoryEntry) -> MemoryRecord:
    return MemoryRecord(
        id=note.id,
        content=note.content,
        metadata=note.metadata,
        created_at=note.timestamp,
        last_accessed=note.timestamp,
    )
