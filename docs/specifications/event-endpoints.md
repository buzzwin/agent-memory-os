# V2 REST routes and MCP tools

REST is opt-in through `create_app(event_authorization=authorize)`. It can
also be mounted on an existing FastAPI application with
`app.include_router(create_event_router(authorize))`. The application
supplies a FastAPI dependency that verifies credentials and returns an
`EventEndpointAccess` for the authenticated tenant and agent. Return 401 for
missing or invalid credentials and 403 for a verified principal without
access to that scope. Derive scope from authorization state, not request
fields.

For MCP, pass an authorized connection's `EventEndpointAccess` to
`create_event_mcp_server` from
`agent_memory_sdk.integrations.mcp.event_server`. Run the resulting server
over stdio for a single trusted principal or isolate one instance per
authorized transport connection. Do not publish a scope-bound instance over
a shared unauthenticated transport.

| Operation | REST | MCP tool |
| --- | --- | --- |
| Record an event | `POST /v2/events` | `append_event` |
| Record a batch | `POST /v2/events/batch` | `append_events` |
| Get an event | `GET /v2/events/{event_id}` | `get_event` |
| Search events | `POST /v2/events/search` | `search_events` |
| Retrieve a timeline | `POST /v2/events/timeline` | `get_timeline` |
| Trace causes | `GET /v2/events/{event_id}/causation` | `trace_causation` |
| Reconstruct context | `POST /v2/events/context` | `reconstruct_context` |
| Search by strategy | `POST /v2/memory/search` | `search_memory` |
| Build a projection | `POST /v2/projections/{name}/build` | `build_projection` |
| Rebuild a projection | `POST /v2/projections/{name}/rebuild` | `rebuild_projection` |
| Run a registered comparison | `POST /v2/memory/compare` | `compare_memory_strategies` |
| Read registered metrics | `GET /v2/memory/metrics` | `get_memory_metrics` |
| Redact event content | `POST /v2/events/{event_id}/redact` | `redact_event` |
| Apply a registered retention policy | `POST /v2/retention/{name}/apply` | `apply_retention_policy` |

A read-only scope is the default. Append permission is explicit. Redaction
requires an authorized journal handle and a trusted operator identity supplied
by the application. Projection handlers, non-default strategies, comparisons,
metrics, and retention policies are registered per scope in
`EventEndpointAccess`. Only register bounded operations for that principal.
Retention is a hook for an application-provided policy, with no built-in
retention engine or schedule. Apply HTTP body limits, rate limits, and TLS
at the application or proxy boundary when exposing these routes remotely.

REST documents typed requests and responses through OpenAPI. MCP publishes
argument schemas through tool discovery. Historical content is untrusted and
must be handled as data by callers.
