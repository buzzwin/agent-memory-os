#!/usr/bin/env python3
"""
Setup script for Agent Memory OS

A comprehensive memory layer for AI agents providing persistent, semantic + episodic memory
that spans time, tools, and multi-agent systems.
"""

from pathlib import Path
from runpy import run_path
from setuptools import find_packages, setup

ROOT = Path(__file__).parent
version = run_path(str(ROOT / "agent_memory_sdk" / "_version.py"))["__version__"]
long_description = (ROOT / "README.md").read_text(encoding="utf-8")

legacy = ["numpy>=1.21.0", "python-dotenv>=1.0.0"]
postgresql = ["psycopg2-binary>=2.9.0"]
extras_require = {
    "audit": ["cryptography>=42"],
    "journal": postgresql,
    "legacy": legacy,
    "langchain": legacy
    + [
        "langchain>=1.1.0",
        "langchain-classic>=1.0.0",
    ],
    "langgraph": legacy + ["langgraph>=1.0.2"],
    "openai-agents": legacy + ["openai-agents>=0.18.1"],
    "claude-agent-sdk": legacy + ["claude-agent-sdk>=0.2.101"],
    "crewai": legacy + ["crewai>=1.12.2"],
    "pinecone": legacy + ["pinecone>=7.0.0"],
    "postgresql": postgresql + legacy,
    "api": legacy
    + [
        "fastapi>=0.104.0",
        "uvicorn[standard]>=0.24.0",
        "httpx>=0.24.0",
        "aiohttp>=3.8.0",
        "requests>=2.28.0",
    ],
    "mcp": legacy + ["mcp>=1.22.0"],
}
extras_require["all"] = sorted(
    {
        dep
        for name, deps in extras_require.items()
        # CrewAI needs older openai and mcp packages than the others allow, and
        # the Claude Agent SDK is large because it includes Claude Code.
        if name not in ("crewai", "claude-agent-sdk")
        for dep in deps
    }
)
extras_require["dev"] = extras_require["all"] + [
    "pytest>=7.0.0",
    "pytest-asyncio>=0.21.0",
    "pytest-cov>=4.0.0",
    "black>=23.0.0",
    "flake8>=6.0.0",
    "mypy>=1.0.0",
    "build>=1",
    "twine>=4",
]

setup(
    name="agentic-memory-os",
    version=version,
    author="Agent Memory OS Contributors",
    author_email="contributors@agent-memory-os.dev",
    description="A comprehensive memory layer for AI agents providing persistent, semantic + episodic memory",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/buzzwin/agent-memory-os",
    project_urls={
        "Bug Tracker": "https://github.com/buzzwin/agent-memory-os/issues",
        "Documentation": "https://github.com/buzzwin/agent-memory-os#readme",
        "Source Code": "https://github.com/buzzwin/agent-memory-os",
    },
    packages=find_packages(
        include=("agent_memory_sdk", "agent_memory_sdk.*", "benchmarks")
    ),
    py_modules=["run_tests"],
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Intended Audience :: Science/Research",
        "License :: OSI Approved :: Apache Software License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Scientific/Engineering :: Artificial Intelligence",
        "Topic :: Software Development :: Libraries :: Python Modules",
        "Topic :: Software Development :: Libraries :: Application Frameworks",
        "Framework :: FastAPI",
    ],
    python_requires=">=3.8",
    install_requires=["pydantic>=2.0.0"],
    extras_require=extras_require,
    include_package_data=True,
    package_data={
        "agent_memory_sdk": [
            "api/static/*",
            "api/static/*/*",
        ],
    },
    entry_points={
        "console_scripts": [
            "agent-memory-api=agent_memory_sdk.api.server:main",
            "agent-memory-audit=agent_memory_sdk.events.cli:main",
            "agent-memory-mcp=agent_memory_sdk.integrations.mcp.memory_mcp_server:main",
            "agent-memory-test=run_tests:main",
        ],
    },
    keywords=[
        "ai",
        "agents",
        "memory",
        "langchain",
        "langgraph",
        "pinecone",
        "postgresql",
        "vector-search",
        "semantic-memory",
        "episodic-memory",
        "machine-learning",
        "artificial-intelligence",
    ],
    platforms=["any"],
    zip_safe=False,
)
