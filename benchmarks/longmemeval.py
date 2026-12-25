"""Adapt a user-provided LongMemEval V1 JSON file to journal experiments."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
from typing import Iterable, Optional, Tuple

from agent_memory_sdk.events import EventDraft


@dataclass(frozen=True)
class LongMemEvalCase:
    question_id: str
    question: str
    answer: str
    events: Tuple[EventDraft, ...]
    answer_session_ids: frozenset

    def session_recall(self, retrieved_session_ids: Iterable[str]) -> Optional[float]:
        if not self.answer_session_ids:
            return None
        return len(self.answer_session_ids.intersection(retrieved_session_ids)) / len(
            self.answer_session_ids
        )


def _timestamp(value):
    # The source timestamps have no offset. Preserve their order in a common timezone.
    value = re.sub(r" \([A-Za-z]{3}\)", "", value)
    return datetime.strptime(value, "%Y/%m/%d %H:%M").replace(tzinfo=timezone.utc)


def iter_cases(path):
    """Load cases with gold answers and labels kept out of the indexed payload."""
    with open(path, encoding="utf-8") as source:
        records = json.load(source)
    types = {"user": "user_message", "assistant": "agent_response"}
    for record in records:
        question_id = record["question_id"]
        sessions = record["haystack_sessions"]
        ids = record["haystack_session_ids"]
        dates = record["haystack_dates"]
        if len(sessions) != len(ids) or len(sessions) != len(dates):
            raise ValueError("history sessions, timestamps, and IDs must align")
        events = []
        for index, (session, session_id, date) in enumerate(zip(sessions, ids, dates)):
            timestamp = _timestamp(date)
            previous = None
            for turn, message in enumerate(session):
                event_id = f"{question_id}:{index}:{turn}"
                events.append(
                    EventDraft(
                        event_id=event_id,
                        event_type=types[message["role"]],
                        timestamp=timestamp,
                        session_id=session_id,
                        stream_id=session_id,
                        causation_id=previous,
                        correlation_id=question_id,
                        payload={"content": message["content"]},
                        source="LongMemEval V1",
                        provenance={
                            "question_id": question_id,
                            "session_id": session_id,
                            "turn": turn,
                        },
                    )
                )
                previous = event_id
        yield LongMemEvalCase(
            question_id=question_id,
            question=record["question"],
            answer=record["answer"],
            events=tuple(events),
            answer_session_ids=frozenset(record["answer_session_ids"]),
        )
