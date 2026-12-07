# PyPI distribution

This repository’s distribution is `agentic-memory-os`. Its Python namespace is
`agent_memory_sdk`. The similarly named `agent-memory-os` PyPI project belongs
to a different upstream repository.

## Build and verify

Create an isolated environment and install build dependencies with
`python -m pip install build twine`. Run `python -m build` and
`python -m twine check --strict dist/*`. Release versions come from
`agent_memory_sdk/_version.py`.

The base package depends on Pydantic and uses Python’s SQLite module.
`[journal]` adds the PostgreSQL driver. Legacy memory and framework
integrations have separate extras, and development tools are in `[dev]`.

## First release

Register a [pending Trusted Publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
in the PyPI account that will own the package.

| Setting | Value |
| --- | --- |
| PyPI project name | `agentic-memory-os` |
| GitHub owner | `buzzwin` |
| Repository | `agent-memory-os` |
| Workflow filename | `publish-pypi.yml` |
| GitHub environment | `pypi` |

Once the publisher is registered, run the **Publish to PyPI** workflow from
`main`. It builds the distributions, checks the metadata, smoke-tests the slim
wheel, and uploads using GitHub’s short-lived identity. Verify the published
version with `python -m pip index versions agentic-memory-os`.

After publication, install with
`python -m pip install 'agentic-memory-os[journal]==2.0.0'`. The repository
README provides an install command that works directly from GitHub.
