"""Record what agents built with the OpenAI Agents SDK do."""

import asyncio
import functools
import threading
from collections import OrderedDict
from typing import Any, Optional, Tuple

try:
    from agents import RunHooks
except ImportError as error:
    raise ImportError(
        "AuditRunHooks needs the OpenAI Agents SDK: "
        f"pip install -U openai-agents ({error}). If it is installed, check that "
        "your project has no folder or file of its own named agents."
    ) from error

from ..events.audit import AuditTrail, Run

# Enough for the runs in progress. Older ones only lose their links.
_MAX_TRACKED = 10_000


class AuditRunHooks(RunHooks[Any]):
    """
    Record model calls, tool calls and handoffs to an audit trail

    Example:
        await Runner.run(agent, "Refund order 7", hooks=AuditRunHooks(trail))

    One instance can serve many runs. An agent used as a tool runs on its own,
    so pass the hooks to ``as_tool(hooks=...)`` too. To add hooks of your own,
    subclass this and call ``super()``.
    """

    def __init__(self, trail: AuditTrail):
        self._trail = trail
        self._lock = threading.Lock()
        # The usage object is what a run's contexts share. Keeping it here also
        # keeps its id from being reused.
        self._runs: "OrderedDict[int, Tuple[Any, Run]]" = OrderedDict()
        self._tools: "OrderedDict[Tuple[int, str], str]" = OrderedDict()

    def _run(self, context) -> Run:
        key = id(context.usage)
        with self._lock:
            if key not in self._runs:
                self._runs[key] = (context.usage, self._trail.current_run())
                if len(self._runs) > _MAX_TRACKED:
                    self._runs.popitem(last=False)
            return self._runs[key][1]

    async def on_llm_start(self, context, agent, system_prompt, input_items):
        await _in_thread(
            self._trail.write_input,
            self._run(context),
            input_items,
            agent=agent.name,
            model=_model_name(agent),
            instructions=system_prompt,
        )

    async def on_llm_end(self, context, agent, response):
        texts, calls = [], []
        for item in response.output:
            kind = _get(item, "type")
            if kind == "message":
                texts.extend(
                    _get(part, "text") or _get(part, "refusal") or ""
                    for part in _get(item, "content") or ()
                )
            elif kind == "function_call":
                calls.append(
                    {
                        "id": _get(item, "call_id"),
                        "name": _get(item, "name"),
                        "input": _get(item, "arguments"),
                    }
                )
            elif kind != "reasoning":  # hosted tools, and anything newer
                calls.append(item)
        await _in_thread(
            self._trail.write,
            self._run(context),
            "agent_response",
            {
                "agent": agent.name,
                "model": _model_name(agent),
                "response_id": response.response_id,
                "output": "\n".join(texts) or None,
                "tool_calls": calls or None,
                "tokens": {
                    "input": response.usage.input_tokens,
                    "output": response.usage.output_tokens,
                },
            },
        )

    async def on_tool_start(self, context, agent, tool):
        run = self._run(context)
        event_id = await _in_thread(
            self._trail.write,
            run,
            "tool_invocation",
            {
                "agent": agent.name,
                "tool": tool.name,
                "input": getattr(context, "tool_arguments", None),
            },
            cause=run.last_answer_id,
        )
        if event_id is not None:
            with self._lock:
                self._tools[self._tool_key(context, tool)] = event_id
                if len(self._tools) > _MAX_TRACKED:
                    self._tools.popitem(last=False)

    async def on_tool_end(self, context, agent, tool, result):
        with self._lock:
            cause = self._tools.pop(self._tool_key(context, tool), None)
        await _in_thread(
            self._trail.write,
            self._run(context),
            "tool_result",
            {"agent": agent.name, "tool": tool.name, "output": result},
            cause=cause,
        )

    async def on_handoff(self, context, from_agent, to_agent):
        run = self._run(context)
        await _in_thread(
            self._trail.write,
            run,
            "decision",
            {"handoff": {"from": from_agent.name, "to": to_agent.name}},
            cause=run.last_answer_id,
        )

    @staticmethod
    def _tool_key(context, tool) -> Tuple[int, str]:
        return id(context.usage), getattr(context, "tool_call_id", None) or tool.name


def _get(item: Any, name: str) -> Any:
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def _model_name(agent) -> Optional[str]:
    model = getattr(agent, "model", None)
    if model is None or isinstance(model, str):
        return model
    return getattr(model, "model", None) or type(model).__name__


async def _in_thread(function, *args, **kwargs):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, functools.partial(function, *args, **kwargs)
    )
