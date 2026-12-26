"""Record what agents built with the Claude Agent SDK do."""

import asyncio
import logging
from collections import OrderedDict
from dataclasses import replace
from typing import Any, AsyncIterable, AsyncIterator, Dict, Optional

try:
    from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, ResultMessage
except ImportError as error:
    raise ImportError(
        "ClaudeAgentAudit needs the Claude Agent SDK: "
        f"pip install -U claude-agent-sdk ({error})"
    ) from error

from ..events.audit import AuditTrail, Run

logger = logging.getLogger(__name__)
_MAX_TRACKED = 10_000
_STOPPED = "The audit trail could not save this step, so the agent was stopped."
_STOP = {"continue_": False, "stopReason": _STOPPED}


class ClaudeAgentAudit:
    """
    Record messages, tool calls and answers to an audit trail

    Example:
        audit = ClaudeAgentAudit(trail)
        options = audit.add_to(ClaudeAgentOptions(system_prompt="Be brief."))
        async for message in audit.watch(query(prompt="Hi", options=options)):
            ...

    ``add_to`` does the recording. ``watch`` adds the models, token counts
    and tools refused permission, which only the messages carry, and raises if a
    step could not be saved.
    Without it, strict mode still stops the agent but nothing is raised.
    """

    def __init__(self, trail: AuditTrail):
        self._trail = trail
        self._runs: "OrderedDict[str, Run]" = OrderedDict()
        self._tools: "OrderedDict[str, str]" = OrderedDict()
        self._errors: "OrderedDict[str, Exception]" = OrderedDict()

    def add_to(self, options: Optional[ClaudeAgentOptions] = None):
        """Return a copy of the options that records, keeping any hooks"""
        options = options or ClaudeAgentOptions()
        hooks: Dict[Any, Any] = dict(options.hooks or {})
        for event, callback in (
            ("UserPromptSubmit", self._on_prompt),
            ("PreToolUse", self._on_tool_start),
            ("PostToolUse", self._on_tool_end),
            ("PostToolUseFailure", self._on_tool_error),
            ("SubagentStop", self._on_answer),
            ("Stop", self._on_answer),
        ):
            hooks[event] = [*hooks.get(event, []), HookMatcher(hooks=[callback])]
        return replace(options, hooks=hooks)

    async def watch(self, messages: AsyncIterable[Any]) -> AsyncIterator[Any]:
        """Pass on an agent's messages, recording how each request ended"""
        session = None
        async for message in messages:
            # In older versions only the first and last messages name the session.
            data = getattr(message, "data", None)
            named = data.get("session_id") if isinstance(data, dict) else None
            session = getattr(message, "session_id", None) or named or session
            if isinstance(message, ResultMessage):
                self._raise_error(session)
                usage = message.usage or {}
                await asyncio.to_thread(
                    self._trail.write,
                    self._run(message.session_id),
                    "outcome",
                    {
                        "status": "error" if message.is_error else "success",
                        "details": message.subtype,
                        "models": sorted(message.model_usage or {}),
                        "tokens": {
                            "input": usage.get("input_tokens"),
                            "cache_write": usage.get("cache_creation_input_tokens"),
                            "cache_read": usage.get("cache_read_input_tokens"),
                            "output": usage.get("output_tokens"),
                        },
                        "cost_usd": message.total_cost_usd,
                        "turns": message.num_turns,
                        # No hook reports a tool that was refused permission.
                        "refused_tools": getattr(message, "permission_denials", None)
                        or None,
                    },
                )
            yield message
            self._raise_error(session)

    def _raise_error(self, session):
        error = self._errors.pop(session, None) if session else None
        if error is not None:
            raise error

    def _run(self, session: str, *, fresh: bool = False) -> Run:
        if fresh or session not in self._runs:
            known = session if 0 < len(session) <= 128 else None
            _keep(self._runs, session, self._trail.current_run(session_id=known))
        return self._runs[session]

    async def _write(self, data, event_type, payload, *, cause=None):
        """Return the event ID, and what to tell Claude Code if it must stop."""
        run = self._run(data["session_id"])
        if data.get("agent_type"):
            payload = {"agent": data["agent_type"], **payload}
        if data["session_id"] in self._errors:
            # Older versions go on after a refused tool. Refuse the rest too.
            return None, dict(_STOP)
        try:
            event_id = await asyncio.to_thread(
                self._trail.write, run, event_type, payload, cause=cause
            )
        except Exception as error:
            # Claude Code carries on after a hook that raises, so ask it to stop.
            logger.error("The audit trail could not save a step", exc_info=True)
            _keep(self._errors, data["session_id"], error)
            return None, dict(_STOP)
        return event_id, {}

    async def _on_prompt(self, data: Any, tool_use_id: Any, context: Any) -> Any:
        run = self._run(data["session_id"], fresh=True)
        self._errors.pop(data["session_id"], None)
        event_id, stop = await self._write(
            data, "observation", {"input": data["prompt"]}
        )
        run.last_answer_id = event_id
        if stop:
            return {**stop, "decision": "block", "reason": _STOPPED}
        return {}

    async def _on_tool_start(self, data: Any, tool_use_id: Any, context: Any) -> Any:
        # Tools can run side by side, so each follows the last finished step.
        run = self._run(data["session_id"])
        event_id, stop = await self._write(
            data,
            "tool_invocation",
            {"tool": data["tool_name"], "input": data["tool_input"]},
            cause=run.last_answer_id,
        )
        if stop:
            return {
                **stop,
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": _STOPPED,
                },
            }
        if event_id is not None:
            _keep(self._tools, data["tool_use_id"], event_id)
        return {}

    async def _on_tool_end(self, data: Any, tool_use_id: Any, context: Any) -> Any:
        return await self._finish_tool(
            data, {"status": "success", "output": data.get("tool_response")}
        )

    async def _on_tool_error(self, data: Any, tool_use_id: Any, context: Any) -> Any:
        return await self._finish_tool(
            data, {"status": "error", "output": data.get("error")}
        )

    async def _finish_tool(self, data, result):
        event_id, stop = await self._write(
            data,
            "tool_result",
            {
                "tool": data["tool_name"],
                **result,
                "duration_ms": data.get("duration_ms"),
            },
            cause=self._tools.pop(data["tool_use_id"], None),
        )
        if event_id is not None:
            self._run(data["session_id"]).last_answer_id = event_id
        return stop

    async def _on_answer(self, data: Any, tool_use_id: Any, context: Any) -> Any:
        _, stop = await self._write(
            data, "agent_response", {"output": data.get("last_assistant_message")}
        )
        return stop


def _keep(items: OrderedDict, key: str, value: Any) -> None:
    items[key] = value
    items.move_to_end(key)
    if len(items) > _MAX_TRACKED:
        items.popitem(last=False)
