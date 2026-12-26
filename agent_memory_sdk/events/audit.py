"""Record what an agent was given, what it did and who checked it."""

import hashlib
import logging
import re
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from uuid import uuid4

from .journal import MAX_BATCH_SIZE, SQLJournal
from .models import EventDraft, json_bytes

logger = logging.getLogger(__name__)

# Leaves room for the event's own fields inside the journal's 64 KiB limit.
MAX_PAYLOAD_BYTES = 48 * 1024


def _passes_luhn(match) -> bool:
    digits = [int(char) for char in match.group() if char.isdigit()]
    doubled = [sum(divmod(digit * 2, 10)) for digit in digits[-2::-2]]
    return (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0


@dataclass(frozen=True)
class Mask:
    """Replace matching text before it is saved."""

    name: str
    pattern: str
    accept: Optional[Callable[[Any], bool]] = None

    def apply(self, text: str) -> str:
        def replace(match):
            if self.accept is not None and not self.accept(match):
                return match.group()
            return f"[{self.name}]"

        return re.sub(self.pattern, replace, text)


# Patterns catch common formats only. They do not find names or addresses.
COMMON_MASKS = (
    Mask("email", r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+"),
    Mask("api key", r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{16,}"),
    Mask("api key", r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}"),
    Mask("token", r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"),
    Mask("token", r"(?i)\bbearer\s+[\w.~+/-]{16,}=*"),
    Mask("card number", r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])", _passes_luhn),
    Mask("us ssn", r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])"),
    Mask("phone", r"(?<!\w)\+\d(?:[ ().-]{0,2}\d){7,14}(?!\w)"),
)


@dataclass(frozen=True)
class ToolCall:
    name: str
    input: Any = None
    output: Any = None
    status: str = "success"
    duration_ms: Optional[float] = None


@dataclass(frozen=True)
class PolicyCheck:
    name: str
    status: str
    details: Optional[str] = None

    def __post_init__(self):
        if self.status not in ("pass", "fail", "review"):
            raise ValueError("a policy check status is pass, fail or review")


@dataclass
class Run:
    """Events that belong together, such as one task or one agent turn."""

    run_id: str
    session_id: str
    last_event_id: Optional[str] = None
    # Tools run in parallel, so each one follows the answer that asked for it.
    last_answer_id: Optional[str] = None
    # The events of record() in the order they were written.
    event_ids: List[str] = field(default_factory=list)


_ACTIVE: ContextVar[Tuple[Tuple[int, Run], ...]] = ContextVar("audit_runs", default=())


def current_langsmith_trace() -> Optional[str]:
    """The ID of the LangSmith trace this code runs in, if there is one."""
    # A trace can only be active once something else has loaded LangSmith.
    langsmith = sys.modules.get("langsmith.run_helpers")
    if langsmith is None:
        return None
    try:
        tree = langsmith.get_current_run_tree()
        return str(tree.trace_id) if tree is not None else None
    except Exception:
        # The link is an extra. Losing it must not stop an agent.
        logger.warning("Could not read the LangSmith trace", exc_info=True)
        return None


class AuditTrail:
    """Write agent activity to a journal.

    In strict mode a failed write raises, so an agent cannot act unrecorded. In
    permissive mode it is logged and passed to on_error, and the agent goes on.
    """

    def __init__(
        self,
        journal: SQLJournal,
        *,
        mode: str = "strict",
        masks: Sequence[Mask] = (),
        store_input: bool = True,
        session_id: Optional[str] = None,
        source: str = "audit-trail",
        on_error: Optional[Callable[[Exception], None]] = None,
    ):
        if mode not in ("strict", "permissive"):
            raise ValueError("mode is strict or permissive")
        self.journal = journal
        self.strict = mode == "strict"
        self._masks = tuple(masks)
        self._store_input = store_input
        self._session_id = session_id or str(uuid4())
        self._source = source
        self._on_error = on_error

    def new_run(
        self, *, run_id: Optional[str] = None, session_id: Optional[str] = None
    ) -> Run:
        return Run(run_id or str(uuid4()), session_id or self._session_id)

    @contextmanager
    def run(self, *, run_id: Optional[str] = None, session_id: Optional[str] = None):
        """Group everything recorded inside the block, each step after the last."""
        run = self.new_run(run_id=run_id, session_id=session_id)
        token = _ACTIVE.set((*_ACTIVE.get(), (id(self), run)))
        try:
            yield run
        finally:
            _ACTIVE.reset(token)

    def current_run(self, *, session_id: Optional[str] = None) -> Run:
        """The enclosing run, or a new one for a call made on its own."""
        return self.active_run() or self.new_run(session_id=session_id)

    def active_run(self) -> Optional[Run]:
        """The innermost ``with trail.run():`` block of this trail, if any."""
        for owner, run in reversed(_ACTIVE.get()):
            if owner == id(self):
                return run
        return None

    def write(
        self,
        run: Run,
        event_type: str,
        payload: Dict[str, Any],
        *,
        cause: Optional[str] = None,
        langsmith_trace: Optional[str] = None,
    ) -> Optional[str]:
        """Record one step and return its event ID, or None if permissive mode
        let a failure pass. The step is linked to the LangSmith trace it runs in
        unless you name another one."""
        event_id = str(uuid4())
        written = self._append(
            run,
            [self._draft(run, event_id, event_type, payload, cause, langsmith_trace)],
        )
        if written and event_type == "agent_response":
            run.last_answer_id = event_id
        return event_id if written else None

    def write_input(
        self, run: Run, value: Any, *, langsmith_trace: Optional[str] = None, **details
    ) -> Optional[str]:
        """Record what a model is about to be given."""
        return self.write(
            run,
            "observation",
            self._input_payload(value, details),
            langsmith_trace=langsmith_trace,
        )

    def record(
        self,
        *,
        input: Any,
        output: Any,
        model: str,
        provider: Optional[str] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        tool_calls: Iterable[ToolCall] = (),
        policy_checks: Iterable[PolicyCheck] = (),
        reviewer: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Run:
        """Record a finished interaction. Its answer is the run's last event."""
        active = self.current_run()
        run = Run(active.run_id, active.session_id, active.last_event_id)
        named = {"model": model, "provider": provider}
        steps: List[Tuple[str, Dict[str, Any]]] = [
            ("observation", self._input_payload(input, named))
        ]
        for call in tool_calls:
            steps.append(("tool_invocation", {"tool": call.name, "input": call.input}))
            steps.append(
                (
                    "tool_result",
                    {
                        "tool": call.name,
                        "output": call.output,
                        "status": call.status,
                        "duration_ms": call.duration_ms,
                    },
                )
            )
        for check in policy_checks:
            steps.append(
                (
                    "verification",
                    {
                        "policy": check.name,
                        "status": check.status,
                        "details": check.details,
                    },
                )
            )
        steps.append(
            (
                "agent_response",
                {
                    **named,
                    "output": output,
                    "tokens": {"input": input_tokens, "output": output_tokens},
                    "metadata": metadata,
                },
            )
        )
        if reviewer is not None:
            steps.append(
                ("feedback", {"reviewer": reviewer, "decision": "approved"}),
            )
        drafts, cause = [], run.last_event_id
        for event_type, payload in steps:
            event_id = str(uuid4())
            drafts.append(self._draft(run, event_id, event_type, payload, cause))
            cause = event_id
        for start in range(0, len(drafts), MAX_BATCH_SIZE):
            batch = drafts[start : start + MAX_BATCH_SIZE]
            if not self._append(run, batch):
                return run
            run.event_ids.extend(draft.event_id for draft in batch)
        # A review is about the answer. The next step still follows the answer.
        answer = next(d for d in reversed(drafts) if d.event_type == "agent_response")
        run.last_event_id = run.last_answer_id = answer.event_id
        active.last_event_id = active.last_answer_id = answer.event_id
        return run

    def review(
        self, event_id: str, *, reviewer: str, decision: str, note: str = ""
    ) -> str:
        """Record a person's decision about an event. This always raises on failure."""
        if decision not in ("approved", "rejected", "changed"):
            raise ValueError("a decision is approved, rejected or changed")
        if not reviewer:
            raise ValueError("a review needs a reviewer")
        event = self.journal.get_event(event_id)
        if event is None:
            raise ValueError(f"there is no event {event_id!r} to review")
        run = Run(event.correlation_id or event.event_id, event.session_id)
        review_id = str(uuid4())
        payload = {"reviewer": reviewer, "decision": decision, "note": note}
        # The review belongs to the trace of the answer, not to the reviewer's.
        trace = event.metadata.get("langsmith_trace_id") or ""
        self.journal.append_event(
            self._draft(run, review_id, "feedback", payload, event_id, str(trace))
        )
        return review_id

    def end_session(self, session_id: Optional[str] = None) -> bool:
        """Close a session's Agent Audit Trail records, if the journal keeps them.
        This always raises on failure."""
        return self.journal.close_aat_session(session_id or self._session_id)

    def _input_payload(self, value, details):
        if not self._store_input:
            body = json_bytes(_plain(value))
            value = {
                "withheld": True,
                "bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
            }
        return {**details, "input": value}

    def _draft(self, run, event_id, event_type, payload, cause, trace=None):
        if trace is None:
            trace = current_langsmith_trace()
        clean = {
            name: value for name, value in _plain(payload).items() if value is not None
        }
        return EventDraft(
            event_id=event_id,
            event_type=event_type,
            timestamp=datetime.now(timezone.utc),
            session_id=run.session_id,
            stream_id=run.session_id,
            correlation_id=run.run_id,
            causation_id=cause if cause is not None else run.last_event_id,
            payload=_fit(self._mask(clean)),
            source=self._source,
            metadata={"langsmith_trace_id": trace} if trace else {},
        )

    def _mask(self, value):
        if isinstance(value, str):
            for mask in self._masks:
                value = mask.apply(value)
            return value
        if isinstance(value, dict):
            return {self._mask(key): self._mask(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._mask(item) for item in value]
        return value

    def _append(self, run, drafts) -> bool:
        try:
            self.journal.append_events(drafts)
        except Exception as error:
            if self.strict:
                raise
            logger.error("The audit trail could not save an event", exc_info=True)
            if self._on_error is not None:
                self._on_error(error)
            return False
        run.last_event_id = drafts[-1].event_id
        return True


def _plain(value):
    """Turn a library's objects into JSON values without failing on any of them."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value - value == 0 else str(value)
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, dict):
        return {_plain(str(key)): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(item) for item in value]
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} bytes>"
    if hasattr(value, "model_dump"):
        try:
            return _plain(value.model_dump(mode="json", exclude_none=True))
        except Exception:
            return _plain(str(value))
    return _plain(str(value))


def _fit(payload):
    """Shorten the largest values until the payload fits in one event."""
    keep = MAX_PAYLOAD_BYTES // 4
    fitted = dict(payload)
    while len(json_bytes(fitted)) > MAX_PAYLOAD_BYTES:
        name = max(fitted, key=lambda key: len(json_bytes(fitted[key])))
        full = payload[name]
        text = full if isinstance(full, str) else json_bytes(full).decode("utf-8")
        body = text.encode("utf-8")
        fitted[name] = {
            "shortened": True,
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "start": body[: keep // 2].decode("utf-8", "ignore"),
            "end": body[-keep:].decode("utf-8", "ignore"),
        }
        keep //= 2
        if keep < 64:
            # Thousands of separate fields. Keep a fingerprint of all of them.
            body = json_bytes(payload)
            return {
                "shortened": True,
                "bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
            }
    return fitted
