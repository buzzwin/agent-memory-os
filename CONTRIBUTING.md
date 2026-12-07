# Contributing

Create an isolated Python environment and install the project's requirements.
Run the full suite from the repository root with `python -m pytest -q`.
Run the journal tests with `python -m pytest tests/test_events.py -q`.

The checkout contains tracked legacy SQLite and bytecode files. Run tests in a
disposable checkout or working directory when possible. Set
`PYTHONDONTWRITEBYTECODE=1` to avoid rewriting bytecode artifacts.

Journal changes should include durable reopen and rollback coverage, verify
tenant and agent scope on every path, and document schema changes as
migrations. Use synthetic event payloads in tests and examples.
