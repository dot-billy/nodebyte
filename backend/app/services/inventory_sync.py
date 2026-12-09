from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models.inventory_source import InventorySource
from app.models.inventory_sync_run import InventorySyncRun
from app.models.node import KNOWLEDGE_KINDS, Node
from app.models.registration_token import RegistrationToken
from app.schemas.accountability import InventorySyncPreviewRequest
from app.services.audit import node_snapshot, record_audit_event
from app.services.collector_fields import collector_patch, has_legacy_observations, observe_node, reported_parent

@dataclass
class PlannedNode:
    node_id: uuid.UUID
    existing: Node | None
    data: dict
    patch: dict
    collector_values: dict
    legacy_managed: bool


def _match_node(
    data: dict,
    *,
    source_id: uuid.UUID,
    by_external_id: dict[str, list[Node]],
    by_hostname: dict[str, list[Node]],
    by_source_name: dict[tuple[str, str], list[Node]],
) -> Node | None:
    external_id = data.get("external_id")
    hostname = data.get("hostname")
    kind = data.get("kind", "device")
    matches = by_external_id.get(external_id, []) if external_id else []
    if not matches and hostname:
        matches = by_hostname.get(hostname, [])
        if any(node.kind != kind or node.inventory_source_id not in (None, source_id) for node in matches):
            raise ValueError(f"Hostname '{hostname}' belongs to a different resource kind or source")
    elif not matches and not external_id:
        # Some older collectors reported only a name. Restrict this fallback
        # to records already owned by this source and of the same kind.
        matches = by_source_name.get((kind, data["name"]), [])
    if len(matches) > 1:
        raise ValueError(f"Collector record '{data['name']}' matches multiple inventory records")
    if matches and matches[0].kind in KNOWLEDGE_KINDS:
        raise ValueError(f"Collector record '{data['name']}' is linked to a Knowledge resource")
    return matches[0] if matches else None


def _parent_candidates(
    team_nodes: list[Node], plan: list[PlannedNode]
) -> tuple[dict[str, list[uuid.UUID]], dict[str, list[uuid.UUID]]]:
    by_hostname = defaultdict(list)
    by_name = defaultdict(list)
    targets = {item.node_id for item in plan}
    for node in team_nodes:
        if node.id not in targets and node.kind not in KNOWLEDGE_KINDS:
            if node.hostname:
                by_hostname[node.hostname].append(node.id)
            by_name[node.name].append(node.id)
    for item in plan:
        kind = item.existing.kind if item.existing else item.patch["kind"]
        if kind in KNOWLEDGE_KINDS:
            continue
        hostname = item.patch.get("hostname", item.existing.hostname if item.existing else None)
        name = item.patch.get("name", item.existing.name if item.existing else None)
        if hostname:
            by_hostname[hostname].append(item.node_id)
        if name:
            by_name[name].append(item.node_id)
    return by_hostname, by_name


def _check_planned_hierarchy(nodes: list[Node], plan: list[PlannedNode]) -> None:
    parents = {node.id: node.parent_node_id for node in nodes}
    attached = {item.node_id: item.patch["parent_node_id"] for item in plan if "parent_node_id" in item.patch}
    parents.update(attached)
    for node_id, parent_id in attached.items():
        visited = {node_id}
        current = parent_id
        while current is not None:
            if current in visited:
                raise ValueError("Collector parent hints would create a hierarchy cycle")
            visited.add(current)
            current = parents.get(current)


def _build_sync_plan(
    team_nodes: list[Node],
    *,
    source_id: uuid.UUID,
    run_id: uuid.UUID,
    incoming: list[dict],
    allowed_kinds: list[str] | None,
    reconcile_missing: bool,
) -> tuple[list[PlannedNode], list[dict]]:
    by_external_id = defaultdict(list)
    by_hostname = defaultdict(list)
    by_source_name = defaultdict(list)
    for node in team_nodes:
        if node.hostname:
            by_hostname[node.hostname].append(node)
        if node.inventory_source_id == source_id:
            if node.external_id:
                by_external_id[node.external_id].append(node)
            by_source_name[(node.kind, node.name)].append(node)

    plan: list[PlannedNode] = []
    used_targets: set[uuid.UUID] = set()
    used_identities: set[tuple] = set()
    for index, data in enumerate(incoming):
        kind = data.get("kind", "device")
        if kind in KNOWLEDGE_KINDS:
            raise ValueError(f"Knowledge kind '{kind}' cannot be written by an inventory collector")
        if allowed_kinds and kind not in allowed_kinds:
            raise ValueError(f"Kind '{kind}' is not allowed by this registration token")
        external_id = data.get("external_id")
        hostname = data.get("hostname")
        # A source external ID is primary. Hostname remains a fallback for
        # older collectors and for replacement containers on the same host.
        identity = ("external_id", external_id) if external_id else (
            ("hostname", hostname) if hostname else ("legacy_name", kind, data["name"])
        )
        if identity in used_identities:
            raise ValueError(f"Duplicate collector identity for '{data['name']}'")
        used_identities.add(identity)
        node = _match_node(
            data, source_id=source_id, by_external_id=by_external_id,
            by_hostname=by_hostname, by_source_name=by_source_name,
        )
        target_id = node.id if node else uuid.uuid5(run_id, str(index))
        if target_id in used_targets:
            raise ValueError(f"Multiple input records resolve to node '{data['name']}'")
        used_targets.add(target_id)
        legacy_managed = has_legacy_observations(node, source_id=source_id)
        patch, values = collector_patch(node, data, legacy_managed=legacy_managed)
        plan.append(PlannedNode(target_id, node, data, patch, values, legacy_managed))

    parent_hosts, parent_names = _parent_candidates(team_nodes, plan)
    changes: list[dict] = []
    for item in plan:
        node, data = item.existing, item.data
        hint = reported_parent(data)
        if hint:
            candidates = [value for value in parent_hosts.get(hint, ()) if value != item.node_id]
            if not candidates:
                candidates = [value for value in parent_names.get(hint, ()) if value != item.node_id]
            if len(candidates) == 1:
                item.patch, item.collector_values = collector_patch(
                    node, data, legacy_managed=item.legacy_managed, parent_id=candidates[0]
                )
        if not node or node.inventory_source_id != source_id:
            item.patch["inventory_source_id"] = source_id
        if data.get("external_id") and (not node or node.external_id != data["external_id"]):
            item.patch["external_id"] = data["external_id"]
        parent_id = item.patch.get("parent_node_id")
        changes.append({
            "action": "create" if not node else "update" if item.patch else "unchanged",
            "node_id": str(node.id) if node else None,
            "external_id": item.patch.get("external_id", node.external_id if node else None),
            "name": item.patch.get("name", node.name if node else data["name"]),
            "hostname": item.patch.get("hostname", node.hostname if node else data.get("hostname")),
            "changed_fields": list(item.patch),
            "_updated_at": node.updated_at.isoformat() if node else None,
            "_parent_id": str(parent_id) if parent_id else None,
        })

    _check_planned_hierarchy(team_nodes, plan)
    if reconcile_missing:
        for node in team_nodes:
            if (
                node.inventory_source_id == source_id and node.id not in used_targets
                and node.lifecycle_status == "active" and node.kind not in KNOWLEDGE_KINDS
            ):
                changes.append({
                    "action": "missing", "node_id": str(node.id), "external_id": node.external_id,
                    "name": node.name, "hostname": node.hostname, "changed_fields": [],
                    "_updated_at": node.updated_at.isoformat(),
                    "_last_seen_at": node.last_seen_at.isoformat() if node.last_seen_at else None,
                })

    return plan, changes


async def get_or_create_source(
    db: AsyncSession, *, rt: RegistrationToken, payload: InventorySyncPreviewRequest
) -> InventorySource:
    result = await db.execute(
        select(InventorySource)
        .where(InventorySource.team_id == rt.team_id)
        .where(InventorySource.source_key == payload.source_key)
    )
    source = result.scalar_one_or_none()
    if source is None:
        source = InventorySource(
            team_id=rt.team_id,
            registration_token_id=rt.id,
            created_by_id=rt.created_by_id,
            source_key=payload.source_key,
            name=payload.source_name,
            source_type=payload.source_type,
            expected_interval_minutes=payload.expected_interval_minutes,
        )
        db.add(source)
    else:
        if source.registration_token_id and source.registration_token_id != rt.id:
            previous = await db.get(RegistrationToken, source.registration_token_id)
            if previous and previous.is_active and not previous.is_expired:
                raise ValueError("This inventory source is already bound to another active registration token")
        source.registration_token_id = rt.id
        source.name = payload.source_name
        source.source_type = payload.source_type
        source.expected_interval_minutes = payload.expected_interval_minutes
    await db.flush()
    return source


async def _team_nodes(db: AsyncSession, *, team_id: uuid.UUID) -> list[Node]:
    stmt = select(Node).where(Node.team_id == team_id).order_by(Node.id)
    result = await db.scalars(stmt)
    return list(result)


async def create_sync_preview(
    db: AsyncSession, *, rt: RegistrationToken, payload: InventorySyncPreviewRequest
) -> InventorySyncRun:
    now = datetime.now(timezone.utc)
    source = await get_or_create_source(db, rt=rt, payload=payload)
    run_id = uuid.uuid4()
    proposed = [item.model_dump(mode="json", exclude_unset=True) for item in payload.nodes]
    team_nodes = await _team_nodes(db, team_id=rt.team_id)
    _, changes = _build_sync_plan(
        team_nodes, source_id=source.id, run_id=run_id, incoming=proposed,
        allowed_kinds=rt.allowed_kinds, reconcile_missing=payload.reconcile_missing,
    )

    summary = {key: sum(1 for change in changes if change["action"] == key)
               for key in ("create", "update", "unchanged", "missing")}
    run = InventorySyncRun(
        id=run_id,
        team_id=rt.team_id,
        created_at=now,
        source_id=source.id,
        registration_token_id=rt.id,
        status="previewed",
        reconcile_missing=payload.reconcile_missing,
        proposed_nodes=proposed,
        changes=changes,
        summary=summary,
        expires_at=now + timedelta(minutes=30),
    )
    db.add(run)
    source.last_attempt_at = now
    rt.last_used_at = now
    await db.flush()
    await record_audit_event(
        db, team_id=rt.team_id, actor_type="automation", actor_label=source.name,
        action="inventory_sync.previewed", resource_type="inventory_sync_run",
        resource_id=run.id, resource_name=source.name, after_data=summary,
        inventory_source_id=source.id, sync_run_id=run.id,
    )
    return run


async def get_sync_run_for_apply(
    db: AsyncSession, *, run_id: uuid.UUID
) -> InventorySyncRun | None:
    result = await db.execute(
        select(InventorySyncRun)
        .options(joinedload(InventorySyncRun.source))
        .where(InventorySyncRun.id == run_id)
        .with_for_update(of=InventorySyncRun)
    )
    return result.scalar_one_or_none()


async def apply_sync_run(
    db: AsyncSession, *, run: InventorySyncRun, rt: RegistrationToken, retire_missing: bool,
    actor_type: str = "automation", actor_user_id: uuid.UUID | None = None,
    actor_label: str | None = None,
) -> dict[str, int]:
    now = datetime.now(timezone.utc)
    if run.status != "previewed":
        raise ValueError("This sync preview has already been applied or closed")
    if run.expires_at <= now:
        run.status = "expired"
        raise ValueError("This sync preview has expired; create a new preview")
    if run.team_id != rt.team_id:
        raise PermissionError("Registration token does not belong to this sync run")

    source = run.source
    if source.last_success_at and source.last_success_at >= run.created_at:
        newer = await db.scalar(
            select(InventorySyncRun.id)
            .where(
                InventorySyncRun.source_id == run.source_id,
                InventorySyncRun.status == "applied",
                InventorySyncRun.created_at > run.created_at,
            )
            .limit(1)
        )
        if newer:
            raise ValueError("A newer snapshot has already been applied; create a new preview")
    if retire_missing and not run.reconcile_missing:
        raise ValueError("Retiring missing records requires a complete collector snapshot")

    # The route holds the team write lock before loading either the run or nodes.
    team_nodes = await _team_nodes(db, team_id=run.team_id)
    plan, changes = _build_sync_plan(
        team_nodes, source_id=run.source_id, run_id=run.id, incoming=run.proposed_nodes,
        allowed_kinds=rt.allowed_kinds, reconcile_missing=run.reconcile_missing,
    )
    if changes != run.changes:
        raise ValueError("Inventory changed after preview; create a new preview")

    created_count = sum(item.existing is None for item in plan)
    if created_count and rt.max_uses is not None and rt.use_count + created_count > rt.max_uses:
        raise ValueError("Registration token usage limit prevents creating a previewed node")
    rt.use_count += created_count

    # Flush all creations before adding edges so a child can refer to a
    # parent created anywhere in this same snapshot.
    applied: list[tuple[PlannedNode, Node, dict | None, uuid.UUID | None]] = []
    for item in plan:
        node = item.existing
        before = node_snapshot(node) if node else None
        patch = dict(item.patch)
        parent_id = patch.pop("parent_node_id", None)
        if node:
            for field, value in patch.items():
                setattr(node, field, value)
            node.collector_values = item.collector_values
        else:
            node = Node(id=item.node_id, team_id=run.team_id, collector_values=item.collector_values, **patch)
            db.add(node)
        observe_node(node, now=now, source=f"sync:{source.source_key}"[:100], content_changed=bool(item.patch))
        applied.append((item, node, before, parent_id))
    await db.flush()
    for _, node, _, parent_id in applied:
        if parent_id:
            node.parent_node_id = parent_id
            node.updated_at = now
    await db.flush()

    counts = {"created": 0, "updated": 0, "unchanged": 0, "retired": 0}
    for item, node, before, _ in applied:
        created = item.existing is None
        after = node_snapshot(node)
        if created:
            counts["created"] += 1
            action = "node.created"
        elif not item.patch:
            counts["unchanged"] += 1
            continue
        else:
            counts["updated"] += 1
            action = "node.updated"
        await record_audit_event(
            db, team_id=run.team_id, actor_type=actor_type,
            actor_user_id=actor_user_id, actor_label=actor_label or run.source.name,
            action=action, resource_type="node", resource_id=node.id, resource_name=node.name,
            before_data=before, after_data=after, inventory_source_id=run.source_id,
            sync_run_id=run.id,
        )

    if retire_missing:
        for change in run.changes:
            if change["action"] != "missing" or not change.get("node_id"):
                continue
            node = await db.get(Node, uuid.UUID(change["node_id"]))
            if not node or node.inventory_source_id != run.source_id or node.lifecycle_status != "active":
                continue
            before = node_snapshot(node)
            node.lifecycle_status = "retired"
            node.reviewed_at = now
            node.reviewed_by_id = actor_user_id
            await db.flush()
            counts["retired"] += 1
            await record_audit_event(
                db, team_id=run.team_id, actor_type=actor_type,
                actor_user_id=actor_user_id, actor_label=actor_label or run.source.name,
                action="node.retired_missing", resource_type="node", resource_id=node.id,
                resource_name=node.name, before_data=before, after_data=node_snapshot(node),
                inventory_source_id=run.source_id, sync_run_id=run.id,
            )

    run.status = "applied"
    run.applied_at = now
    run.summary = {**run.summary, **counts, "retire_missing": int(retire_missing)}
    run.source.last_attempt_at = now
    run.source.last_success_at = now
    run.source.last_error = None
    run.source.last_summary = run.summary
    rt.last_used_at = now
    await db.flush()
    await record_audit_event(
        db, team_id=run.team_id, actor_type=actor_type,
        actor_user_id=actor_user_id, actor_label=actor_label or run.source.name,
        action="inventory_sync.applied", resource_type="inventory_sync_run",
        resource_id=run.id, resource_name=run.source.name, after_data=run.summary,
        inventory_source_id=run.source_id, sync_run_id=run.id,
    )
    return counts


async def list_inventory_sources(db: AsyncSession, *, team_id: uuid.UUID) -> list[InventorySource]:
    result = await db.execute(
        select(InventorySource).where(InventorySource.team_id == team_id)
        .order_by(InventorySource.name.asc())
    )
    return list(result.scalars().all())


async def list_source_runs(
    db: AsyncSession, *, team_id: uuid.UUID, source_id: uuid.UUID, limit: int = 25
) -> list[InventorySyncRun]:
    result = await db.execute(
        select(InventorySyncRun)
        .where(InventorySyncRun.team_id == team_id, InventorySyncRun.source_id == source_id)
        .order_by(InventorySyncRun.created_at.desc()).limit(limit)
    )
    return list(result.scalars().all())


async def get_team_sync_run(
    db: AsyncSession, *, team_id: uuid.UUID, run_id: uuid.UUID, lock: bool = False
) -> InventorySyncRun | None:
    stmt = (
        select(InventorySyncRun).options(joinedload(InventorySyncRun.source))
        .where(InventorySyncRun.team_id == team_id, InventorySyncRun.id == run_id)
    )
    if lock:
        stmt = stmt.with_for_update(of=InventorySyncRun)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()
