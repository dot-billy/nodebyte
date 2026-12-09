"""Verify the collector integrity regressions through the real API on PostgreSQL."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core.rate_limit import rate_limit_register_node, rate_limit_register_nodes_batch
from app.main import app
from test_knowledge_collections import workspace


@pytest.fixture
def collector(workspace):
    client, base, _, _ = workspace

    async def skip_rate_limit():
        pass

    app.dependency_overrides[rate_limit_register_node] = skip_rate_limit
    app.dependency_overrides[rate_limit_register_nodes_batch] = skip_rate_limit
    token = issue_token(client, base)
    return client, base, token


def issue_token(client, base, **payload):
    response = client.post(base + "/registration-tokens", json={"label": "Lab collector", **payload})
    assert response.status_code == 201, response.text
    return response.json()["token"]


def preview(client, token, records, *, source="lab", reconcile_missing=True):
    return client.post("/api/inventory-sync/preview", json={
        "token": token,
        "source_key": source,
        "source_name": "Lab",
        "source_type": "fixture",
        "reconcile_missing": reconcile_missing,
        "nodes": records,
    })


def apply(client, token, run, *, retire_missing=False):
    return client.post("/api/inventory-sync/" + run["run_id"] + "/apply", json={
        "token": token,
        "retire_missing": retire_missing,
    })


def sync(client, token, records, **kwargs):
    response = preview(client, token, records, **kwargs)
    assert response.status_code == 201, response.text
    run = response.json()
    response = apply(client, token, run)
    assert response.status_code == 200, response.text
    return run, response.json()


def nodes(client, base):
    response = client.get(base + "/nodes")
    assert response.status_code == 200, response.text
    return {row["name"]: row for row in response.json()}


def create(client, base, **payload):
    response = client.post(base + "/nodes", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def edit(client, base, record, **payload):
    response = client.patch(f"{base}/nodes/{record['id']}", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def decide(client, base, record, state):
    response = client.post(f"{base}/nodes/stale-review/decide", json={"node_ids": [record["id"]], "lifecycle_status": state})
    assert response.status_code == 200, response.text
    return client.get(f"{base}/nodes/{record['id']}").json()


def test_stable_rename_preserves_curated_content_and_same_name_document(collector):
    client, base, token = collector
    doc = create(client, base, kind="document", name="Atlas", url="https://docs.example.test", notes="Runbook")
    incoming = {
        "name": "Atlas", "hostname": "atlas.test", "external_id": "asset-42", "url": "https://atlas.test",
        "notes": "Initial collector note", "tags": ["auto"], "meta": {"os": "v1", "title": "initial"},
    }
    run, applied = sync(client, token, [incoming])
    assert run["changes"][0]["action"] == "create"
    assert applied["summary"]["created"] == 1
    listed = client.get(base + "/nodes").json()
    asset = next(node for node in listed if node["kind"] == "device")
    edit(client, base, asset, notes="Operator note", url="https://inventory.example.test", tags=["curated"],
         meta={"os": "v1", "title": "curated", "details": {"keep": True}})
    updated = {
        "name": "Atlas Gateway", "hostname": "gateway.test", "external_id": "asset-42",
        "notes": "Overwrite attempt", "url": None, "tags": ["auto", "new"],
        "meta": {"os": "v2", "title": "overwrite attempt"},
    }
    run, applied = sync(client, token, [updated])
    assert run["changes"][0]["node_id"] == asset["id"]
    assert set(run["changes"][0]["changed_fields"]) == {"name", "hostname", "tags", "meta"}
    assert applied["summary"]["updated"] == 1
    after = nodes(client, base)
    assert after["Atlas"]["id"] == doc["id"]
    assert after["Atlas"]["notes"] == "Runbook"
    assert after["Atlas Gateway"]["id"] == asset["id"]
    assert after["Atlas Gateway"]["hostname"] == "gateway.test"
    assert after["Atlas Gateway"]["notes"] == "Operator note"
    assert after["Atlas Gateway"]["url"] == "https://inventory.example.test"
    assert after["Atlas Gateway"]["tags"] == ["curated", "new"]
    assert after["Atlas Gateway"]["meta"] == {"os": "v2", "title": "curated", "details": {"keep": True}}


def test_unchanged_heartbeat_preserves_archive_and_record_timestamp(collector):
    client, base, token = collector
    record = {"name": "Atlas", "hostname": "atlas.test", "external_id": "asset-42"}
    sync(client, token, [record])
    ignored = decide(client, base, nodes(client, base)["Atlas"], "ignored")
    run, applied = sync(client, token, [record])
    assert run["changes"][0]["action"] == "unchanged"
    assert applied["summary"] == {"created": 0, "updated": 0, "unchanged": 1, "retired": 0}
    after = nodes(client, base)["Atlas"]
    assert after["last_seen_at"] > ignored["last_seen_at"]
    assert after["lifecycle_status"] == "ignored"
    for field in ("reviewed_at", "reviewed_by_id", "updated_at"):
        assert after[field] == ignored[field]
    heartbeat = client.post("/api/register-node", json={"token": token, "name": "Atlas", "hostname": "atlas.test"})
    assert heartbeat.status_code == 200, heartbeat.text
    assert heartbeat.json()["lifecycle_status"] == "ignored"
    assert heartbeat.json()["updated_at"] == ignored["updated_at"]


def test_preview_revalidates_changes_and_same_token_retries_commit_once(collector):
    client, base, token = collector
    record = {"name": "Atlas", "hostname": "atlas.test", "external_id": "asset-42"}
    run = preview(client, token, [record]).json()
    second_token = issue_token(client, base)
    assert apply(client, second_token, run).status_code == 403
    assert preview(client, second_token, [record]).status_code == 400
    with ThreadPoolExecutor(max_workers=2) as pool:
        copies = [pool.submit(apply, client, token, run) for _ in range(2)]
        responses = [job.result() for job in copies]
    assert all(response.status_code == 200 for response in responses), [value.text for value in responses]
    assert responses[0].json() == responses[1].json()
    assert len(nodes(client, base)) == 1
    assert apply(client, token, run, retire_missing=True).status_code == 409

    older, newer = [preview(client, token, [record]).json() for _ in range(2)]
    assert apply(client, token, older).status_code == 200
    assert apply(client, token, newer).status_code == 200

    run = preview(client, token, [{**record, "hostname": "new.test"}]).json()
    edit(client, base, nodes(client, base)["Atlas"], notes="Added during review")
    conflict = apply(client, token, run)
    assert conflict.status_code == 409
    assert nodes(client, base)["Atlas"]["hostname"] == "atlas.test"
    assert nodes(client, base)["Atlas"]["notes"] == "Added during review"


def test_parent_resolution_is_order_independent_and_respects_manual_reparent(collector):
    client, base, token = collector
    snapshot = [
        {"name": "Child", "hostname": "child.test", "parent_hostname": "parent.test"},
        {"name": "Parent", "hostname": "parent.test"},
    ]
    sync(client, token, snapshot)
    result = nodes(client, base)
    child, parent = result["Child"], result["Parent"]
    assert child["parent_node_id"] == parent["id"]
    edit(client, base, child, parent_node_id=None)
    run, _ = sync(client, token, snapshot)
    assert run["changes"][0]["action"] == "unchanged"
    assert nodes(client, base)["Child"]["parent_node_id"] is None

    cyclic = preview(client, token, [
        {"name": "Cycle A", "hostname": "a.test", "parent_hostname": "b.test"},
        {"name": "Cycle B", "hostname": "b.test", "parent_hostname": "a.test"},
    ])
    assert cyclic.status_code == 400
    assert "cycle" in cyclic.json()["detail"]


def test_newer_snapshot_and_explicit_missing_retirement(collector):
    client, base, token = collector
    first = {"name": "First", "hostname": "first.test"}
    second = {"name": "Second", "hostname": "second.test"}
    sync(client, token, [first, second])
    ignored = decide(client, base, nodes(client, base)["Second"], "ignored")
    older = preview(client, token, [first]).json()
    newer = preview(client, token, []).json()
    assert [c["name"] for c in newer["changes"]] == ["First"]
    outcome = apply(client, token, newer, retire_missing=True)
    assert outcome.status_code == 200, outcome.text
    assert outcome.json()["summary"]["retired"] == 1
    late_apply = apply(client, token, older, retire_missing=True)
    assert late_apply.status_code == 409
    after = nodes(client, base)
    assert after["First"]["lifecycle_status"] == "retired"
    assert after["Second"]["lifecycle_status"] == "ignored"
    assert after["Second"]["reviewed_at"] == ignored["reviewed_at"]


def test_ambiguous_hostnames_stop_preview(collector):
    client, base, token = collector
    create(client, base, name="First device", hostname="duplicate.test")
    create(client, base, name="Second device", hostname="duplicate.test")
    response = preview(client, token, [{"name": "Other display name", "hostname": "duplicate.test"}])
    assert response.status_code == 400
    assert "multiple inventory records" in response.json()["detail"]
    assert len(nodes(client, base)) == 2


def test_direct_registration_protects_document_and_curated_device(collector):
    client, base, token = collector
    create(client, base, name="Shared title", kind="document", notes="Preserve this")
    existing = create(client, base, name="Curated title", hostname="old.test", kind="device",
                      tags=["operator"], notes="Operator note", url="https://manual.example.test")
    response = client.post("/api/register-nodes", json={"token": token, "nodes": [
        {"name": "Shared title", "hostname": "fresh.test"},
        {"name": "Automated title", "hostname": "old.test", "url": None, "notes": None, "tags": ["noticed"]},
    ]})
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1
    assert response.json()["updated"] == 1
    after = client.get(f"{base}/nodes/{existing['id']}").json()
    assert after["name"] == "Curated title"
    assert after["url"] == "https://manual.example.test"
    assert after["notes"] == "Operator note"
    assert after["tags"] == ["operator", "noticed"]
    assert len([row for row in client.get(base + "/nodes").json() if row["name"] == "Shared title"]) == 2


def test_manual_clears_before_first_sync_remain_curated(collector):
    client, base, token = collector
    parent = create(client, base, name="Rack", hostname="rack.test")
    asset = create(
        client, base, name="Router", hostname="router.test", parent_node_id=parent["id"],
        notes="Prior note", url="https://manual.example.test", tags=["removed"], meta={"removed": True},
    )
    edit(client, base, asset, parent_node_id=None, notes=None, url=None, tags=[], meta={})
    run, _ = sync(client, token, [{
        "name": "Router", "hostname": "router.test", "external_id": "router-1", "parent_hostname": "rack.test",
        "notes": "Observation", "url": "https://reported.example.test", "tags": ["removed"],
        "meta": {"removed": False, "observed": "v1"},
    }])
    assert run["changes"][0]["node_id"] == asset["id"]
    assert set(run["changes"][0]["changed_fields"]) == {"inventory_source_id", "external_id", "meta"}
    after = nodes(client, base)["Router"]
    assert after["parent_node_id"] is None
    assert after["notes"] is None
    assert after["url"] is None
    assert after["tags"] == []
    assert after["meta"] == {"observed": "v1"}
