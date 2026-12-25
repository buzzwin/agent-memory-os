"""Run with python -m examples.event_journal_demo from the repository root."""

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_memory_sdk.events import EventDraft, EventQuery, SQLiteEventJournal


def main():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "events.sqlite"
        scope = {"tenant_id": "demo", "agent_id": "assistant"}
        journal = SQLiteEventJournal(path, **scope)
        event = journal.append_event(
            EventDraft(
                event_id="preference-1",
                event_type="user_message",
                timestamp=datetime.now(timezone.utc),
                session_id="morning",
                stream_id="preferences",
                payload={"message": "Please schedule meetings after lunch."},
                source="example",
                provenance={"message_id": "msg-1"},
            )
        )
        reopened = SQLiteEventJournal(path, **scope)
        assert reopened.get_event(event.event_id) == event
        print(
            reopened.reconstruct_context(EventQuery(text="meetings")).model_dump_json(
                indent=2
            )
        )


if __name__ == "__main__":
    main()
