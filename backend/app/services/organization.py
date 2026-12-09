from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import jwt
from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decode_token
from app.models.audit_event import AuditEvent
from app.models.collection import Collection, CollectionNode
from app.models.node import Node
from app.models.user import User
from app.schemas.organization import (
    CollectionAction,
    DuplicateCandidates,
    DuplicateResource,
    KnowledgeAction,
    MatchBy,
    OrganizationChange,
    OrganizationPreview,
    OrganizationReference,
    OrganizationRequest,
    OrganizationResource,
    OrganizationRow,
    ParentAction,
    ResourceCandidates,
    TagsAction,
)
from app.services.audit import record_audit_event
from app.services.collector_fields import mark_curated_fields
from app.services.nodes import KNOWLEDGE_KINDS


class StaleOrganizationPlan(ValueError):
    pass


@dataclass
class OrganizationPlan:
    preview: OrganizationPreview
    nodes: dict[uuid.UUID, Node]

    def fingerprint(self) -> str:
        return _fingerprint([row.model_dump(mode="json") for row in self.preview.rows])


def _fingerprint(value: list | dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _intent(payload: OrganizationRequest) -> str:
    return _fingerprint(payload.model_dump(mode="json", include={"node_ids", "action"}))


_LEGACY_KINDS = ("site", "other")
_WEB_URL_PATTERN = r"^https?://[^/@?#[:space:]]+([/?#][^[:space:]]*)?$"


def _legacy_link(node: Node) -> bool:
    if node.kind not in _LEGACY_KINDS or node.inventory_source_id or node.last_seen_source or not node.url:
        return False
    value = node.url.strip()
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not any(character.isspace() for character in value)
        )
    except ValueError:
        return False


def _reference(row: Node | Collection) -> OrganizationReference:
    return OrganizationReference(id=row.id, name=row.name)


def _parent_reference(node: Node) -> OrganizationReference:
    name = f"{node.name} · {node.hostname}" if node.hostname else node.name
    return OrganizationReference(id=node.id, name=name)


async def _parent_chain(db: AsyncSession, team_id: uuid.UUID, parent: Node) -> tuple[set[uuid.UUID], bool]:
    visited = {parent.id}
    parent_id = parent.parent_node_id
    while parent_id is not None:
        if parent_id in visited:
            return visited, True
        visited.add(parent_id)
        parent_id = await db.scalar(
            select(Node.parent_node_id).where(Node.team_id == team_id, Node.id == parent_id)
        )
    return visited, False


async def build_organization_plan(
    db: AsyncSession, *, team_id: uuid.UUID, payload: OrganizationRequest, lock: bool = False
) -> OrganizationPlan:
    action = payload.action
    ids = list(payload.node_ids)
    if isinstance(action, ParentAction) and action.parent_id:
        ids.append(action.parent_id)
    collection = None
    if isinstance(action, CollectionAction):
        query = select(Collection).where(Collection.team_id == team_id, Collection.id == action.collection_id)
        collection = await db.scalar(query.with_for_update() if lock else query)
        if collection is None:
            raise LookupError("The selected collection is unavailable.")

    query = select(Node).where(Node.team_id == team_id, Node.id.in_(ids)).order_by(Node.id)
    nodes = {
        node.id: node for node in (await db.scalars(query.with_for_update() if lock else query)).all()
    }
    members: set[uuid.UUID] = set()
    parent = None
    parent_refs: dict[uuid.UUID, OrganizationReference] = {}
    ancestors: set[uuid.UUID] = set()
    cyclic = False
    if collection:
        membership_query = select(CollectionNode.node_id).where(
            CollectionNode.collection_id == collection.id, CollectionNode.node_id.in_(payload.node_ids)
        ).order_by(CollectionNode.node_id)
        members = set(await db.scalars(membership_query.with_for_update() if lock else membership_query))
    if isinstance(action, ParentAction):
        parent = nodes.get(action.parent_id) if action.parent_id else None
        if action.parent_id and (
            parent is None or parent.lifecycle_status != "active" or parent.kind in KNOWLEDGE_KINDS
        ):
            raise LookupError("The selected parent is unavailable or is outside active Inventory.")
        if parent:
            ancestors, cyclic = await _parent_chain(db, team_id, parent)
        old_parents = {node.parent_node_id for node in nodes.values() if node.parent_node_id is not None}
        if old_parents:
            old = await db.scalars(select(Node).where(Node.team_id == team_id, Node.id.in_(old_parents)))
            parent_refs = {node.id: _parent_reference(node) for node in old}

    rows = []
    for node_id in payload.node_ids:
        node = nodes.get(node_id)
        if node is None:
            rows.append(OrganizationRow(id=node_id, conflict="Resource is unavailable."))
            continue
        row = OrganizationRow(id=node_id, resource=OrganizationResource.model_validate(node))
        if isinstance(action, TagsAction):
            before = node.tags or []
            removed = set(action.remove)
            after = [tag for tag in before if tag not in removed]
            after.extend(tag for tag in dict.fromkeys(action.add) if tag not in after)
            if before != after:
                row.change = OrganizationChange(field="tags", before=before, after=after)
        elif isinstance(action, CollectionAction):
            assert collection is not None
            before = _reference(collection) if node_id in members else None
            after = _reference(collection) if action.membership == "add" else None
            if before != after:
                row.change = OrganizationChange(field="collection", before=before, after=after)
        elif isinstance(action, ParentAction):
            if node.id in ancestors or cyclic:
                row.conflict = "This parent would create or extend a cycle."
            elif node.parent_node_id != action.parent_id:
                before = parent_refs.get(node.parent_node_id) if node.parent_node_id else None
                if node.parent_node_id and before is None:
                    before = OrganizationReference(id=node.parent_node_id, name="Unavailable parent")
                row.change = OrganizationChange(
                    field="parent", before=before, after=_parent_reference(parent) if parent else None
                )
        elif isinstance(action, KnowledgeAction) and node.kind != action.kind:
            if not _legacy_link(node):
                row.conflict = "Only manually tracked Site or Other records with a web link can move to Knowledge."
            else:
                row.change = OrganizationChange(field="kind", before=node.kind, after=action.kind)
        rows.append(row)

    changed = sum(row.change is not None for row in rows)
    conflicts = sum(row.conflict is not None for row in rows)
    return OrganizationPlan(
        preview=OrganizationPreview(
            rows=rows, affected=changed, unchanged=len(rows) - changed - conflicts, conflicts=conflicts
        ),
        nodes=nodes,
    )


def sign_organization_plan(
    plan: OrganizationPlan, payload: OrganizationRequest, *, team_id: uuid.UUID, user_id: uuid.UUID
) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "typ": "organization_preview",
            "sub": str(user_id),
            "team": str(team_id),
            "jti": str(uuid.uuid4()),
            "intent": _intent(payload),
            "fingerprint": plan.fingerprint(),
            "iat": now,
            "exp": now + timedelta(minutes=15),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )


def read_organization_token(
    token: str, payload: OrganizationRequest, *, team_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[uuid.UUID, str]:
    try:
        claims = decode_token(token)
        preview_id = uuid.UUID(claims["jti"])
        fingerprint = claims["fingerprint"]
    except (jwt.PyJWTError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise StaleOrganizationPlan("This preview has expired or is invalid. Preview the batch again.") from exc
    if (
        claims.get("typ") != "organization_preview"
        or claims.get("sub") != str(user_id)
        or claims.get("team") != str(team_id)
        or claims.get("intent") != _intent(payload)
    ):
        raise StaleOrganizationPlan("The selection changed after preview. Preview the batch again.")
    return preview_id, fingerprint


async def organization_receipt(db: AsyncSession, *, team_id: uuid.UUID, preview_id: uuid.UUID) -> int | None:
    event = await db.scalar(
        select(AuditEvent).where(
            AuditEvent.team_id == team_id, AuditEvent.resource_id == preview_id, AuditEvent.action == "node.bulk_organized"
        )
    )
    return event.context["affected"] if event else None


async def apply_organization_plan(
    db: AsyncSession, *, plan: OrganizationPlan, payload: OrganizationRequest, team_id: uuid.UUID,
    user: User, preview_id: uuid.UUID, fingerprint: str,
) -> int:
    if fingerprint != plan.fingerprint() or plan.preview.conflicts or not plan.preview.affected:
        raise StaleOrganizationPlan("The records changed after preview. Preview the batch again.")
    action = payload.action
    changed = [row for row in plan.preview.rows if row.change is not None]
    if isinstance(action, CollectionAction):
        ids = [row.id for row in changed]
        if action.membership == "add":
            stmt = (
                insert(CollectionNode)
                .values([{"node_id": node_id, "collection_id": action.collection_id} for node_id in ids])
                .on_conflict_do_nothing()
                .returning(CollectionNode.node_id)
            )
        else:
            stmt = (
                delete(CollectionNode)
                .where(CollectionNode.collection_id == action.collection_id, CollectionNode.node_id.in_(ids))
                .returning(CollectionNode.node_id)
            )
        if set(await db.scalars(stmt)) != set(ids):
            raise StaleOrganizationPlan("Collection membership changed. Preview the batch again.")
    before = []
    after = []
    for row in changed:
        node = plan.nodes[row.id]
        change = row.change
        assert change is not None
        resource = {"id": row.id, "name": node.name, "field": change.field}
        values = change.model_dump(mode="json")
        before.append({**resource, "value": values["before"]})
        after.append({**resource, "value": values["after"]})
        if isinstance(action, TagsAction):
            assert isinstance(change.after, list)
            mark_curated_fields(node, {"tags": change.after})
            node.tags = change.after
        elif isinstance(action, ParentAction):
            mark_curated_fields(node, {"parent_node_id": action.parent_id})
            node.parent_node_id = action.parent_id
        elif isinstance(action, KnowledgeAction):
            node.kind = action.kind

    # Flush all changes together before writing the audit event in the same transaction.
    await db.flush()
    await record_audit_event(
        db, team_id=team_id, actor_type="user", actor_user_id=user.id, actor_label=user.email,
        action="node.bulk_organized", resource_type="node_batch", resource_id=preview_id,
        resource_name=f"{len(changed)} resources",
        before_data={"changes": before},
        after_data={"changes": after},
        context={"operation": action.model_dump(mode="json"), "affected": len(changed)},
    )
    return len(changed)


def _duplicate_key(match_by: MatchBy):
    normalized_hostname = func.lower(func.rtrim(func.btrim(Node.hostname), "."))
    normalized_name = func.lower(func.btrim(Node.name))
    if match_by == "hostname":
        return normalized_hostname
    if match_by == "name":
        return normalized_name

    # Hostnames and schemes are case-insensitive. Paths and queries retain their case.
    url = func.split_part(func.btrim(Node.url), "#", 1)
    origin = func.substring(url, r"(?i)^(https?://[^/?#]+)")
    tail = func.substr(url, func.length(origin) + 1)
    tail = case((tail == "/", ""), else_=tail)
    return case((origin.is_not(None), func.lower(origin) + tail), else_=url)


async def duplicate_candidates(
    db: AsyncSession, *, team_id: uuid.UUID, match_by: MatchBy, limit: int, offset: int
) -> DuplicateCandidates:
    keys = (
        select(Node.id, _duplicate_key(match_by).label("key"))
        .where(Node.team_id == team_id)
        .subquery()
    )
    matches = (
        select(keys.c.id, keys.c.key, func.count().over(partition_by=keys.c.key).label("matches"))
        .where(keys.c.key != "")
        .subquery()
    )
    result = await db.execute(
        select(Node, matches.c.key, matches.c.matches)
        .join(matches, Node.id == matches.c.id)
        .where(Node.team_id == team_id, matches.c.matches > 1)
        .order_by(matches.c.key, func.lower(Node.name), Node.id)
        .limit(limit + 1)
        .offset(offset)
    )
    rows = result.all()
    return DuplicateCandidates(
        resources=[
            DuplicateResource(resource=OrganizationResource.model_validate(node), key=key, matches=count)
            for node, key, count in rows[:limit]
        ],
        next_offset=offset + limit if len(rows) > limit else None,
    )


async def legacy_link_candidates(
    db: AsyncSession, *, team_id: uuid.UUID, limit: int, offset: int
) -> ResourceCandidates:
    rows = list(await db.scalars(
        select(Node).where(
            Node.team_id == team_id,
            Node.kind.in_(_LEGACY_KINDS),
            Node.inventory_source_id.is_(None),
            or_(Node.last_seen_source.is_(None), Node.last_seen_source == ""),
            func.btrim(Node.url).op("~*")(_WEB_URL_PATTERN),
        )
        .order_by(func.lower(Node.name), Node.id)
        .limit(limit + 1)
        .offset(offset)
    ))
    return ResourceCandidates(
        resources=[OrganizationResource.model_validate(node) for node in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )
