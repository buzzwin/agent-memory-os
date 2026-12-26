"""Agent Audit Trail records, following draft-sharif-agent-audit-trail-09.

https://datatracker.ietf.org/doc/html/draft-sharif-agent-audit-trail-09

The draft allows hashes of what an agent saw and did, never the content. So these
records are a second chain beside the journal, which keeps the content. A record
has the ID of the event it describes, when that ID is a version 4 UUID.
"""

import base64
import hashlib
import json
import re
import secrets
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union
from uuid import UUID, uuid4

from .chain import ChainProblem, Checkpoint
from .jcs import canonical
from .models import EventDraft

REVISION = "draft-sharif-agent-audit-trail-09"

# Rows change only when their event is removed, to become a tombstone.
AAT_SCHEMA = (
    """CREATE TABLE journal_aat (
        tenant_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        session_id TEXT NOT NULL,
        generation INTEGER NOT NULL,
        number INTEGER NOT NULL,
        aat_session_id TEXT NOT NULL,
        row_id INTEGER UNIQUE REFERENCES journal_events(row_id),
        record TEXT NOT NULL,
        hash TEXT NOT NULL,
        closed INTEGER NOT NULL,
        PRIMARY KEY (tenant_id, agent_id, session_id, generation, number)
    )""",
)
SQLITE_AAT_TRIGGERS = (
    """CREATE TRIGGER journal_aat_governed_update BEFORE UPDATE ON journal_aat
       WHEN OLD.row_id IS NULL OR NOT EXISTS
           (SELECT 1 FROM journal_redactions WHERE row_id = OLD.row_id)
       BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END""",
    """CREATE TRIGGER journal_aat_no_delete BEFORE DELETE ON journal_aat
       BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END""",
)

_URI = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:[^\s<>\"{}|\\^`]+")
_SEMVER = re.compile(
    r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?"
)
_RFC3339 = re.compile(r"\d{4}-\d\d-\d\d[Tt]\d\d:\d\d:\d\d(\.\d+)?([Zz]|[+-]\d\d:\d\d)")
_CODE = re.compile(r"[A-Za-z][\w.:/-]{0,99}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_PRINCIPALS = ("human", "organization", "service", "agent")
_OUTCOMES = ("success", "failure", "timeout", "denied", "escalated")
_PHASES = ("pre_execution", "post_execution", "concurrent")
_LEVELS = ("L0", "L1", "L2", "L3", "L4")
_ALGORITHMS = ("ES256", "ML-DSA-65", "Ed25519")
_EVENTS = (
    "session_start",
    "session_end",
    "pause",
    "resume",
    "configuration_change",
    "key_rotation",
    "trust_level_change",
    "heartbeat",
    "record_deleted",
)
_CATEGORIES = (
    "transport",
    "authentication",
    "authorization",
    "validation",
    "timeout",
    "internal",
    "external",
)
# What section 7 requires in action_detail.
_DETAILS: Dict[str, Dict[str, Any]] = {
    "tool_call": {"tool_name": str, "parameters_hash": "hash"},
    "tool_response": {
        "tool_name": str,
        "response_hash": "hash",
        "parent_call_id": str,
    },
    "decision": {"decision_type": str},
    "delegation": {
        "delegate_agent_id": str,
        "delegate_trust_level": _LEVELS,
        "task_description_hash": "hash",
    },
    "escalation": {"escalation_reason": str, "escalation_target": str},
    "error": {
        "error_code": str,
        "error_message": str,
        "error_category": _CATEGORIES,
        "recoverable": bool,
    },
    "lifecycle": {"event": _EVENTS},
}
_MAX_RECORD = 256 * 1024
_LARGE_RECORD = 64 * 1024


@dataclass(frozen=True)
class Principal:
    """Who the agent acts for. Use a role or pseudonym for a person."""

    type: str
    id: str
    authority_ref: Optional[str] = None

    def __post_init__(self):
        if self.type not in _PRINCIPALS:
            raise ValueError(f"a principal type is one of {', '.join(_PRINCIPALS)}")
        _require_uri(self.id, "a principal id")

    def as_dict(self):
        return {
            "principal_type": self.type,
            "principal_id": self.id,
            "authority_ref": self.authority_ref,
        }


@dataclass(frozen=True)
class AATProfile:
    """What the draft needs to know about an agent that its events do not say.

    Pass it to a journal as ``aat=``. ``principal`` can be a function that takes
    an event, for an agent that acts for different people.

    Tools count as consequential unless named in ``safe_tools``. The draft wants
    those recorded by a separate process at trust level L2. This library records
    from inside the agent, so it marks them as downgraded.
    """

    agent_uri: str
    agent_version: str
    principal: Union[Principal, Callable[[EventDraft], Principal]]
    trust_level: Optional[str] = None
    safe_tools: Tuple[str, ...] = ()

    def __post_init__(self):
        _require_uri(self.agent_uri, "agent_uri")
        if not _SEMVER.fullmatch(self.agent_version):
            raise ValueError("agent_version is a semantic version, such as 1.4.0")
        if self.trust_level not in (None, "L0", "L1"):
            raise ValueError(
                "trust_level is L0 or L1. The draft wants a separate recording "
                "process for higher levels, and this library runs inside the agent"
            )
        if isinstance(self.safe_tools, str):
            raise ValueError("safe_tools is a list of names")


def _require_uri(value, name):
    if not isinstance(value, str) or not _URI.fullmatch(value):
        raise ValueError(f"{name} is a URI, such as urn:agent:support.example")


def digest(value) -> str:
    """The SHA-256 of a value's canonical JSON, as used in these records."""
    return hashlib.sha256(canonical(_exact(value))).hexdigest()


def _exact(value):
    # Canonical JSON rounds large integers. Keep different ones different.
    if isinstance(value, dict):
        return {name: _exact(item) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_exact(item) for item in value]
    if type(value) is int and abs(value) > 2**53:
        return str(value)
    return value


def record_hash(record) -> str:
    chained = {name: item for name, item in record.items() if name != "batch"}
    return hashlib.sha256(canonical(chained)).hexdigest()


def signed_digest(record) -> bytes:
    left_out = ("signature", "signature_classical", "batch")
    message = {name: item for name, item in record.items() if name not in left_out}
    return hashlib.sha256(canonical(message)).digest()


def _seal(record, signer) -> Tuple[str, str]:
    """Sign a record. Return its text and its hash."""
    if signer is not None:
        record["sig_alg"] = "Ed25519"
        record["signer_kid"] = signer.verify_key.thumbprint
        signature = bytes.fromhex(signer.sign(signed_digest(record)))
        record["signature"] = base64.urlsafe_b64encode(signature).decode().rstrip("=")
    return canonical(record).decode("utf-8"), record_hash(record)


def _is_uuid4(value) -> bool:
    try:
        return str(UUID(value)) == value.lower() and UUID(value).version == 4
    except (ValueError, AttributeError, TypeError):
        return False


def _stamp(moment: datetime) -> str:
    text = moment.astimezone(timezone.utc).isoformat(timespec="microseconds")
    return text.replace("+00:00", "Z")


def _moment(text) -> datetime:
    if not _RFC3339.fullmatch(text):
        raise ValueError("not an RFC 3339 timestamp")
    moment = datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", _micros(text)))
    return moment


def _micros(text):
    # Python 3.10 and earlier read only three or six decimals.
    return re.sub(
        r"\.(\d+)", lambda match: "." + match.group(1)[:6].ljust(6, "0"), text
    )


class AATWriter:
    """Adds records to the journal's own transaction, so neither can be missing."""

    def __init__(self, scope, profile: Optional[AATProfile], signer):
        self._scope = scope
        self._profile = profile
        self._signer = signer
        if profile is not None and profile.trust_level == "L1" and signer is None:
            raise ValueError("trust level L1 needs a signer")

    def add(self, connection, row_id, event: EventDraft) -> None:
        last = self._last(connection, event.session_id)
        if self._profile is None:
            if last is not None and not last["closed"]:
                raise ValueError(
                    "this session has Agent Audit Trail records, so open the "
                    "journal with aat= to add to it"
                )
            return
        principal = self._profile.principal
        if callable(principal):
            principal = principal(event)
        if last is None or last["closed"]:
            last = self._open(connection, event, principal, last)
        cause = self._cause(connection, event, last)
        fields = _describe(event, cause)
        if (
            fields["action_type"] == "tool_call"
            and fields["action_detail"]["tool_name"] not in self._profile.safe_tools
        ):
            fields["trust_assignment"] = {
                "classifier_id": self._profile.agent_uri,
                "policy_version": "1",
                "policy_digest": digest(
                    {"safe_tools": sorted(self._profile.safe_tools)}
                ),
                "downgraded": True,
            }
        self._chain(connection, last, principal, event, fields, row_id=row_id)

    def _open(self, connection, event, principal, last):
        first = {
            "session_id": event.session_id,
            "generation": last["generation"] + 1 if last else 1,
            "number": -1,
            "aat_session_id": str(uuid4()),
            "record": None,
            "hash": None,
        }
        fields = {
            "record_id": str(uuid4()),
            "action_type": "lifecycle",
            "action_detail": {
                "event": "session_start",
                "new_state": "active",
                "trigger": "first_event",
                "recording_mode": "self",
                "clock_source": "system",
                "format": REVISION,
            },
            "outcome": "success",
            "record_phase": "concurrent",
        }
        return self._chain(connection, first, principal, event, fields)

    def close(self, connection, session_id) -> bool:
        last = self._last(connection, session_id)
        if last is None or last["closed"]:
            return False
        if self._profile is None:
            raise ValueError("open the journal with aat= to close a session")
        rows = self._rows(connection, session_id, last["generation"])
        hashes = b"".join(bytes.fromhex(row["hash"]) for row in rows)
        started = _moment(json.loads(rows[0]["record"])["timestamp"])
        now = max(
            datetime.now(timezone.utc),
            _moment(json.loads(last["record"])["timestamp"]),
        )
        principal = json.loads(last["record"])["principal"]
        fields = {
            "record_id": str(uuid4()),
            "action_type": "lifecycle",
            "action_detail": {
                "event": "session_end",
                "previous_state": "active",
                "new_state": "closed",
                "session_hash": hashlib.sha256(hashes).hexdigest(),
                "record_count": len(rows) + 1,
                "duration_ms": round((now - started).total_seconds() * 1000),
            },
            "outcome": "success",
            "record_phase": "post_execution",
        }
        self._chain(connection, last, principal, now, fields, closed=1)
        return True

    def erase(self, connection, row_id, *, reason, removed_at) -> None:
        """Turn a removed event's record into a tombstone."""
        row = connection.execute(
            "SELECT record, hash FROM journal_aat WHERE row_id = ?", (row_id,)
        ).fetchone()
        if row is None:
            return
        old = json.loads(row["record"])
        if "signature" in old and self._signer is None:
            raise ValueError(
                "this event has a signed Agent Audit Trail record, so open the "
                "journal with a signer to remove it"
            )
        kept = (
            "record_id",
            "timestamp",
            "agent_id",
            "principal",
            "agent_version",
            "session_id",
            "trust_level",
            "parent_record_id",
            "prev_hash",
            "record_phase",
            "sequence_number",
            "nonce",
        )
        record = {
            **{name: old[name] for name in kept},
            "action_type": "lifecycle",
            "action_detail": {
                "event": "record_deleted",
                "deletion_reason": reason,
                "deleted_at": removed_at,
                "original_action_type": old["action_type"],
            },
            "outcome": "success",
            "tombstone_hash": row["hash"],
        }
        text, _ = _seal(record, self._signer)
        # The hash stays the one of the original, which the next record names.
        connection.execute(
            "UPDATE journal_aat SET record = ? WHERE row_id = ?", (text, row_id)
        )

    def sessions(self, connection, session_id=None):
        query = """SELECT session_id, generation, aat_session_id, count(*) AS records,
                          max(closed) AS closed FROM journal_aat
                   WHERE tenant_id = ? AND agent_id = ?"""
        parameters = [*self._scope]
        if session_id is not None:
            query += " AND session_id = ?"
            parameters.append(session_id)
        query += """ GROUP BY session_id, generation, aat_session_id
                     ORDER BY session_id, generation"""
        return connection.execute(query, parameters).fetchall()

    def _rows(self, connection, session_id, generation):
        return connection.execute(
            """SELECT record, hash FROM journal_aat WHERE tenant_id = ? AND agent_id = ?
               AND session_id = ? AND generation = ? ORDER BY number""",
            (*self._scope, session_id, generation),
        ).fetchall()

    def _last(self, connection, session_id):
        return connection.execute(
            """SELECT * FROM journal_aat WHERE tenant_id = ? AND agent_id = ?
               AND session_id = ? ORDER BY generation DESC, number DESC LIMIT 1""",
            (*self._scope, session_id),
        ).fetchone()

    def _cause(self, connection, event, last):
        """The record of the event's cause, if it is in the same chain."""
        if event.causation_id is None:
            return None
        row = connection.execute(
            """SELECT a.record FROM journal_aat AS a
               JOIN journal_events AS e ON e.row_id = a.row_id
               WHERE e.tenant_id = ? AND e.agent_id = ? AND e.event_id = ?
               AND a.aat_session_id = ?""",
            (*self._scope, event.causation_id, last["aat_session_id"]),
        ).fetchone()
        return json.loads(row["record"]) if row else None

    def _chain(self, connection, last, principal, source, fields, **row):
        moment = source if isinstance(source, datetime) else source.timestamp
        parent = json.loads(last["record"]) if last["record"] else None
        if parent and moment < _moment(parent["timestamp"]):
            # Records may not go back in time. Say when it really happened.
            fields["action_detail"]["event_timestamp"] = _stamp(moment)
            moment = _moment(parent["timestamp"])
        number = last["number"] + 1
        profile = self._profile
        record = {
            **fields,
            "timestamp": _stamp(moment),
            "agent_id": profile.agent_uri,
            "agent_version": profile.agent_version,
            "principal": (
                principal if isinstance(principal, dict) else principal.as_dict()
            ),
            "session_id": last["aat_session_id"],
            "trust_level": profile.trust_level or ("L1" if self._signer else "L0"),
            "parent_record_id": parent["record_id"] if parent else None,
            "prev_hash": last["hash"],
            "sequence_number": number,
            "nonce": secrets.token_hex(16),
        }
        text, hashed = _seal(record, self._signer)
        added = {
            "session_id": last["session_id"],
            "generation": last["generation"],
            "number": number,
            "aat_session_id": last["aat_session_id"],
            "row_id": row.get("row_id"),
            "record": text,
            "hash": hashed,
            "closed": row.get("closed", 0),
        }
        connection.execute(
            f"""INSERT INTO journal_aat (tenant_id, agent_id, {', '.join(added)})
                VALUES ({', '.join('?' * (len(added) + 2))})""",
            (*self._scope, *added.values()),
        )
        return added


def _describe(event: EventDraft, cause) -> Dict[str, Any]:
    """Say what an event was in the draft's words, with hashes for content."""
    payload = event.payload
    kind = event.event_type
    detail: Dict[str, Any] = {"event_type": kind}
    record: Dict[str, Any] = {
        "record_id": event.event_id if _is_uuid4(event.event_id) else str(uuid4()),
        "action_type": "decision",
        "action_detail": detail,
        "outcome": "success",
        "record_phase": "post_execution",
    }
    if isinstance(payload.get("model"), str):
        record["model_id"] = payload["model"]
    duration = payload.get("duration_ms")
    if isinstance(duration, (int, float)) and not isinstance(duration, bool):
        record["latency_ms"] = duration
    caused_by = cause["action_type"] if cause else None

    if kind == "observation":
        # A model is about to be asked, which the draft calls a decision.
        detail["decision_type"] = "generate"
        record["record_phase"] = "pre_execution"
        record["input_hash"] = digest(payload.get("input", payload))
    elif kind == "agent_response":
        detail["decision_type"] = "generate"
        shown = {name: payload.get(name) for name in ("output", "tool_calls")}
        record["output_hash"] = digest(shown)
        if caused_by == "decision" and cause["record_phase"] == "pre_execution":
            detail["authorization_record_id"] = cause["record_id"]
    elif kind == "tool_invocation":
        record["action_type"] = "tool_call"
        record["record_phase"] = "pre_execution"
        detail["tool_name"] = str(payload.get("tool") or "unknown")
        detail["parameters_hash"] = digest(payload.get("input"))
    elif kind == "tool_result":
        output = payload.get("output")
        detail["tool_name"] = str(payload.get("tool") or "unknown")
        detail["response_hash"] = digest(output)
        detail["response_size"] = len(canonical(_exact(output)))
        record["outcome"] = _outcome(payload.get("status", "success"))
        if caused_by == "tool_call":
            record["action_type"] = "tool_response"
            detail["parent_call_id"] = cause["record_id"]
        else:
            # A response has to name its call. Do not guess one.
            _fail(record, "UNLINKED_TOOL_RESPONSE", "The tool call is not known.")
    elif kind == "error":
        code = _code(payload.get("error"), "Error")
        _fail(record, code, "The message is in the journal.")
        detail["message_hash"] = digest(payload.get("message"))
        if "timeout" in code.lower():
            detail["error_category"] = record["outcome"] = "timeout"
    elif kind == "verification":
        status = payload.get("status")
        # The check ran. Whether it stopped anything is not known here, so this
        # never claims that an action was denied.
        detail["decision_type"] = {"pass": "approve", "fail": "reject"}.get(
            str(status), "review"
        )
        detail["policy_ref"] = str(payload.get("policy") or "unknown")
        detail["details_hash"] = digest(payload.get("details"))
    elif kind == "feedback":
        decision = _code(payload.get("decision"), "review")
        detail["decision_type"] = {"approved": "approve", "rejected": "reject"}.get(
            decision, decision
        )
        detail["reviewed_record_id"] = cause["record_id"] if cause else None
        record["human_override"] = {
            # Names stay in the journal.
            "operator_id": f"urn:sha256:{digest(payload.get('reviewer'))}",
            "reason": decision,
        }
    else:
        detail["decision_type"] = "route" if "handoff" in payload else kind
        detail["content_hash"] = digest(payload)
        if kind == "outcome":
            record["outcome"] = _outcome(payload.get("status", "success"))
            cost = payload.get("cost_usd")
            if isinstance(cost, (int, float)) and not isinstance(cost, bool):
                record["cost_estimate"] = {"amount": cost, "currency": "USD"}
    return record


def _code(value, otherwise) -> str:
    """Keep a short code. Anything else could be content, which stays out."""
    return value if isinstance(value, str) and _CODE.fullmatch(value) else otherwise


def _outcome(status) -> str:
    status = str(status).lower()
    return status if status in ("success", "timeout", "denied") else "failure"


def _fail(record, code, message):
    record["action_type"] = "error"
    if record["outcome"] == "success" and code != "UNLINKED_TOOL_RESPONSE":
        record["outcome"] = "failure"
    record["action_detail"].update(
        error_code=code,
        error_message=message,
        error_category="internal",
        # Required, and not known here. Do not claim that the agent recovered.
        recoverable=False,
    )


@dataclass
class AATReport:
    """What a check found. `complete` is False when the end cannot be confirmed."""

    records: int = 0
    signed: int = 0
    removed: int = 0
    signatures_checked: bool = False
    complete: bool = False
    session_id: Optional[str] = None
    agent_id: Optional[str] = None
    head: Optional[Checkpoint] = None
    problems: List[ChainProblem] = field(default_factory=list)
    warnings: List[ChainProblem] = field(default_factory=list)

    @property
    def intact(self) -> bool:
        return self.records > 0 and not self.problems

    @property
    def verdict(self) -> str:
        if self.problems:
            return "broken"
        if not self.records:
            return "empty"
        return "signed" if self.signatures_checked else "intact"

    def as_dict(self) -> Dict[str, Any]:
        return {"verdict": self.verdict, **asdict(self)}


def verify_aat(
    records: Sequence[Any],
    *,
    trusted_keys: Optional[Sequence[Any]] = None,
    checkpoint: Optional[Checkpoint] = None,
) -> AATReport:
    """Check one session's records, from any implementation, against the draft.

    With trusted_keys every record has to be signed by one of them. Merkle
    batches, external timestamps and platform attestations are not checked.
    """
    report = AATReport(records=len(records))
    report.signatures_checked = trusted_keys is not None
    keys = {key.thumbprint: key for key in trusted_keys or ()}
    signed_chain = any(isinstance(r, dict) and "signature" in r for r in records)
    counted = any(isinstance(r, dict) and "sequence_number" in r for r in records)
    ids: Set[str] = set()
    nonces: Set[str] = set()
    hashes = b""
    previous: Optional[Dict[str, Any]] = None
    expected: Optional[str] = None
    ignored: Set[str] = set()
    closed_at = 0

    for number, record in enumerate(records, 1):

        def problem(message, at=number):
            report.problems.append(ChainProblem(at, message))

        def warn(message, at=number):
            report.warnings.append(ChainProblem(at, message))

        if not isinstance(record, dict):
            problem("The record is not an object.")
            previous, expected = None, None
            continue
        try:
            actual = record_hash(record)
            size = len(canonical(record))
        except (ValueError, TypeError, RecursionError):
            problem("The record cannot be put in canonical form.")
            previous, expected = None, None
            continue
        if size > _MAX_RECORD:
            problem("The record is larger than 256 KB.")
        elif size > _LARGE_RECORD:
            warn("The record is larger than the recommended 64 KB.")
        _check_fields(record, problem, warn)
        detail = record.get("action_detail")
        detail = detail if isinstance(detail, dict) else {}
        lifecycle = record.get("action_type") == "lifecycle"
        happened = detail.get("event") if lifecycle else None
        tombstone = happened == "record_deleted"

        if number == 1:
            report.session_id = _shown(record.get("session_id"))
            report.agent_id = _shown(record.get("agent_id"))
            if record.get("parent_record_id") is not None or (
                record.get("prev_hash") is not None
            ):
                problem("The first record has something before it.")
            if not tombstone and (
                happened != "session_start"
                or record.get("record_phase") != "concurrent"
            ):
                problem("The session does not begin with a start record.")
        else:
            if expected is not None and record.get("prev_hash") != expected:
                problem("The record does not follow the one before it.")
            if previous and record.get("parent_record_id") != previous.get("record_id"):
                problem("The record names a different parent.")
            if _shown(record.get("session_id")) != report.session_id:
                problem("The record belongs to another session.")
            if happened == "session_start":
                problem("The session starts twice.")
            if "prior_generation_tail" in record:
                problem("Only a first record can continue an earlier chain.")
            if isinstance(record.get("prev_hash"), str) and _HEX64.fullmatch(
                record["prev_hash"]
            ):
                hashes += bytes.fromhex(record["prev_hash"])
            _check_order(previous, record, problem)

        if counted and not _same_number(record.get("sequence_number"), number - 1):
            problem("The sequence number is missing or out of order.")
        for name, seen in (("record_id", ids), ("nonce", nonces)):
            value = record.get(name)
            if isinstance(value, str):
                if value in seen:
                    problem(f"The {name} was used before.")
                seen.add(value)

        _check_signature(record, keys, trusted_keys is not None, report, problem, warn)
        if tombstone:
            report.removed += 1
            if signed_chain and "signature" not in record:
                problem("The record was removed without a signature.")
            elif not signed_chain:
                warn("The record was removed, and nothing shows by whom.")
            original = record.get("tombstone_hash")
            if not isinstance(original, str) or not _HEX64.fullmatch(original):
                problem("The removed record's hash is missing.")
            else:
                actual = original
        if closed_at:
            problem("The session continues after its end.")
        if happened == "session_end":
            closed_at = number
            if record.get("record_phase") != "post_execution":
                problem("The end record has the wrong phase.")
            if detail.get("session_hash") != hashlib.sha256(hashes).hexdigest():
                problem("The session hash does not match the records.")
            if "record_count" in detail and not _same_number(
                detail["record_count"], number
            ):
                problem("The number of records does not match.")
        for name in ("batch", "external_timestamp", "platform_attestation"):
            if name in record and name not in ignored:
                ignored.add(name)
                warn(f"This check does not cover {name}.")
        if checkpoint is not None and number == checkpoint.number:
            if actual != checkpoint.hash:
                problem("The record does not match your checkpoint.")
        previous, expected = record, actual

    if checkpoint is not None and checkpoint.number > len(records):
        report.problems.append(
            ChainProblem(
                len(records),
                f"The records stop before your checkpoint at {checkpoint.number}.",
            )
        )
    report.complete = bool(closed_at) and not report.problems
    if expected is not None:
        report.head = Checkpoint(len(records), expected)
    return report


def _shown(value):
    return value if value is None or isinstance(value, str) else str(value)


def _same_number(value, number) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value == number
    )


def _check_order(previous, record, problem):
    try:
        if previous and _moment(record["timestamp"]) < _moment(previous["timestamp"]):
            problem("The record is older than the one before it.")
    except (KeyError, ValueError, TypeError):
        pass  # reported with the fields


def _check_fields(record, problem, warn):
    def one_of(name, allowed):
        if record.get(name) not in allowed:
            problem(f"The {name} is missing or not allowed.")

    if not _is_uuid4(record.get("record_id")):
        problem("The record_id is not a version 4 UUID.")
    if not isinstance(record.get("session_id"), str):
        problem("The session_id is missing.")
    elif not _is_uuid4(record["session_id"]):
        # The draft's own example breaks this rule.
        warn("The session_id is not a version 4 UUID.")
    try:
        _moment(record["timestamp"])
    except (KeyError, ValueError, TypeError):
        problem("The timestamp is missing or has no UTC offset.")
    agent = record.get("agent_id")
    if not isinstance(agent, str) or not _URI.fullmatch(agent):
        problem("The agent_id is not a URI.")
    version = record.get("agent_version")
    if not isinstance(version, str) or not _SEMVER.fullmatch(version):
        problem("The agent_version is not a semantic version.")
    one_of("action_type", tuple(_DETAILS))
    one_of("outcome", _OUTCOMES)
    one_of("trust_level", _LEVELS)
    one_of("record_phase", _PHASES)
    for name in ("parent_record_id", "prev_hash"):
        if name not in record:
            problem(f"The {name} is missing.")
    if "principal" not in record:
        warn("The principal was not recorded.")
    else:
        principal = record["principal"]
        if (
            not isinstance(principal, dict)
            or principal.get("principal_type") not in _PRINCIPALS
            or not isinstance(principal.get("principal_id"), str)
            or not _URI.fullmatch(principal["principal_id"])
            or not isinstance(principal.get("authority_ref", 0), (str, type(None)))
        ):
            problem("The principal is not complete.")

    detail = record.get("action_detail")
    if not isinstance(detail, dict):
        problem("The action_detail is missing.")
        return
    kind = record.get("action_type")
    for name, wanted in _DETAILS.get(kind if isinstance(kind, str) else "", {}).items():
        value = detail.get(name)
        if wanted == "hash":
            valid = isinstance(value, str) and _HEX64.fullmatch(value)
        elif isinstance(wanted, tuple):
            valid = value in wanted
        else:
            valid = isinstance(value, wanted)
        if not valid:
            problem(f"The {kind} needs a valid {name}.")
    if any(name.startswith("aat_") for name in detail):
        problem("The action_detail uses a reserved name.")
    if record.get("record_phase") != "pre_execution" and (
        (kind == "decision" and record.get("outcome") in ("denied", "escalated"))
        or (kind == "delegation" and record.get("outcome") == "denied")
    ):
        problem("A refusal has to be recorded before the action.")
    nonce = record.get("nonce")
    if "nonce" in record and not (
        isinstance(nonce, str) and re.fullmatch(r"[0-9a-f]{32,}", nonce)
    ):
        problem("The nonce is not at least 32 hexadecimal characters.")
    recorder = record.get("recording_component")
    if recorder is not None and recorder != agent and "signature" not in record:
        problem("A separate recorder has to sign its records.")
    assigned = record.get("trust_assignment")
    if assigned is not None and not (
        isinstance(assigned, dict)
        and isinstance(assigned.get("classifier_id"), str)
        and isinstance(assigned.get("policy_version"), str)
        and isinstance(assigned.get("downgraded"), bool)
    ):
        problem("The trust_assignment is not complete.")


def _check_signature(record, keys, required, report, problem, warn):
    if "signature" not in record:
        if required:
            problem("The record is not signed.")
        return
    report.signed += 1
    algorithm = record.get("sig_alg", "ES256")
    if algorithm not in _ALGORITHMS:
        problem("The signature algorithm is not allowed.")
        return
    if "signer_kid" not in record:
        problem("The signature does not name its key.")
        return
    if not required:
        return
    key = keys.get(str(record["signer_kid"]))
    if key is None:
        problem("Signed with a key you did not list.")
    elif key.algorithm != algorithm:
        problem("The key does not fit the signature algorithm.")
    else:
        try:
            text = record["signature"]
            signature = base64.b64decode(
                text + "=" * (-len(text) % 4), altchars=b"-_", validate=True
            )
        except (ValueError, TypeError):
            signature = b""
        if not key.verify_bytes(signed_digest(record), signature):
            problem("The signature does not match the record.")
    if "signature_classical" in record:
        warn("This check does not cover the second signature.")


def read_aat(path) -> List[Any]:
    """Read a session's records, one JSON object per line."""

    def unique(pairs):
        found = dict(pairs)
        if len(found) != len(pairs):
            raise ValueError("a name appears twice")
        return found

    def refuse(text):
        raise ValueError(f"{text} is not JSON")

    records = []
    with open(path, encoding="utf-8", newline="\n") as file:
        for number, line in enumerate(file, 1):
            try:
                records.append(
                    json.loads(line, object_pairs_hook=unique, parse_constant=refuse)
                )
            except (ValueError, RecursionError) as error:
                raise ValueError(f"line {number} of {path} cannot be read") from error
    return records


def export_aat(journal, directory, *, session_id: Optional[str] = None) -> List[Path]:
    """Write each session's records to its own file. Return the files."""
    from .export import write_private

    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for found in journal.aat_sessions(session_id):
        path = folder / f"{found.aat_session_id}.jsonl"
        records = journal.aat_records(found)
        write_private(path, "".join(canonical(r).decode() + "\n" for r in records))
        paths.append(path)
    return paths


@dataclass(frozen=True)
class AATSession:
    """One chain of records. A session closed and used again has several."""

    session_id: str
    generation: int
    aat_session_id: str
    records: int
    closed: bool
