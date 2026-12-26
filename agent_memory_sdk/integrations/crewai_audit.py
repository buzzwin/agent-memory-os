"""Record what CrewAI crews do."""

import asyncio
import copy
import functools
import logging
from contextlib import nullcontext
from contextvars import ContextVar
from typing import Any, Dict, List, Optional, Tuple

try:
    from crewai import BaseLLM, Crew
    from crewai.hooks import (
        get_after_tool_call_hooks,
        get_before_tool_call_hooks,
        register_after_tool_call_hook,
        register_before_tool_call_hook,
    )
    from crewai.utilities.llm_utils import create_llm
except ImportError as error:
    raise ImportError(
        f"audit_crew needs CrewAI 1.12.2 or later: pip install -U crewai ({error})"
    ) from error

from ..events.audit import AuditTrail, Run

logger = logging.getLogger(__name__)

# Token counts reported while a model call runs, and the tools in progress.
_USAGE: ContextVar[Optional[List[Dict[str, Any]]]] = ContextVar(
    "audit_crew_usage", default=None
)
_TOOLS: ContextVar[Tuple[Tuple[str, Any, Optional[str]], ...]] = ContextVar(
    "audit_crew_tools", default=()
)


class _CrewAudit:
    """What the parts of one audited crew share."""

    def __init__(self, trail: AuditTrail):
        self.trail = trail
        self.error: Optional[Exception] = None

    def run(self) -> Run:
        return self.trail.current_run()

    def raise_error(self) -> None:
        error, self.error = self.error, None
        if error is not None:
            raise error


def audit_crew(crew: Crew, trail: AuditTrail) -> Crew:
    """
    Record a crew's model and tool calls to an audit trail

    Call this once the crew is built. It changes the crew you pass in and
    returns it::

        crew = audit_crew(Crew(agents=[...], tasks=[...]), trail)
        crew.kickoff()

    Each kickoff is one run, or part of the ``trail.run()`` around it.
    """
    if hasattr(type(crew), "_audit"):
        raise ValueError("This crew is already audited")
    audit = _CrewAudit(trail)
    done: Dict[int, Any] = {}

    def audited(model):
        if model is None or model is False:
            return model
        if id(model) not in done:
            # A copy, so that a model shared with another crew is left alone.
            llm = model if isinstance(model, BaseLLM) else create_llm(model)
            if not isinstance(llm, BaseLLM):
                raise ValueError(f"audit_crew cannot record the model {model!r}")
            # Keep the original too: its id must not be reused in this call.
            done[id(model)] = (_as_audited(copy.copy(llm), _llm_class, audit), model)
        return done[id(model)][0]

    agents = {id(agent): agent for agent in crew.agents}
    for agent in [crew.manager_agent, *(task.agent for task in crew.tasks)]:
        if agent is not None:
            agents[id(agent)] = agent
    for agent in agents.values():
        if not hasattr(agent, "llm"):
            raise ValueError(
                f"audit_crew cannot record {type(agent).__name__}, which calls its "
                "model outside CrewAI"
            )
        _replace_models(agent, ("llm", "function_calling_llm"), audited)
        _replace_models(getattr(agent, "planning_config", None), ("llm",), audited)
    names = ("manager_llm", "function_calling_llm", "planning_llm", "chat_llm")
    _replace_models(crew, names, audited)
    if crew.planning and crew.planning_llm is None:
        raise ValueError("Set planning_llm, so that the planning calls are recorded")
    _register_tool_hooks()
    return _as_audited(crew, _crew_class, audit)


def _replace_models(owner, names, audited):
    for name in names:
        if getattr(owner, name, None) is not None:
            setattr(owner, name, audited(getattr(owner, name)))


def _as_audited(item, make_class, audit):
    # A subclass keeps isinstance() true and survives CrewAI's shallow copies.
    object.__setattr__(item, "__class__", make_class(type(item), audit))
    return item


def _crew_class(base, audit):
    def in_run(audit):
        return nullcontext() if audit.trail.active_run() else audit.trail.run()

    class AuditedCrew(base):  # type: ignore
        def kickoff(self, *args, **kwargs):
            with in_run(audit):
                result = super().kickoff(*args, **kwargs)
            audit.raise_error()
            return result

        async def akickoff(self, *args, **kwargs):
            with in_run(audit):
                result = await super().akickoff(*args, **kwargs)
            audit.raise_error()
            return result

        def copy(self):
            return _as_audited(super().copy(), lambda *_: type(self), audit)

    return _named(AuditedCrew, base, audit)


def _llm_class(base, audit):
    class AuditedLLM(base):  # type: ignore
        def call(self, messages, *args, **kwargs):
            run, details = _start(audit, self, messages, args, kwargs)
            used = _USAGE.set([])
            try:
                answer = super().call(messages, *args, **kwargs)
                tokens = _tokens(_USAGE.get())
            except Exception as error:
                _fail(audit, run, error)
                raise
            finally:
                _USAGE.reset(used)
            _answer(audit, run, details, answer, tokens)
            return answer

        async def acall(self, messages, *args, **kwargs):
            run, details = await _in_thread(
                _start, audit, self, messages, args, kwargs, audit.run()
            )
            used = _USAGE.set([])
            try:
                answer = await super().acall(messages, *args, **kwargs)
                tokens = _tokens(_USAGE.get())
            except Exception as error:
                await _in_thread(_fail, audit, run, error)
                raise
            finally:
                _USAGE.reset(used)
            await _in_thread(_answer, audit, run, details, answer, tokens)
            return answer

        def _track_token_usage_internal(self, usage_data):
            reported = _USAGE.get()
            if reported is not None:
                reported.append(dict(usage_data))
            return super()._track_token_usage_internal(usage_data)

        # CrewAI wraps call() to retry it. The class below already is.
        call._crewai_rate_limit_wrapped = True  # type: ignore
        acall._crewai_rate_limit_wrapped = True  # type: ignore

    return _named(AuditedLLM, base, audit)


def _named(cls, base, audit):
    cls.__name__, cls.__qualname__ = base.__name__, base.__qualname__
    cls.__module__ = base.__module__
    type.__setattr__(cls, "_audit", audit)
    return cls


def _start(audit, llm, messages, args, kwargs, run=None):
    audit.raise_error()
    run = run or audit.run()
    # call(messages, tools, callbacks, available_functions, from_task, from_agent)
    given = dict(
        zip(("tools", "callbacks", "functions", "from_task", "from_agent"), args)
    )
    given.update(kwargs)
    details = {
        "agent": getattr(given.get("from_agent"), "role", None),
        "model": llm.model,
        "provider": getattr(llm, "provider", None),
    }
    audit.trail.write_input(run, messages, **details)
    return run, details


def _answer(audit, run, details, answer, tokens):
    text = isinstance(answer, str)
    audit.trail.write(
        run,
        "agent_response",
        {
            **details,
            "output": answer if text or not isinstance(answer, list) else None,
            "tool_calls": answer if isinstance(answer, list) else None,
            "tokens": tokens,
        },
    )


def _fail(audit, run, error):
    audit.trail.write(
        run, "error", {"error": type(error).__name__, "message": str(error)}
    )


def _tokens(reported) -> Optional[Dict[str, int]]:
    if not reported:
        return None
    return {
        kind: sum(
            next((usage[name] for name in names if usage.get(name)), 0)
            for usage in reported
        )
        for kind, names in (
            ("input", ("prompt_tokens", "input_tokens", "prompt_token_count")),
            (
                "output",
                ("completion_tokens", "output_tokens", "candidates_token_count"),
            ),
        )
    }


def _register_tool_hooks():
    # CrewAI's tool hooks are shared by every crew. These ignore the others.
    if _before_tool not in get_before_tool_call_hooks():
        register_before_tool_call_hook(_before_tool)
    if _after_tool not in get_after_tool_call_hooks():
        register_after_tool_call_hook(_after_tool)


def _audit_of(context) -> Optional[_CrewAudit]:
    return getattr(type(getattr(context.agent, "llm", None)), "_audit", None)


def _before_tool(context):
    audit = _audit_of(context)
    if audit is None:
        return None
    run = audit.run()
    try:
        event_id = audit.trail.write(
            run,
            "tool_invocation",
            {
                "agent": getattr(context.agent, "role", None),
                "tool": context.tool_name,
                "input": context.tool_input,
            },
            cause=run.last_answer_id,
        )
    except Exception as error:
        # CrewAI ignores errors here. Block the tool, then stop at the next step.
        logger.error("The audit trail could not save a tool call", exc_info=True)
        audit.error = error
        return False
    _TOOLS.set((*_TOOLS.get(), (context.tool_name, context.agent, event_id)))
    return None


def _after_tool(context):
    audit = _audit_of(context)
    if audit is None:
        return None
    started = _TOOLS.get()
    for index in range(len(started) - 1, -1, -1):
        name, agent, event_id = started[index]
        if name == context.tool_name and agent is context.agent:
            _TOOLS.set(started[:index])
            break
    else:
        return None  # it was blocked before it ran
    try:
        audit.trail.write(
            audit.run(),
            "tool_result",
            {
                "agent": getattr(context.agent, "role", None),
                "tool": context.tool_name,
                "output": context.tool_result,
            },
            cause=event_id,
        )
    except Exception as error:
        logger.error("The audit trail could not save a tool result", exc_info=True)
        audit.error = error
    return None


async def _in_thread(function, *args):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, functools.partial(function, *args))
