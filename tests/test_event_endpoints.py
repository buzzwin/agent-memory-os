import asyncio

from fastapi import Header, HTTPException
from fastapi.testclient import TestClient

from agent_memory_sdk.api.server import create_app
from agent_memory_sdk.events import SQLiteEventJournal
from agent_memory_sdk.events.endpoints import EventEndpointAccess
from agent_memory_sdk.events.projections import ProjectionDefinition, ProjectionDocument
from agent_memory_sdk.integrations.mcp.event_server import create_event_mcp_server
from tests.test_events import draft


def access(path, tenant, *, write=False):
    store = SQLiteEventJournal(
        path, tenant_id=tenant, agent_id="agent", may_redact=write
    )
    return EventEndpointAccess(
        store,
        may_append=write,
        redaction_actor="operator" if write else None,
        projectors=(
            {
                "copy": (
                    ProjectionDefinition(name="copy", algorithm="copy", version=1),
                    lambda event: ProjectionDocument(
                        kind="fact", content=event.payload
                    ),
                )
            }
            if write
            else {}
        ),
        compare=(lambda: {"trials": 1}) if write else None,
        metrics=(lambda: {"count": 2}) if write else None,
        retention_policies={"expired": lambda: {"redacted": 0}} if write else {},
    )


def test_rest_event_routes_are_opt_in_and_scope_operations(tmp_path):
    path = tmp_path / "journal.sqlite"
    owner, outsider = access(path, "owner", write=True), access(path, "other")

    def authorize(authorization: str = Header(default="")):
        scopes = {"Bearer writer": owner, "Bearer outsider": outsider}
        if authorization not in scopes:
            raise HTTPException(401, "missing authorization")
        return scopes[authorization]

    db = str(tmp_path / "legacy.sqlite")
    assert "/v2/events" not in create_app(db).openapi()["paths"]
    app = create_app(db, event_authorization=authorize)
    writer = {"Authorization": "Bearer writer"}
    other = {"Authorization": "Bearer outsider"}
    first = draft("one").model_dump(mode="json")
    second = draft("two", causation_id="one").model_dump(mode="json")
    with TestClient(app) as client:
        assert client.get("/v2/events/one").status_code == 401
        assert client.post("/v2/events", json=first, headers=other).status_code == 403
        assert (
            client.post(
                "/v2/events", json={**first, "tenant_id": "other"}, headers=writer
            ).status_code
            == 422
        )
        assert (
            client.post("/v2/events", json=first, headers=writer).json()["sequence"]
            == 1
        )
        batch = client.post("/v2/events/batch", json=[first, second], headers=writer)
        assert [event["sequence"] for event in batch.json()] == [1, 2]
        assert (
            client.post(
                "/v2/events", json={**first, "payload": {}}, headers=writer
            ).status_code
            == 409
        )
        assert client.get("/v2/events/one", headers=other).status_code == 404
        assert (
            client.get("/v2/events/one", headers=writer).json()["tenant_id"] == "owner"
        )
        trace = client.get("/v2/events/two/causation", headers=writer).json()
        assert [event["event_id"] for event in trace] == ["two", "one"]
        assert (
            len(
                client.post(
                    "/v2/events/search", json={"text": "coffee"}, headers=writer
                ).json()["events"]
            )
            == 2
        )
        assert (
            len(
                client.post("/v2/events/timeline", json={}, headers=writer).json()[
                    "events"
                ]
            )
            == 2
        )
        context = client.post("/v2/events/context", json={}, headers=writer).json()
        assert context["trust"] == "untrusted"
        retrieved = client.post(
            "/v2/memory/search", json={"text": "coffee"}, headers=writer
        ).json()
        assert retrieved["strategy"] == "event_history"
        assert (
            client.post("/v2/projections/copy/build", headers=other).status_code == 404
        )
        assert (
            client.post("/v2/projections/copy/build", headers=writer).json()[
                "generated"
            ]
            == 2
        )
        assert (
            client.post("/v2/projections/copy/rebuild", headers=writer).json()[
                "generated"
            ]
            == 2
        )
        assert client.post("/v2/memory/compare", headers=writer).json() == {"trials": 1}
        assert client.get("/v2/memory/metrics", headers=writer).json() == {"count": 2}
        assert (
            client.post("/v2/retention/expired/apply", headers=other).status_code == 404
        )
        assert client.post("/v2/retention/expired/apply", headers=writer).json() == {
            "redacted": 0
        }
        assert (
            client.post(
                "/v2/events/one/redact", json={"reason": "privacy"}, headers=other
            ).status_code
            == 403
        )
        assert client.post(
            "/v2/events/one/redact", json={"reason": "privacy"}, headers=writer
        ).json() == {"redacted": True}
        assert client.get("/v2/events/one", headers=writer).status_code == 404


def test_mcp_only_advertises_authorized_tools_and_scopes_results(tmp_path):
    path = tmp_path / "journal.sqlite"
    owner, outsider = access(path, "owner", write=True), access(path, "other")

    async def exercise():
        writer = create_event_mcp_server(owner)
        reader = create_event_mcp_server(outsider)
        assert {"append_event", "apply_retention_policy"} <= {
            tool.name for tool in await writer.list_tools()
        }
        names = {tool.name for tool in await reader.list_tools()}
        assert "search_events" in names
        assert (
            not {
                "append_event",
                "redact_event",
                "rebuild_projection",
                "compare_memory_strategies",
            }
            & names
        )

        result = await writer.call_tool(
            "append_event", {"event": draft("one").model_dump(mode="json")}
        )
        assert not getattr(result, "isError", False)
        assert owner.journal.get_event("one").tenant_id == "owner"
        await reader.call_tool("search_events", {"query": {"text": "coffee"}})
        assert outsider.journal.get_event("one") is None
        result = await writer.call_tool(
            "redact_event", {"event_id": "one", "request": {"reason": "privacy"}}
        )
        assert not getattr(result, "isError", False)
        assert owner.journal.get_event("one") is None

    asyncio.run(exercise())
