"""Synthetic, model-free benchmark cases shared by all strategies."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from agent_memory_sdk.events import EventDraft


@dataclass(frozen=True)
class Scenario:
    name: str
    topic: str
    answers: Tuple[str, ...]
    session: Optional[str] = None
    preserve_in_summary: bool = True

    def events(self):
        for number, answer in enumerate(self.answers, 1):
            yield EventDraft(
                event_id=f"{self.name}-{number}",
                event_type="correction" if number > 1 else "observation",
                timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc)
                + timedelta(days=number),
                stream_id=self.name,
                session_id=self.session or f"session-{number}",
                correlation_id=self.name,
                causation_id=f"{self.name}-{number - 1}" if number > 1 else None,
                source="synthetic benchmark",
                payload={"topic": self.topic, "answer": answer, "revision": number},
            )


SCENARIOS = (
    Scenario("long_term_recall", "workshop address", ("24 Willow Street",)),
    Scenario("temporal_reasoning", "maintenance window", ("Tuesday", "Thursday")),
    Scenario("cross_session", "delivery handover", ("locker 31", "locker 16")),
    Scenario("changing_preferences", "beverage preference", ("coffee", "tea")),
    Scenario("conflicting_history", "inventory count", ("14", "16")),
    Scenario("superseded_rule", "refund threshold", ("100 USD", "75 USD")),
    Scenario("multi_step", "exception approval", ("intake", "supervisor", "finance")),
    Scenario("agent_handoff", "handoff status", ("pending", "verified"), "handoff"),
    Scenario("architecture", "database decision", ("SQLite", "PostgreSQL")),
    Scenario(
        "overlooked_detail", "paint batch", ("BX91-872",), preserve_in_summary=False
    ),
)
