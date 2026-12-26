"""Record every model call made through an OpenAI client."""

import asyncio
import contextvars
import functools
import inspect
from typing import Any, Dict

from ..events.audit import AuditTrail, Run, current_langsmith_trace


def audit_openai(client, trail: AuditTrail, *, provider: str = "openai"):
    """Return a copy of an OpenAI client that records its model calls.

    Covers chat.completions and responses, including streaming, on OpenAI,
    AsyncOpenAI and the Azure clients. The input is recorded before the request
    is sent. The client you pass in is left unchanged and records nothing.
    """
    # A copy would drop these replacements, so copies of the copy get their own.
    audited = client.copy()
    original_copy = audited.copy

    def copy(*args, **kwargs):
        return audit_openai(original_copy(*args, **kwargs), trail, provider=provider)

    audited.copy = audited.with_options = copy
    for resource in (audited.chat.completions, getattr(audited, "responses", None)):
        for name in ("create", "parse"):
            method = getattr(resource, name, None)
            if method is not None:
                setattr(resource, name, _record_calls(method, trail, provider))
    return audited


def _record_calls(method, trail, provider):
    def request(kwargs):
        # The parameters a reader needs. Everything else is left out.
        names = ("model", "instructions", "previous_response_id", "tool_choice")
        details = {name: kwargs[name] for name in names if _was_given(kwargs.get(name))}
        if _was_given(kwargs.get("tools")):
            details["tools"] = [_tool_name(tool) for tool in kwargs["tools"]]
        value = kwargs.get("messages", kwargs.get("input"))
        return (value if _was_given(value) else None), {
            **details,
            "provider": provider,
        }

    if inspect.iscoroutinefunction(inspect.unwrap(method)):

        @functools.wraps(method)
        async def call_async(*args, **kwargs):
            run = trail.current_run()
            value, details = request(kwargs)
            await _in_thread(trail.write_input, run, value, **details)
            try:
                result = await method(*args, **kwargs)
            except Exception as error:
                await _in_thread(_write_error, trail, run, error)
                raise
            if hasattr(result, "_iterator"):
                trace = current_langsmith_trace()
                result._iterator = _watch_async(
                    result._iterator, trail, run, provider, trace
                )
            else:
                await _in_thread(_write_result, trail, run, result, provider)
            return result

        return call_async

    @functools.wraps(method)
    def call(*args, **kwargs):
        run = trail.current_run()
        value, details = request(kwargs)
        trail.write_input(run, value, **details)
        try:
            result = method(*args, **kwargs)
        except Exception as error:
            _write_error(trail, run, error)
            raise
        if hasattr(result, "_iterator"):
            trace = current_langsmith_trace()
            result._iterator = _watch(result._iterator, trail, run, provider, trace)
        else:
            _write_result(trail, run, result, provider)
        return result

    return call


async def _in_thread(function, *args, **kwargs):
    # asyncio.to_thread() needs Python 3.9. Like it, keep the caller's context.
    call = functools.partial(function, *args, **kwargs)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, contextvars.copy_context().run, call)


def _was_given(value) -> bool:
    return value is not None and type(value).__name__ not in ("NotGiven", "Omit")


def _tool_name(tool):
    if not isinstance(tool, dict):
        return str(getattr(tool, "name", tool))
    return tool.get("name") or tool.get("function", {}).get("name") or tool.get("type")


def _write_error(trail, run, error, trace=None):
    trail.write(
        run,
        "error",
        {"error": type(error).__name__, "message": str(error)},
        langsmith_trace=trace,
    )


def _write_result(trail: AuditTrail, run: Run, result: Any, provider: str):
    # Raw responses hold the model's answer behind parse().
    if not hasattr(result, "model_dump") and callable(getattr(result, "parse", None)):
        result = result.parse()
        if hasattr(result, "_iterator"):
            trail.write(
                run,
                "agent_response",
                {"provider": provider, "output": "", "not_recorded": "raw stream"},
            )
            return
    trail.write(run, "agent_response", {"provider": provider, **_answer(result)})


def _answer(result) -> Dict[str, Any]:
    usage = getattr(result, "usage", None)
    details: Dict[str, Any] = {
        "model": getattr(result, "model", None),
        "response_id": getattr(result, "id", None),
    }
    if getattr(result, "choices", None) is not None:
        messages = [choice.message for choice in result.choices]
        texts = [getattr(message, "content", None) for message in messages]
        details["output"] = texts[0] if len(texts) == 1 else texts
        details["refusal"] = next(
            (m.refusal for m in messages if getattr(m, "refusal", None)), None
        )
        details["tool_calls"] = [
            _chat_tool_call(call)
            for message in messages
            for call in getattr(message, "tool_calls", None) or ()
        ]
        details["finish_reason"] = [choice.finish_reason for choice in result.choices]
        details["tokens"] = {
            "input": getattr(usage, "prompt_tokens", None),
            "output": getattr(usage, "completion_tokens", None),
        }
    else:
        details["output"] = getattr(result, "output_text", None)
        # Messages are in output_text. Keep tool calls and anything newer whole.
        details["tool_calls"] = [
            item
            for item in getattr(result, "output", None) or ()
            if getattr(item, "type", None) not in ("message", "reasoning")
        ]
        details["finish_reason"] = getattr(result, "status", None)
        details["tokens"] = {
            "input": getattr(usage, "input_tokens", None),
            "output": getattr(usage, "output_tokens", None),
        }
    return details


def _chat_tool_call(call):
    part = getattr(call, "function", None) or getattr(call, "custom", None)
    return {
        "id": getattr(call, "id", None),
        "name": getattr(part, "name", None),
        "input": getattr(part, "arguments", getattr(part, "input", None)),
    }


class _Collector:
    """Put a streamed answer back together."""

    def __init__(self):
        self.details: Dict[str, Any] = {}
        self.text: Dict[int, str] = {}
        self.calls: Dict[Any, Dict[str, Any]] = {}
        self.reasons: Dict[int, str] = {}
        self.final = None

    def add(self, item):
        response = getattr(item, "response", None)
        if response is not None and getattr(item, "type", "") in (
            "response.completed",
            "response.incomplete",
            "response.failed",
        ):
            self.final = response
        elif getattr(item, "type", "") == "response.output_text.delta":
            self.text[0] = self.text.get(0, "") + item.delta
        for name, source in (("model", "model"), ("response_id", "id")):
            if getattr(item, source, None):
                self.details[name] = getattr(item, source)
        usage = getattr(item, "usage", None)
        if usage is not None:
            self.details["tokens"] = {
                "input": getattr(usage, "prompt_tokens", None),
                "output": getattr(usage, "completion_tokens", None),
            }
        for choice in getattr(item, "choices", None) or ():
            if choice.finish_reason:
                self.reasons[choice.index] = choice.finish_reason
            delta = choice.delta
            if delta is None:
                continue
            for piece in (delta.content, getattr(delta, "refusal", None)):
                if piece:
                    self.text[choice.index] = self.text.get(choice.index, "") + piece
            for part in delta.tool_calls or ():
                call = self.calls.setdefault(
                    (choice.index, part.index), {"id": None, "name": "", "input": ""}
                )
                call["id"] = part.id or call["id"]
                if part.function is not None:
                    call["name"] += part.function.name or ""
                    call["input"] += part.function.arguments or ""

    def result(self) -> Dict[str, Any]:
        if self.final is not None:
            return _answer(self.final)
        texts = [self.text[index] for index in sorted(self.text)]
        return {
            **self.details,
            "output": texts[0] if len(texts) == 1 else texts or None,
            "tool_calls": list(self.calls.values()),
            "finish_reason": list(self.reasons.values()),
        }


def _finish(trail, run, provider, trace, collector, error=None, stopped=False):
    # The stream can be read after the traced function has returned.
    details = {"provider": provider, **collector.result(), "streamed": True}
    if error is not None or stopped:
        details["incomplete"] = True
    trail.write(run, "agent_response", details, langsmith_trace=trace)
    if error is not None:
        _write_error(trail, run, error, trace)


def _watch(items, trail, run, provider, trace):
    collector = _Collector()
    try:
        for item in items:
            collector.add(item)
            yield item
    except GeneratorExit:
        _finish(trail, run, provider, trace, collector, stopped=True)
        raise
    except Exception as error:
        _finish(trail, run, provider, trace, collector, error)
        raise
    _finish(trail, run, provider, trace, collector)


async def _watch_async(items, trail, run, provider, trace):
    collector = _Collector()
    try:
        async for item in items:
            collector.add(item)
            yield item
    except (GeneratorExit, asyncio.CancelledError):
        # Awaiting is not allowed while an async generator closes.
        _finish(trail, run, provider, trace, collector, stopped=True)
        raise
    except Exception as error:
        await _in_thread(_finish, trail, run, provider, trace, collector, error)
        raise
    await _in_thread(_finish, trail, run, provider, trace, collector)
