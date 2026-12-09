from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from app.core.openapi_filter import VISIBILITY_LEVELS, filter_openapi_schema
from app.main import app
from test_knowledge_collections import collection, resource, workspace  # noqa: F401


def test_organization_schema_matches_team_permissions():
    path = "/api/teams/{team_id}/organization"
    schema = app.openapi()
    viewer = filter_openapi_schema(schema, VISIBILITY_LEVELS["viewer"])["paths"]
    member = filter_openapi_schema(schema, VISIBILITY_LEVELS["member"])["paths"]
    assert path + "/duplicates" in viewer
    assert path + "/preview" not in viewer
    assert path + "/apply" not in viewer
    assert path + "/apply" in member


def preview(client, base, resources, action):
    payload = {"node_ids": [node["id"] for node in resources], "action": action}
    response = client.post(f"{base}/organization/preview", json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    return result, {**payload, "preview_token": result["preview_token"]}


def test_tag_preview_apply_and_stale_preview(workspace):
    client, base, _, _ = workspace
    a = resource(client, base, "First", tags=["old", "retain"])
    b = resource(client, base, "Second", tags=["new"])
    action = {"type": "tags", "add": [" new ", "new"], "remove": ["old"]}
    plan, payload = preview(client, base, [a, b], action)
    assert (plan["affected"], plan["unchanged"], plan["conflicts"]) == (1, 1, 0)
    assert plan["rows"][0]["change"] == {"field": "tags", "before": ["old", "retain"], "after": ["retain", "new"]}
    assert client.get(f'{base}/nodes/{a["id"]}').json()["tags"] == ["old", "retain"]
    org_apply = f"{base}/organization/apply"
    assert client.post(org_apply, json={**payload, "node_ids": [b["id"]]}).status_code == 409
    assert client.patch(f'{base}/nodes/{a["id"]}', json={"tags": ["during-preview"]}).is_success
    assert client.post(org_apply, json=payload).status_code == 409
    assert client.get(f'{base}/nodes/{a["id"]}').json()["tags"] == ["during-preview"]
    plan, payload = preview(client, base, [a, b], action)
    assert client.post(org_apply, json=payload).json() == {"affected": 1}
    assert client.get(f'{base}/nodes/{a["id"]}').json()["tags"] == ["during-preview", "new"]
    # A replay returns the existing result even if the person later reverses their changes.
    assert client.patch(f'{base}/nodes/{a["id"]}', json={"tags": ["during-preview"]}).is_success
    assert client.post(org_apply, json=payload).json() == {"affected": 1}
    assert client.get(f'{base}/nodes/{a["id"]}').json()["tags"] == ["during-preview"]
    events = client.get(f"{base}/audit-events", params={"action": "node.bulk_organized"}).json()["events"]
    assert len(events) == 1
    assert events[0]["before_data"]["changes"][0]["value"] == ["during-preview"]


def test_assign_collection_exact_selection_and_concurrent_change(workspace):
    client, base, _, _ = workspace
    a = resource(client, base, "Device")
    b = resource(client, base, "Runbook", kind="document")
    group = collection(client, base)
    collection_url = f'{base}/collections/{group["id"]}'
    assert client.put(f'{collection_url}/nodes/{a["id"]}').status_code == 204
    action = {"type": "collection", "collection_id": group["id"]}
    plan, payload = preview(client, base, [a, b], action)
    assert plan["rows"][0]["change"] is None
    assert plan["rows"][1]["change"]["after"] == {"id": group["id"], "name": group["name"]}
    assert client.delete(f'{collection_url}/nodes/{a["id"]}').status_code == 204
    assert client.post(f"{base}/organization/apply", json=payload).status_code == 409
    assert client.get(collection_url).json()["resource_count"] == 0
    _, payload = preview(client, base, [a, b], action)
    assert client.post(f"{base}/organization/apply", json=payload).json() == {"affected": 2}
    assert client.get(collection_url).json()["resource_count"] == 2
    _, payload = preview(client, base, [a], {**action, "membership": "remove"})
    assert client.post(f"{base}/organization/apply", json=payload).json() == {"affected": 1}
    assert client.get(collection_url).json()["resource_count"] == 1


def test_move_legacy_references_keeps_ids_dates_relationships_and_details(workspace):
    client, base, _, _ = workspace
    parent = resource(client, base, "Parent")
    site = resource(client, base, "Guide", kind="site", parent_node_id=parent["id"],
                    url="https://Example.test/guide#overview", notes="Hand-selected", tags=["legacy"],
                    document_updated_at="2026-09-23T13:15:00Z")
    child = resource(client, base, "Child", parent_node_id=site["id"])
    unrelated = resource(client, base, "Related document", kind="document")
    group = collection(client, base)
    assert client.put(f'{base}/nodes/{site["id"]}/links/{unrelated["id"]}').status_code == 204
    assert client.put(f'{base}/collections/{group["id"]}/nodes/{site["id"]}').status_code == 204
    assert [r["id"] for r in client.get(f"{base}/organization/legacy-links").json()["resources"]] == [site["id"]]
    plan, _ = preview(client, base, [site, parent], {"type": "knowledge", "kind": "link"})
    assert (plan["affected"], plan["conflicts"], plan["preview_token"]) == (1, 1, None)
    _, payload = preview(client, base, [site], {"type": "knowledge", "kind": "link"})
    assert client.post(f"{base}/organization/apply", json=payload).json() == {"affected": 1}
    changed = client.get(f'{base}/nodes/{site["id"]}').json()
    assert changed["kind"] == "link"
    for key in ("id", "url", "notes", "parent_node_id", "tags", "document_updated_at"):
        assert changed[key] == site[key]
    assert client.get(f'{base}/nodes/{child["id"]}').json()["parent_node_id"] == site["id"]
    assert [r["id"] for r in client.get(f'{base}/nodes/{site["id"]}/links').json()] == [unrelated["id"]]
    assert [r["id"] for r in client.get(f"{base}/nodes", params={"collection_id": group["id"], "scope": "knowledge"}).json()] == [site["id"]]
    assert client.get(f"{base}/organization/legacy-links").json()["resources"] == []


def test_reparent_rejects_cycles_and_keeps_detach_explicit(workspace):
    client, base, _, _ = workspace
    a = resource(client, base, "First")
    b = resource(client, base, "Second")
    child = resource(client, base, "Child", parent_node_id=a["id"])
    action = {"type": "parent", "parent_id": child["id"]}
    plan, _ = preview(client, base, [a, b], action)
    assert plan["rows"][0]["conflict"] and plan["preview_token"] is None
    assert plan["rows"][1]["change"]["after"]["id"] == child["id"]
    _, payload_ab = preview(client, base, [a], {"type": "parent", "parent_id": b["id"]})
    _, payload_ba = preview(client, base, [b], {"type": "parent", "parent_id": a["id"]})
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(
            lambda payload: client.post(f"{base}/organization/apply", json=payload).status_code,
            [payload_ab, payload_ba],
        ))
    assert sorted(statuses) == [200, 409]
    changed = a if statuses[0] == 200 else b
    _, payload = preview(client, base, [changed], {"type": "parent", "parent_id": None})
    assert client.post(f"{base}/organization/apply", json=payload).json() == {"affected": 1}
    assert client.get(f'{base}/nodes/{changed["id"]}').json()["parent_node_id"] is None


def test_candidates_are_paginated_and_tenant_scoped(workspace):
    client, base, actor, ids = workspace
    a = resource(client, base, "Alpha", kind="site", url="HTTPS://Example.test/Runbook#overview")
    b = resource(client, base, "Beta", kind="link", url="https://example.test/Runbook")
    resource(client, base, "Gamma", kind="site", url="https://example.test/runbook")
    actor["id"] = ids["other"]
    foreign_base = f'/api/teams/{ids["other_team"]}'
    foreign = resource(client, foreign_base, "Foreign", kind="site", url="https://example.test/Runbook")
    group = collection(client, foreign_base)
    actor["id"] = ids["owner"]
    path = f"{base}/organization/duplicates"
    first = client.get(path, params={"limit": 1}).json()
    second = client.get(path, params={"limit": 1, "offset": first["next_offset"]}).json()
    assert first["resources"][0]["resource"]["id"] == a["id"]
    assert second["resources"][0]["resource"]["id"] == b["id"]
    assert first["resources"][0]["matches"] == second["resources"][0]["matches"] == 2
    assert second["next_offset"] is None
    plan, _ = preview(client, base, [a, foreign], {"type": "tags", "add": ["triage"]})
    assert plan["rows"][1]["resource"] is None and plan["preview_token"] is None
    assert client.post(f"{base}/organization/preview", json={
        "node_ids": [a["id"]], "action": {"type": "collection", "collection_id": group["id"]},
    }).status_code == 404
    actor["id"] = ids["viewer"]
    assert client.get(path).status_code == 200
    assert client.post(f"{base}/organization/preview", json={
        "node_ids": [a["id"]], "action": {"type": "tags", "add": ["triage"]},
    }).status_code == 403
