"""
LangChain integration for Agent Memory OS

MemoryMiddleware adds long-term memory to agents built with create_agent, and
needs LangChain 1.1 or later. AuditCallbackHandler records what agents and
graphs do. The other classes extend LangChain's older chains
and AgentExecutor, which LangChain 1.0 moved to the langchain-classic package.
"""

from importlib import import_module

_EXPORTS = {
    "AuditCallbackHandler": ".audit",
    "MemoryMiddleware": ".middleware",
    "MemoryChain": ".memory_chain",
    "MemoryTool": ".memory_tool",
    "MemoryCallbackHandler": ".memory_callback",
    "MemoryAwareAgent": ".memory_agent",
}

__all__ = list(_EXPORTS)


def __getattr__(name):
    # Load each class on first use, so one missing package affects only the
    # classes that need it.
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(_EXPORTS[name], __name__), name)
    globals()[name] = value
    return value
