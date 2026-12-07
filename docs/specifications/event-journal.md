# Event journal Phase 1

The Python SDK accepts explicitly recorded observations, decisions, actions and
other externally observable events. The trusted application binds a journal
handle to a tenant and agent. A stream is scoped by tenant, agent and stream ID.
Event IDs are reserved within that scope's tenant and agent. Session IDs can vary
within a stream and default neither the tenant nor agent.

An atomic batch appends new events and returns their assigned ordering. An
identical replay returns the original event. Reusing an ID with different
content fails the batch. Stream sequence follows committed insertion order,
and historical timelines sort by UTC event timestamp and ingestion position.

Historical queries are scoped, bounded, parameterized, and offer chronological
pagination. Full-text input is plain terms. Causation follows visible links
within the scoped journal. Context reconstruction returns structured untrusted
data within a byte limit. Governance removes event content and its index entry
and retains an audit record and reserved identifiers.

Legacy clients continue using the existing manager and memory stores. The
journal has its own additive schema migration and separate data file.
