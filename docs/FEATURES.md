# What does Agent Memory OS do?

Agent Memory OS gives AI agents a place to save information and find it again in
a later session. For example, a support agent can look up a customer’s earlier
request, see when it changed, and find the message that confirms the change.

## What you can do with it

- **Save facts and past interactions.** Store a preference, a conversation note,
  or a task outcome, then find it by text, agent, session, or date.
- **Record what actually happened.** The V2 event journal keeps original
  messages, tool results, decisions, and corrections. You can search the
  record, read it in order, or follow the events that led to a decision.
- **Choose how the agent looks things up.** Semantic memory searches saved
  notes. Event history searches the original records. Hybrid search combines
  both and can check whether a note’s linked source is still available.
- **Build views you can regenerate.** An app can turn recorded events into
  summaries or other useful views. If an authorized operator redacts the
  original event, its searchable content and linked SQL views are removed.
- **Compare the approaches.** The included synthetic benchmark runs the same
  tasks through all three strategies and reports verified outcomes, lookup
  time, and optional cost estimates.

## How to use it

Use the Python SDK from your app, or enable the V2 REST or MCP endpoints.
Your application controls who can access each tenant’s and agent’s journal.
The journal can run locally with SQLite or connect to PostgreSQL. Recording
and searching original events works offline without an AI model.

From the repo root, with the dependencies installed, run
`python -m examples.event_journal_demo` to record and find an event locally.

[Main README](../README.md) · [V2 endpoint guide](specifications/event-endpoints.md) ·
[Benchmark guide](benchmarks/README.md)
