"""A hash chain over journal events, and the check that it is unbroken.

Each entry covers one change to the journal: an event that was added, or the
content of an event that was removed. An entry holds the hash of the entry
before it, so changing, removing or reordering a record breaks every later link.

Entries hold a salted hash of the event, never its content. Removing an event
deletes the content and the salt together, so the chain stays complete and the
hash left behind cannot be matched against guesses.
"""

import hashlib
import json
import secrets
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .models import json_bytes

ENTRY_VERSION = 1
GENESIS = "0" * 64

CHAIN_SCHEMA = (
    """CREATE TABLE journal_salts (
        row_id INTEGER PRIMARY KEY REFERENCES journal_content(row_id) ON DELETE CASCADE,
        salt TEXT NOT NULL
    )""",
    """CREATE TABLE journal_chain (
        tenant_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        number INTEGER NOT NULL,
        row_id INTEGER NOT NULL REFERENCES journal_events(row_id),
        kind TEXT NOT NULL,
        entry TEXT NOT NULL,
        hash TEXT NOT NULL,
        signature TEXT,
        PRIMARY KEY (tenant_id, agent_id, number),
        UNIQUE (row_id, kind)
    )""",
)
SQLITE_CHAIN_TRIGGERS = (
    """CREATE TRIGGER journal_chain_no_update BEFORE UPDATE ON journal_chain
       BEGIN SELECT RAISE(ABORT, 'journal chain entries are immutable'); END""",
    """CREATE TRIGGER journal_chain_no_delete BEFORE DELETE ON journal_chain
       BEGIN SELECT RAISE(ABORT, 'journal chain entries are immutable'); END""",
    """CREATE TRIGGER journal_salt_no_update BEFORE UPDATE ON journal_salts
       BEGIN SELECT RAISE(ABORT, 'journal salts are immutable'); END""",
    """CREATE TRIGGER journal_salt_governed_delete BEFORE DELETE ON journal_salts
       WHEN NOT EXISTS (SELECT 1 FROM journal_redactions WHERE row_id = OLD.row_id)
       BEGIN SELECT RAISE(ABORT, 'journal deletion requires an audit record'); END""",
)


def new_salt() -> str:
    return secrets.token_hex(16)


def content_hash(salt: str, body: str) -> str:
    return hashlib.sha256(f"{salt}\n{body}".encode("utf-8")).hexdigest()


def entry_hash(entry: str) -> str:
    return hashlib.sha256(entry.encode("utf-8")).hexdigest()


def seal(fields: Dict[str, Any], number: int, previous: str, signer=None):
    """Return the text, hash and signature of the next entry in the chain."""
    entry = json_bytes(
        {
            **fields,
            "version": ENTRY_VERSION,
            "number": number,
            "previous_hash": previous,
            "key_id": signer.key_id if signer is not None else None,
        }
    ).decode("utf-8")
    signature = signer.sign(entry.encode("utf-8")) if signer is not None else None
    return entry, entry_hash(entry), signature


@dataclass(frozen=True)
class Checkpoint:
    """The last entry at some moment. Keep it somewhere the journal cannot reach."""

    number: int
    hash: str

    def __str__(self):
        return f"{self.number}:{self.hash}"

    @classmethod
    def parse(cls, text: str) -> "Checkpoint":
        number, _, digest = text.partition(":")
        if not number.isdigit() or len(digest) != 64:
            raise ValueError("a checkpoint looks like 42:<64 character hash>")
        return cls(int(number), digest)


@dataclass(frozen=True)
class ChainRecord:
    """One chain entry, with the event it covers unless its content was removed."""

    entry: str
    hash: str
    signature: Optional[str] = None
    salt: Optional[str] = None
    body: Optional[str] = None


@dataclass(frozen=True)
class ChainProblem:
    number: int
    message: str


@dataclass
class ChainReport:
    """What a check found. `intact` alone does not say who wrote the records."""

    entries: int = 0
    events: int = 0
    removed: int = 0
    unchained: int = 0
    signed: int = 0
    signatures_checked: bool = False
    checkpoint_checked: bool = False
    key_ids: List[str] = field(default_factory=list)
    head: Optional[Checkpoint] = None
    problems: List[ChainProblem] = field(default_factory=list)
    warnings: List[ChainProblem] = field(default_factory=list)

    @property
    def intact(self) -> bool:
        return self.entries > 0 and not self.problems

    @property
    def verdict(self) -> str:
        """broken, empty, intact, or signed when every signature was also checked."""
        if self.problems:
            return "broken"
        if not self.entries:
            return "empty"
        return "signed" if self.signatures_checked else "intact"

    def as_dict(self) -> Dict[str, Any]:
        return {"verdict": self.verdict, **asdict(self)}


def parse_entry(record: ChainRecord) -> Dict[str, Any]:
    entry = json.loads(record.entry)
    if not isinstance(entry, dict):
        raise ValueError("a chain entry must be an object")
    return entry


def verify_records(
    records: Iterable[ChainRecord],
    *,
    scope: Optional[Tuple[str, str]] = None,
    trusted_keys: Optional[Sequence[Any]] = None,
    checkpoint: Optional[Checkpoint] = None,
    unchained: int = 0,
) -> ChainReport:
    """Check a whole chain, in order from its first entry.

    Without trusted_keys this finds edits, gaps and reordering, but someone who
    can rewrite every record could rebuild the chain. trusted_keys rules that
    out. A checkpoint also shows whether the newest records were cut off.
    """
    report = ChainReport(unchained=unchained)
    report.signatures_checked = trusted_keys is not None
    report.checkpoint_checked = checkpoint is not None
    keys = {key.key_id: key for key in trusted_keys or ()}
    previous, last_time = GENESIS, ""
    positions: Dict[Any, int] = {}
    missing: Dict[Any, int] = {}
    checkpoint_seen = False

    def problem(message, at=None):
        report.problems.append(ChainProblem(at or number, message))

    number = 0
    for number, record in enumerate(records, 1):
        report.entries += 1
        actual = entry_hash(record.entry)
        if actual != record.hash:
            problem("The entry was changed after it was written.")
        try:
            entry = parse_entry(record)
        except ValueError:
            problem("The entry cannot be read.")
            previous = actual
            continue
        if entry.get("version") != ENTRY_VERSION:
            problem("The entry uses a version this check does not know.")
        if entry.get("number") != number:
            problem(f"Expected entry {number}, found {entry.get('number')}.")
        if entry.get("previous_hash") != previous:
            problem("The entry does not follow the one before it.")
        previous = actual
        if scope and (entry.get("tenant_id"), entry.get("agent_id")) != tuple(scope):
            problem("The entry belongs to another tenant or agent.")

        if record.signature:
            report.signed += 1
            key_id = str(entry.get("key_id"))
            if key_id not in report.key_ids:
                report.key_ids.append(key_id)
        if trusted_keys is not None:
            key = keys.get(entry.get("key_id"))
            if not record.signature:
                problem("The entry is not signed.")
            elif key is None:
                problem(f"Signed with a key you did not list: {entry.get('key_id')}.")
            elif not key.verify(record.entry.encode("utf-8"), record.signature):
                problem("The signature does not match the entry.")

        written = str(entry.get("recorded_at") or "")
        if written < last_time:
            report.warnings.append(
                ChainProblem(number, "The clock went back since the entry before.")
            )
        last_time = max(last_time, written)

        event_key = entry.get("position")
        if entry.get("kind") == "event":
            report.events += 1
            if event_key in positions:
                problem("The same event appears twice.")
            positions[event_key] = number
            if record.body is None:
                missing[event_key] = number
            else:
                _check_content(entry, record, problem)
        elif entry.get("kind") == "removal":
            report.removed += 1
            # An event recorded before the chain began can still be removed.
            missing.pop(event_key, None)
        else:
            problem("The entry has an unknown kind.")
        if checkpoint is not None and number == checkpoint.number:
            checkpoint_seen = True
            if actual != checkpoint.hash:
                problem("The entry does not match your checkpoint.")

    for at in missing.values():
        problem("The event is missing, with no record of its removal.", at)
    if checkpoint is not None and not checkpoint_seen:
        problem(
            f"The records stop at entry {number}, before your checkpoint at "
            f"entry {checkpoint.number}.",
            number,
        )
    if number:
        report.head = Checkpoint(number, previous)
    return report


def _check_content(entry, record, problem):
    if content_hash(record.salt or "", record.body) != entry.get("content_hash"):
        problem("The event was changed after it was written.")
        return
    body = json.loads(record.body)
    if any(body.get(name) != entry.get(name) for name in ("event_id", "stream_id")):
        problem("The event does not match its entry.")
