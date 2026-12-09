"""Exercise resource organization against PostgreSQL, including tenant boundaries."""
from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Membership, Team, User


@pytest.fixture
def workspace():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration checks")
    # Each test gets a separate schema, including all constraints and indexes.
    schema = "knowledge_test_" + uuid.uuid4().hex
    admin = create_async_engine(url, poolclass=NullPool)
    from sqlalchemy import text

    async def create_schema():
        async with admin.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))

    asyncio.run(create_schema())
    engine = create_async_engine(url, poolclass=NullPool, connect_args={"server_settings": {"search_path": schema}})
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    user_id, other_id, viewer_id, team_id, other_team_id = [uuid.uuid4() for _ in range(5)]
    actor = {"id": user_id}

    async def setup():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as db:
            db.add_all([User(id=i, email=f"{i}@example.test", password_hash="unused") for i in [user_id, other_id, viewer_id]])
            await db.flush()
            db.add_all([Team(id=team_id, name="Team A", slug="team-a", created_by_id=user_id), Team(id=other_team_id, name="Team B", slug="team-b", created_by_id=other_id)])
            await db.flush()
            db.add_all([Membership(team_id=team_id, user_id=user_id, role="owner"), Membership(team_id=team_id, user_id=viewer_id, role="viewer"), Membership(team_id=other_team_id, user_id=other_id, role="owner")])
            await db.commit()

    asyncio.run(setup())

    async def db_override():
        async with sessions() as db:
            yield db

    async def user_override():
        async with sessions() as db:
            return await db.get(User, actor["id"])

    old = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_current_user] = user_override
    client = TestClient(app)
    base = f"/api/teams/{team_id}"
    try:
        yield client, base, actor, {"owner": user_id, "other": other_id, "viewer": viewer_id, "other_team": other_team_id}
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(old)
        async def teardown():
            async with admin.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            await engine.dispose()
            await admin.dispose()
        asyncio.run(teardown())


def resource(client, base, name="Runbook", **fields):
    response = client.post(base + "/nodes", json={"name": name, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def collection(client, base, name="Home lab"):
    response = client.post(base + "/collections", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def test_optional_many_to_many_collections_and_safe_deletion(workspace):
    client, base, _, _ = workspace
    node = resource(client, base, kind="document", summary="Useful on its own")
    assert client.get(base + "/collections", params={"node_id": node["id"]}).json() == []
    groups = [collection(client, base, name) for name in ["Home lab", "Operations"]]
    for group in groups:
        endpoint = f'{base}/collections/{group["id"]}/nodes/{node["id"]}'
        assert client.put(endpoint).status_code == 204
        assert client.put(endpoint).status_code == 204
        assert client.get(f'{base}/collections/{group["id"]}').json()["resource_count"] == 1
    assert len(client.get(base + "/collections", params={"node_id": node["id"]}).json()) == 2
    assert client.delete(f'{base}/collections/{groups[0]["id"]}').status_code == 204
    assert client.get(f'{base}/nodes/{node["id"]}').status_code == 200
    assert len(client.get(base + "/collections", params={"node_id": node["id"]}).json()) == 1
    assert client.delete(f'{base}/nodes/{node["id"]}').status_code == 204
    assert client.get(f'{base}/collections/{groups[1]["id"]}').json()["resource_count"] == 0


def test_links_are_bidirectional_idempotent_and_cleaned_on_delete(workspace):
    client, base, _, _ = workspace
    device, doc = resource(client, base, "NAS"), resource(client, base, "Backups", kind="document")
    left, right = device["id"], doc["id"]
    assert client.put(f"{base}/nodes/{left}/links/{right}").status_code == 204
    assert client.put(f"{base}/nodes/{right}/links/{left}").status_code == 204
    assert [n["id"] for n in client.get(f"{base}/nodes/{left}/links").json()] == [right]
    assert [n["id"] for n in client.get(f"{base}/nodes/{right}/links").json()] == [left]
    assert client.put(f"{base}/nodes/{left}/links/{left}").status_code == 400
    assert client.delete(f"{base}/nodes/{right}/links/{left}").status_code == 204
    assert client.get(f"{base}/nodes/{left}/links").json() == []
    client.put(f"{base}/nodes/{left}/links/{right}")
    client.delete(f"{base}/nodes/{right}")
    assert client.get(f"{base}/nodes/{left}/links").json() == []


def test_cross_team_resources_and_collections_are_not_exposed(workspace):
    client, base, actor, ids = workspace
    own = resource(client, base)
    own_group = collection(client, base)
    actor["id"] = ids["other"]
    other_base = f'/api/teams/{ids["other_team"]}'
    foreign = resource(client, other_base)
    group = collection(client, other_base)
    actor["id"] = ids["owner"]
    assert client.get(other_base + "/collections").status_code == 404
    assert client.get(f'{base}/collections/{group["id"]}').status_code == 404
    assert client.get(base + "/nodes", params={"collection_id": group["id"]}).status_code == 404
    assert client.get(base + "/nodes/browse", params={"exclude_collection_id": group["id"]}).status_code == 404
    assert client.put(f'{base}/collections/{own_group["id"]}/nodes/{foreign["id"]}').status_code == 404
    assert client.put(f'{base}/collections/{group["id"]}/nodes/{own["id"]}').status_code == 404
    assert client.put(f'{base}/nodes/{own["id"]}/links/{foreign["id"]}').status_code == 404
    assert client.get(f'{base}/nodes/{foreign["id"]}/links').status_code == 404


def test_viewer_can_read_but_cannot_curate(workspace):
    client, base, actor, ids = workspace
    node, related = resource(client, base), resource(client, base, "Another")
    group = collection(client, base)
    actor["id"] = ids["viewer"]
    assert client.get(base + "/collections").status_code == 200
    assert client.get(f'{base}/nodes/{node["id"]}/links').status_code == 200
    assert client.post(base + "/collections", json={"name": "Forbidden"}).status_code == 403
    assert client.put(f'{base}/collections/{group["id"]}', json={"name": "Forbidden"}).status_code == 403
    for method in [client.put, client.delete]:
        assert method(f'{base}/collections/{group["id"]}/nodes/{node["id"]}').status_code == 403
        assert method(f'{base}/nodes/{node["id"]}/links/{related["id"]}').status_code == 403
    assert client.delete(f'{base}/collections/{group["id"]}').status_code == 403
    assert client.patch(f'{base}/nodes/{node["id"]}', json={"summary": "Forbidden"}).status_code == 403


def test_search_dates_and_resource_scopes(workspace):
    client, base, _, _ = workspace
    date = "2026-09-23T09:15:00-04:00"
    doc = resource(client, base, "Recovery", kind="document", summary="Restore snapshots", notes="Keep the recovery keys offline", tags=["Storage"], document_updated_at=date)
    device = resource(client, base, "NAS", kind="device")
    group = collection(client, base)
    client.put(f'{base}/collections/{group["id"]}/nodes/{doc["id"]}')
    for query in ["snapshots", "offline", "Storage"]:
        assert [r["id"] for r in client.get(base + "/nodes", params={"q": query}).json()] == [doc["id"]]
    assert [r["id"] for r in client.get(base + "/nodes", params={"scope": "inventory"}).json()] == [device["id"]]
    assert [r["id"] for r in client.get(base + "/nodes", params={"scope": "knowledge", "collection_id": group["id"]}).json()] == [doc["id"]]
    available = client.get(
        base + "/nodes/browse", params={"scope": "all", "exclude_collection_id": group["id"]},
    ).json()
    assert (available["total"], [n["id"] for n in available["nodes"]]) == (1, [device["id"]])
    updated = client.patch(f'{base}/nodes/{doc["id"]}', json={"summary": "Edited summary"}).json()
    assert datetime.fromisoformat(updated["document_updated_at"]) == datetime.fromisoformat(doc["document_updated_at"])
    assert updated["notes"] == doc["notes"]
    # A saved document does not become a stale infrastructure node.
    assert doc["id"] not in [r["id"] for r in client.get(base + "/nodes/stale-review").json()["nodes"]]


def test_inventory_browse_export_and_archive_share_filters(workspace):
    client, base, actor, ids = workspace
    device = resource(client, base, "Edge router", hostname="router.test", tags=["network", "primary", "network"])
    service = resource(client, base, "DNS", kind="service", hostname="dns.test", tags=["network", "primary"])
    note = resource(client, base, "Setup", kind="document", hostname="wiki.test", tags=["network", "primary"])
    site = resource(client, base, "Equipment room", kind="site", tags=["network", "primary"])
    ignored = resource(client, base, "VPN", hostname="vpn.test", tags=["network", "primary"])
    retired = resource(client, base, "Old switch", hostname="old.test", tags=["network", "primary"])
    resource(client, base, "Different subnet", hostname="switch.test", tags=["network"])
    for current, state in [(ignored, "ignored"), (retired, "retired")]:
        result = client.post(
            base + "/nodes/stale-review/decide",
            json={"node_ids": [current["id"]], "lifecycle_status": state},
        )
        assert result.json() == {"affected": 1}

    filters = [("tags", "network"), ("tags", "primary"), ("limit", 2)]
    endpoint = base + "/nodes/browse"
    response = client.get(endpoint, params=filters)
    assert response.status_code == 200, response.text
    first = response.json()
    assert first["total"] == first["page_total"] == 3
    assert first["next_offset"] == 2
    second = client.get(endpoint, params=filters + [("offset", 2)]).json()
    assert second["next_offset"] is None
    assert {n["id"] for n in first["nodes"] + second["nodes"]} == {
        device["id"], service["id"], site["id"],
    }
    assert first["facets"]["kinds"] == [
        {"value": "device", "count": 1},
        {"value": "service", "count": 1},
        {"value": "site", "count": 1},
    ]
    assert first["facets"]["tags"] == [
        {"value": "network", "count": 4}, {"value": "primary", "count": 3},
    ]
    assert client.get(endpoint, params=filters + [("offset", 100)]).json()["nodes"] == []
    assert client.get(endpoint, params=filters + [("offset", 100)]).json()["total"] == 3
    export = client.get(
        endpoint + "/export/ansible",
        params=filters + [("group_roots", "true"), ("offset", 100), ("groups", "tag")],
    ).json()
    assert set(export["_meta"]["hostvars"]) == {"router.test", "dns.test"}
    assert export["all"]["children"] == ["tag_network", "tag_primary"]
    assert export["_nodebyte_skipped"] == 1
    assert note["id"] in [n["id"] for n in client.get(base + "/nodes").json()]

    archived = filters + [("lifecycle_status", "ignored"), ("lifecycle_status", "retired")]
    assert {n["id"] for n in client.get(endpoint, params=archived).json()["nodes"]} == {
        ignored["id"], retired["id"],
    }
    actor["id"] = ids["viewer"]
    assert client.post(
        base + "/nodes/stale-review/decide",
        json={"node_ids": [retired["id"]], "lifecycle_status": "active"},
    ).status_code == 403
    actor["id"] = ids["owner"]
    assert client.post(
        base + "/nodes/stale-review/decide",
        json={"node_ids": [retired["id"]], "lifecycle_status": "active"},
    ).json() == {"affected": 1}
    assert {n["id"] for n in client.get(endpoint, params=archived).json()["nodes"]} == {ignored["id"]}
    assert client.get(endpoint, params=filters).json()["total"] == 4


def test_grouped_browse_and_parent_search_page_large_inventory(workspace):
    client, base, actor, ids = workspace
    parent = resource(client, base, "Lab core")
    child = resource(client, base, "DNS resolver", parent_node_id=parent["id"])
    grandchild = resource(client, base, "Resolver dashboard", parent_node_id=child["id"])
    for index in range(201):
        resource(client, base, f"Fixture device {index:03}")

    browse = base + "/nodes/browse"
    first = client.get(browse, params={"group_roots": True, "limit": 200}).json()
    assert (first["total"], first["page_total"], first["next_offset"]) == (204, 202, 200)
    second = client.get(browse, params={"group_roots": True, "limit": 200, "offset": 200}).json()
    assert second["next_offset"] is None
    assert len({row["id"] for row in first["nodes"] + second["nodes"]}) == 202
    assert next(row for row in second["nodes"] if row["id"] == parent["id"])["child_count"] == 1
    children = client.get(browse, params={"parent_id": parent["id"], "limit": 1}).json()
    assert children["total"] == 1 and children["next_offset"] is None
    assert [(n["id"], n["child_count"], n["parent_name"]) for n in children["nodes"]] == [
        (child["id"], 1, "Lab core"),
    ]
    matches = client.get(browse, params={"group_roots": True, "q": "DNS"}).json()
    assert [(n["id"], n["parent_name"]) for n in matches["nodes"]] == [(child["id"], "Lab core")]

    eligible = base + "/nodes/parent-options"
    assert [n["id"] for n in client.get(eligible, params={"q": "Lab core"}).json()["nodes"]] == [parent["id"]]
    assert client.get(eligible, params={"q": "resolver", "node_id": parent["id"]}).json()["total"] == 0
    assert client.get(eligible, params={"node_id": grandchild["id"]}).json()["total"] == 203
    actor["id"] = ids["other"]
    assert client.get(eligible).status_code == 404
    assert client.get(browse).status_code == 404


def test_stats_match_inventory_scope_and_tolerate_malformed_ip_metadata(workspace):
    client, base, _, _ = workspace
    resource(client, base, "DNS", kind="service", tags=["lab", "lab"], meta={"ips": [
        {"network": "192.0.2.0/24", "family": "inet"},
        {"network": "192.0.2.0/24", "family": "inet"},
        "invalid entry",
    ]})
    resource(client, base, "Edge router", tags=["lab"], meta={"ips": {"unexpected": True}})
    resource(client, base, "Wiki", kind="document", tags=["wiki"], meta={"ips": None})
    archived = resource(client, base, "Old router", tags=["archive"], meta={
        "ips": [{"network": "2001:db8::/64", "family": "inet6"}],
    })
    assert client.post(
        base + "/nodes/stale-review/decide",
        json={"node_ids": [archived["id"]], "lifecycle_status": "retired"},
    ).status_code == 200

    response = client.get(base + "/nodes/stats", params={"scope": "inventory", "lifecycle_status": "active"})
    assert response.status_code == 200, response.text
    stats = response.json()
    assert stats["total"] == client.get(base + "/nodes/browse").json()["total"] == 2
    assert stats["by_kind"] == {"device": 1, "service": 1}
    assert stats["last_seen"] == {"last_24h": 0, "last_7d": 0, "last_30d": 0, "never": 2}
    assert stats["top_tags"] == [{"tag": "lab", "count": 2}]
    assert stats["ip_segments"] == [{"segment": "192.0.2.0/24", "node_count": 1, "address_count": 2}]
    assert stats["ip_family_nodes"] == {"inet": 1}
    legacy = client.get(base + "/nodes/stats").json()
    assert legacy["total"] == 4 and legacy["ip_family_nodes"] == {"inet": 1, "inet6": 1}


def test_ansible_export_preserves_literal_hostnames_and_deduplicates_tag_groups(workspace):
    client, base, _, _ = workspace
    first = resource(client, base, "First device", hostname="router.test", tags=["Lab", "lab"])
    second = resource(client, base, "Second device", hostname="router.test")
    literal = f'router.test_{first["id"][:8]}'
    third = resource(client, base, "Third device", hostname=literal)
    response = client.get(base + "/nodes/browse/export/ansible")
    assert response.status_code == 200, response.text
    export = response.json()
    hosts = export["_meta"]["hostvars"]
    assert {h: data["nodebyte_id"] for h, data in hosts.items()} == {
        literal: third["id"],
        "router.test": second["id"],
        f"{literal}_2": first["id"],
    }
    assert export["tag_lab"]["hosts"] == [f"{literal}_2"]


def test_exact_resource_identity_ranks_before_content_and_fresh_manual_asset_is_not_stale(workspace):
    client, base, _, _ = workspace
    resource(client, base, "Manual laptop")
    old = resource(client, base, "Monitored old laptop")
    seen = datetime.now(timezone.utc) - timedelta(days=90)
    assert client.patch(
        f'{base}/nodes/{old["id"]}', json={"last_seen_at": seen.isoformat()},
    ).status_code == 200
    stale = client.get(base + "/nodes/stale-review").json()["nodes"]
    assert [n["id"] for n in stale] == [old["id"]]

    runbook = resource(client, base, "Network recovery", kind="document", url="https://example.test/100%")
    partial = resource(client, base, "Network recovery meeting", kind="channel")
    content = resource(client, base, "Printer help", kind="link", notes="See Network recovery")
    params = {"q": "NETWORK recovery", "scope": "all"}
    result = client.get(base + "/nodes/browse", params=params)
    assert result.status_code == 200, result.text
    assert [n["id"] for n in result.json()["nodes"]] == [runbook["id"], partial["id"], content["id"]]
    assert client.get(base + "/nodes", params={"q": "NETWORK recovery"}).json()[0]["id"] == runbook["id"]
    assert [n["id"] for n in client.get(
        base + "/nodes/browse", params={"scope": "all", "q": "100%"},
    ).json()["nodes"]] == [runbook["id"]]


def test_collection_validation_and_pagination(workspace):
    client, base, _, _ = workspace
    assert client.post(base + "/collections", json={"name": "   "}).status_code == 422
    for name in ["Gamma", "Alpha", "Beta"]:
        collection(client, base, name)
    assert [c["name"] for c in client.get(base + "/collections", params={"limit": 1, "offset": 1}).json()] == ["Beta"]
