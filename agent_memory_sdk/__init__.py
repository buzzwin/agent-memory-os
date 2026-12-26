"""Persistent memory and an opt-in event journal for agent applications."""

from importlib import import_module

from ._version import __version__
from .models import MemoryEntry, MemoryType

__author__ = "Agent Memory OS Team"

_CORE_EXPORTS = {
    "MemoryManager": ".memory",
    "SQLiteStore": ".store.sqlite_store",
    "PineconeStore": ".store.pinecone_store",
    "BaseStore": ".store.base_store",
    "StoreFactory": ".store.store_factory",
}
_OPTIONAL_EXPORTS = {
    "LANGCHAIN_AVAILABLE": (
        ".integrations.langchain",
        (
            "MemoryChain",
            "MemoryTool",
            "MemoryCallbackHandler",
            "MemoryAwareAgent",
        ),
    ),
    "LANGGRAPH_AVAILABLE": (
        ".integrations.langgraph",
        (
            "MemoryGraph",
            "MemoryState",
            "MemoryNode",
            "MemoryToolNode",
            "create_memory_tools",
        ),
    ),
    "API_AVAILABLE": (
        ".api",
        (
            "create_app",
            "MemoryAPI",
            "MemoryAPIClient",
            "AsyncMemoryAPIClient",
        ),
    ),
}
# Loaded on request like the core exports, but left out of __all__ because each
# needs an agent library. Importing one without its library says what to install.
_ON_REQUEST = {
    "MemoryMiddleware": ".integrations.langchain.middleware",
    "AgentMemory": ".integrations.agent_memory",
    "OpenAIAgentMemory": ".integrations.openai_agents",
    "CrewAIMemory": ".integrations.crewai",
    "ClaudeAgentMemory": ".integrations.claude_agent",
    "AuditCallbackHandler": ".integrations.langchain.audit",
    "AuditRunHooks": ".integrations.openai_agents_audit",
    "ClaudeAgentAudit": ".integrations.claude_agent_audit",
    "audit_crew": ".integrations.crewai_audit",
    "audit_openai": ".integrations.openai_audit",
}
__all__ = ["MemoryEntry", "MemoryType", *_CORE_EXPORTS]
for _flag, (_, _names) in _OPTIONAL_EXPORTS.items():
    __all__.extend((_flag, *_names))


def __getattr__(name):
    path = _CORE_EXPORTS.get(name) or _ON_REQUEST.get(name)
    if path:
        value = getattr(import_module(path, __name__), name)
        globals()[name] = value
        return value
    for flag, (module_path, names) in _OPTIONAL_EXPORTS.items():
        if name == flag or name in names:
            try:
                module = import_module(module_path, __name__)
                exports = {item: getattr(module, item) for item in names}
            except ImportError:
                exports = dict.fromkeys(names)
                exports[flag] = False
            else:
                exports[flag] = True
            globals().update(exports)
            return exports[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
