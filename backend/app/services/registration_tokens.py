from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.opaque_tokens import generate_opaque_token, hash_opaque_token
from app.models.node import KNOWLEDGE_KINDS, Node
from app.models.registration_token import RegistrationToken
from app.services.collector_fields import collector_patch, has_legacy_observations, observe_node, reported_parent
from app.services.nodes import validate_parent_node_id

REGISTRATION_TOKEN_PREFIX = "nb_reg_"  # nosec B105


async def lock_registration_token(db: AsyncSession, *, token_id: uuid.UUID) -> RegistrationToken | None:
    result = await db.execute(
        select(RegistrationToken)
        .where(RegistrationToken.id == token_id)
        .execution_options(populate_existing=True)
        .with_for_update(of=RegistrationToken)
    )
    return result.scalar_one_or_none()


async def _find_existing_node_for_registration(db: AsyncSession, *, team_id: uuid.UUID, data: dict) -> Node | None:
    team_nodes = select(Node).where(Node.team_id == team_id)
    kind = data.get("kind", "device")
    hostname = data.get("hostname")
    if hostname:
        result = await db.execute(team_nodes.where(Node.hostname == hostname).limit(2).with_for_update(of=Node))
        matches = list(result.scalars())
        if len(matches) > 1 or (matches and matches[0].kind != kind):
            raise ValueError("Hostname matches multiple records or a different resource kind")
        if matches:
            return matches[0]

    # Older agents registered some resources without a hostname. Match by
    # name only inside that legacy, unscoped registration path.
    candidates = team_nodes.where(
        Node.name == data["name"], Node.kind == kind, Node.inventory_source_id.is_(None)
    )
    if hostname:
        candidates = candidates.where(Node.hostname.is_(None))
    result = await db.execute(candidates.limit(2).with_for_update(of=Node))
    matches = list(result.scalars())
    if len(matches) > 1:
        raise ValueError("Name matches multiple legacy registration records")
    return matches[0] if matches else None


async def _parent_for_registration(
    db: AsyncSession, *, team_id: uuid.UUID, node: Node | None, data: dict
) -> uuid.UUID | None:
    hint = reported_parent(data)
    if not hint or (node and node.parent_node_id):
        return None
    candidates = select(Node.id).where(Node.team_id == team_id, Node.kind.not_in(KNOWLEDGE_KINDS))
    if node:
        candidates = candidates.where(Node.id != node.id)
    result = await db.scalars(candidates.where(Node.hostname == hint).limit(2))
    parents = list(result)
    if not parents:
        result = await db.scalars(candidates.where(Node.name == hint).limit(2))
        parents = list(result)
    if len(parents) != 1:
        return None
    parent_id = parents[0]
    await validate_parent_node_id(db, team_id=team_id, node_id=node.id if node else None, parent_node_id=parent_id)
    return parent_id


async def create_registration_token(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    label: str,
    created_by_id: uuid.UUID,
    max_uses: int | None = None,
    allowed_kinds: list[str] | None = None,
    expires_in_days: int | None = None,
) -> tuple[RegistrationToken, str]:
    token, token_hash, token_prefix = generate_opaque_token(prefix=REGISTRATION_TOKEN_PREFIX)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=expires_in_days)
        if expires_in_days
        else None
    )
    rt = RegistrationToken(
        team_id=team_id,
        label=label,
        token_hash=token_hash,
        token_prefix=token_prefix,
        created_by_id=created_by_id,
        max_uses=max_uses,
        allowed_kinds=allowed_kinds,
        expires_at=expires_at,
    )
    db.add(rt)
    await db.flush()
    return rt, token


async def list_registration_tokens(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
) -> list[RegistrationToken]:
    res = await db.execute(
        select(RegistrationToken)
        .options(joinedload(RegistrationToken.created_by))
        .where(RegistrationToken.team_id == team_id)
        .order_by(RegistrationToken.created_at.desc())
    )
    return list(res.scalars().unique().all())


async def get_registration_token_by_id(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    token_id: uuid.UUID,
) -> RegistrationToken | None:
    res = await db.execute(
        select(RegistrationToken)
        .where(RegistrationToken.team_id == team_id)
        .where(RegistrationToken.id == token_id)
    )
    return res.scalar_one_or_none()


async def get_registration_token_by_value(
    db: AsyncSession,
    *,
    token: str,
) -> RegistrationToken | None:
    res = await db.execute(
        select(RegistrationToken)
        .options(joinedload(RegistrationToken.team))
        .where(RegistrationToken.token_hash == hash_opaque_token(token))
    )
    return res.scalar_one_or_none()


async def revoke_registration_token(
    db: AsyncSession,
    *,
    rt: RegistrationToken,
) -> None:
    rt.is_active = False
    await db.flush()


async def register_or_update_node_with_token(
    db: AsyncSession,
    *,
    rt: RegistrationToken,
    data: dict,
    allow_create: bool = True,
) -> tuple[Node | None, bool]:
    """Register by hostname, maintaining any existing owner's curation."""
    existing = await _find_existing_node_for_registration(db, team_id=rt.team_id, data=data)
    if existing is None and not allow_create:
        return None, False

    now = datetime.now(timezone.utc)
    rt.last_used_at = now
    if existing and existing.inventory_source_id:
        # A legacy heartbeat can identify an already-managed node, while
        # only its reconciler can update the managed fields.
        observe_node(existing, now=now, source="register-node", content_changed=False)
        await db.flush()
        return existing, False

    parent_id = await _parent_for_registration(db, team_id=rt.team_id, node=existing, data=data)
    patch, values = collector_patch(
        existing,
        data,
        legacy_managed=has_legacy_observations(existing),
        parent_id=parent_id,
    )
    if existing:
        for key, value in patch.items():
            setattr(existing, key, value)
        existing.collector_values = values
        observe_node(existing, now=now, source="register-node", content_changed=bool(patch))
        await db.flush()
        return existing, False

    node = Node(team_id=rt.team_id, external_id=data.get("external_id"), collector_values=values, **patch)
    observe_node(node, now=now, source="register-node", content_changed=True)
    db.add(node)
    rt.use_count += 1
    await db.flush()
    return node, True
