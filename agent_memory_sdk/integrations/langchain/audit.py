"""Record what LangChain and LangGraph agents do."""

import asyncio
import sys
import threading
import warnings
from collections import OrderedDict
from typing import Any, Dict, Optional
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langsmith.utils import tracing_is_enabled

from ...events.audit import AuditTrail, Run, current_langsmith_trace

_GAP = (
    "On Python 3.10, async LangChain agents do not report their model calls, so "
    "they would be missing from the audit trail. Use Python 3.11 or later, or run "
    "the agent with invoke()."
)

# Enough for the runs in progress. Older ones only lose their links.
_MAX_TRACKED = 10_000


class AuditCallbackHandler(BaseCallbackHandler):
    """Record model calls, tool calls and errors to an audit trail.

    Pass it as a callback when you run an agent, chain or graph::

        agent.invoke(inputs, config={"callbacks": [AuditCallbackHandler(trail)]})
    """

    def __init__(self, trail: AuditTrail):
        super().__init__()
        self._trail = trail
        # LangChain ignores callback errors unless this is set.
        self.raise_error = trail.strict
        # Stay in the event loop where _check_async() has to look for it.
        self.run_inline = sys.version_info < (3, 11)
        self._lock = threading.Lock()
        self._runs: "OrderedDict[UUID, Run]" = OrderedDict()
        self._traces: "OrderedDict[UUID, str]" = OrderedDict()
        self._causes: "OrderedDict[UUID, Optional[str]]" = OrderedDict()

    def _run(self, run_id: UUID, parent: Optional[UUID], metadata=None) -> Run:
        """Everything under one top-level call shares one run."""
        with self._lock:
            run = self._runs.get(run_id) or self._runs.get(parent)  # type: ignore
            if run is None:
                self._check_async()
                thread = str((metadata or {}).get("thread_id") or "")
                run = self._trail.current_run(
                    session_id=thread if 0 < len(thread) <= 128 else None
                )
            self._runs[run_id] = run
            while len(self._runs) > _MAX_TRACKED:
                self._runs.popitem(last=False)
            self._link(run_id, parent)
            return run

    def _link(self, run_id: UUID, parent: Optional[UUID]) -> None:
        """Remember which LangSmith trace a call belongs to."""
        trace = (
            self._traces.get(run_id)
            or self._traces.get(parent)  # type: ignore
            or current_langsmith_trace()
        )
        if trace is None and parent is None and tracing_is_enabled() is True:
            trace = str(run_id)  # LangSmith names a trace after its first call
        if trace is not None:
            self._traces[run_id] = trace
            while len(self._traces) > _MAX_TRACKED:
                self._traces.popitem(last=False)

    def _check_async(self):
        if sys.version_info >= (3, 11):
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._trail.strict:
            raise RuntimeError(_GAP)
        warnings.warn(_GAP, RuntimeWarning, stacklevel=2)

    def _remember(self, run_id: UUID, event_id: Optional[str]) -> None:
        with self._lock:
            self._causes[run_id] = event_id
            while len(self._causes) > _MAX_TRACKED:
                self._causes.popitem(last=False)

    def _cause(self, run_id: UUID) -> Optional[str]:
        with self._lock:
            return self._causes.pop(run_id, None)

    def _forget(self, run_id: UUID) -> None:
        with self._lock:
            self._runs.pop(run_id, None)
            self._traces.pop(run_id, None)

    def on_chain_start(
        self,
        serialized,
        inputs,
        *,
        run_id,
        parent_run_id=None,
        metadata=None,
        **kwargs,
    ):
        self._run(run_id, parent_run_id, metadata)

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        self._forget(run_id)

    def on_chain_error(self, error, *, run_id, **kwargs):
        self._forget(run_id)

    def on_chat_model_start(
        self,
        serialized,
        messages,
        *,
        run_id,
        parent_run_id=None,
        metadata=None,
        **kwargs,
    ):
        shown = [_message(message) for batch in messages for message in batch]
        self._model_start(shown, run_id, parent_run_id, metadata, kwargs)

    def on_llm_start(
        self,
        serialized,
        prompts,
        *,
        run_id,
        parent_run_id=None,
        metadata=None,
        **kwargs,
    ):
        self._model_start(prompts, run_id, parent_run_id, metadata, kwargs)

    def _model_start(self, shown, run_id, parent_run_id, metadata, kwargs):
        run = self._run(run_id, parent_run_id, metadata)
        named = metadata or {}
        event_id = self._trail.write_input(
            run,
            shown,
            model=named.get("ls_model_name"),
            provider=named.get("ls_provider"),
            langsmith_trace=self._traces.get(run_id),
        )
        self._remember(run_id, event_id)

    def on_llm_end(self, response, *, run_id, parent_run_id=None, **kwargs):
        run = self._run(run_id, parent_run_id)
        details: Dict[str, Any] = {"output": None}
        texts, calls = [], []
        for generation in (item for batch in response.generations for item in batch):
            message = getattr(generation, "message", None)
            texts.append(generation.text)
            calls.extend(_tool_calls(message))
            facts = getattr(message, "response_metadata", None) or {}
            usage = getattr(message, "usage_metadata", None) or {}
            details["model"] = facts.get("model_name") or details.get("model")
            details["finish_reason"] = facts.get("finish_reason")
            details["tokens"] = {
                "input": usage.get("input_tokens"),
                "output": usage.get("output_tokens"),
            }
        details["output"] = texts[0] if len(texts) == 1 else texts
        details["tool_calls"] = calls
        self._trail.write(
            run,
            "agent_response",
            details,
            cause=self._cause(run_id),
            langsmith_trace=self._traces.get(run_id),
        )
        self._forget(run_id)

    def on_llm_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._error(error, run_id, parent_run_id)

    def on_tool_start(
        self,
        serialized,
        input_str,
        *,
        run_id,
        parent_run_id=None,
        metadata=None,
        inputs=None,
        **kwargs,
    ):
        run = self._run(run_id, parent_run_id, metadata)
        event_id = self._trail.write(
            run,
            "tool_invocation",
            {
                "tool": (serialized or {}).get("name") or kwargs.get("name"),
                "input": inputs if inputs is not None else input_str,
            },
            cause=run.last_answer_id,
            langsmith_trace=self._traces.get(run_id),
        )
        self._remember(run_id, event_id)

    def on_tool_end(self, output, *, run_id, parent_run_id=None, **kwargs):
        run = self._run(run_id, parent_run_id)
        self._trail.write(
            run,
            "tool_result",
            {
                "tool": getattr(output, "name", None) or kwargs.get("name"),
                "output": getattr(output, "content", output),
                "status": getattr(output, "status", "success"),
            },
            cause=self._cause(run_id),
            langsmith_trace=self._traces.get(run_id),
        )
        self._forget(run_id)

    def on_tool_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._error(error, run_id, parent_run_id)

    def _error(self, error, run_id, parent_run_id):
        run = self._run(run_id, parent_run_id)
        self._trail.write(
            run,
            "error",
            {"error": type(error).__name__, "message": str(error)},
            cause=self._cause(run_id),
            langsmith_trace=self._traces.get(run_id),
        )
        self._forget(run_id)


def _tool_calls(message):
    return [
        {"id": call.get("id"), "name": call.get("name"), "input": call.get("args")}
        for call in getattr(message, "tool_calls", None) or ()
    ]


def _message(message):
    shown = {"role": message.type, "content": message.content}
    calls = _tool_calls(message)
    if calls:
        shown["tool_calls"] = calls
    if getattr(message, "tool_call_id", None):
        shown["tool_call_id"] = message.tool_call_id
    return shown
