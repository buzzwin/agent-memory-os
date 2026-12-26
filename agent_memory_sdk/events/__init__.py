"""Opt-in event journal and historical query API."""

from .aat import AATProfile, AATReport, Principal, export_aat, read_aat, verify_aat
from .audit import COMMON_MASKS, AuditTrail, Mask, PolicyCheck, Run, ToolCall
from .chain import ChainProblem, ChainReport, Checkpoint
from .export import export_journal, verify_export
from .journal import EventConflict, QueryBudgetExceeded, SQLiteEventJournal
from .models import (
    EventCursor,
    EventDraft,
    EventPage,
    EventQuery,
    HistoricalContext,
    RecordedEvent,
)

__all__ = [
    "AATProfile",
    "AATReport",
    "COMMON_MASKS",
    "AuditTrail",
    "ChainProblem",
    "ChainReport",
    "Checkpoint",
    "EventConflict",
    "EventCursor",
    "EventDraft",
    "EventPage",
    "EventQuery",
    "HistoricalContext",
    "Mask",
    "PolicyCheck",
    "Principal",
    "QueryBudgetExceeded",
    "RecordedEvent",
    "Run",
    "SQLiteEventJournal",
    "SigningKey",
    "ToolCall",
    "VerifyKey",
    "export_aat",
    "export_journal",
    "read_aat",
    "verify_aat",
    "verify_export",
]


def __getattr__(name):
    # Signing needs the audit extra, which the rest of the journal does not.
    if name in ("SigningKey", "VerifyKey"):
        from . import signing

        return getattr(signing, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
