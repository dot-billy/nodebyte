from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import (
    Select,
    Text,
    and_,
    case,
    cast,
    column,
    delete as sa_delete,
    func,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload

from app.models.node import KNOWLEDGE_KINDS, Node
from app.models.collection import CollectionNode
from app.schemas.nodes import (
    IpSegmentCount,
    NodeBrowseFacets,
    NodeBrowseItem,
    NodeBrowsePage,
    NodeBrowseQuery,
    NodeFacetValue,
    NodeLastSeenStats,
    NodePublic,
    NodeStats,
    ParentOptionsPage,
    StaleReviewQueue,
    StaleReviewSummary,
    TagCount,
)
from app.services.collector_fields import mark_curated_fields


def _matching_nodes(
    *,
    team_id: uuid.UUID,
    q: str | None = None,
    scope: str | None = None,
    collection_id: uuid.UUID | None = None,
    exclude_collection_id: uuid.UUID | None = None,
    parent_id: uuid.UUID | None = None,
    kind: list[str] | None = None,
    has_url: bool | None = None,
    tags: list[str] | None = None,
    is_orphan: bool | None = None,
    lifecycle_status: list[str] | None = None,
    stale_after_days: int | None = None,
    legacy_filters: bool = False,
) -> Select:
    stmt = select(Node).where(Node.team_id == team_id)
    if parent_id is not None:
        stmt = stmt.where(Node.parent_node_id == parent_id)
    if scope == "knowledge":
        stmt = stmt.where(Node.kind.in_(KNOWLEDGE_KINDS))
    elif scope == "inventory":
        stmt = stmt.where(Node.kind.not_in(KNOWLEDGE_KINDS))
    if collection_id is not None:
        stmt = stmt.where(Node.id.in_(select(CollectionNode.node_id).where(CollectionNode.collection_id == collection_id)))
    if exclude_collection_id is not None:
        members = select(CollectionNode.node_id).where(CollectionNode.collection_id == exclude_collection_id)
        stmt = stmt.where(Node.id.not_in(members))
    if q and (term := q.strip()):
        fields = (
            Node.name, Node.hostname, Node.ip, Node.url, Node.summary,
            Node.notes, Node.source_name, cast(Node.tags, Text),
        )
        if legacy_filters:
            stmt = stmt.where(or_(*(field.ilike(f"%{term}%") for field in fields)))
        else:
            stmt = stmt.where(or_(*(field.icontains(term, autoescape=True) for field in fields)))
    if kind:
        stmt = stmt.where(Node.kind.in_(kind))
    if has_url is True:
        stmt = stmt.where(Node.url.isnot(None))
    elif has_url is False:
        stmt = stmt.where(Node.url.is_(None))
    if tags:
        stmt = stmt.where(Node.tags.op("@>")(cast(tags, JSONB)))
    if is_orphan is True:
        stmt = stmt.where(Node.parent_node_id.is_(None))
    elif is_orphan is False:
        stmt = stmt.where(Node.parent_node_id.isnot(None))
    if lifecycle_status:
        stmt = stmt.where(Node.lifecycle_status.in_(lifecycle_status))
    if stale_after_days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=stale_after_days)
        stale = (
            or_(Node.last_seen_at.is_(None), Node.last_seen_at < cutoff)
            if legacy_filters
            else _stale_condition(cutoff)
        )
        stmt = stmt.where(stale)
    return stmt


def _node_order(q: str | None) -> tuple:
    recent = (Node.updated_at.desc(), Node.id.asc())
    if not q or not (term := q.strip()):
        return recent
    identity_fields = (Node.name, Node.hostname, Node.ip, Node.url)
    relevance = case(
        (or_(*(func.lower(field) == func.lower(term) for field in identity_fields)), 0),
        (or_(*(field.icontains(term, autoescape=True) for field in identity_fields)), 1),
        else_=2,
    )
    return (relevance, *recent)


async def list_nodes(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    q: str | None = None,
    scope: str | None = None,
    collection_id: uuid.UUID | None = None,
    parent_id: uuid.UUID | None = None,
    kind: list[str] | None = None,
    has_url: bool | None = None,
    tags: list[str] | None = None,
    is_orphan: bool | None = None,
    lifecycle_status: list[str] | None = None,
    stale_after_days: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Node]:
    stmt = (
        _matching_nodes(
            team_id=team_id, q=q, scope=scope, collection_id=collection_id, parent_id=parent_id,
            kind=kind, has_url=has_url, tags=tags, is_orphan=is_orphan,
            lifecycle_status=lifecycle_status, stale_after_days=stale_after_days, legacy_filters=True,
        )
        .options(joinedload(Node.owner), joinedload(Node.reviewed_by))
        .order_by(*_node_order(q))
        .limit(limit)
        .offset(offset)
    )
    res = await db.execute(stmt)
    return list(res.scalars().all())


def _browse_query(team_id: uuid.UUID, query: NodeBrowseQuery, *exclude: str) -> Select:
    return _matching_nodes(
        team_id=team_id,
        **query.model_dump(exclude={"group_roots", "limit", "offset", *exclude}),
    )


def _next_offset(offset: int, length: int, total: int) -> int | None:
    return offset + length if length and offset + length < total else None


def _json_array(value):
    return case((func.jsonb_typeof(value) == "array", value), else_=func.jsonb_build_array())


def _tag_counts(stmt: Select) -> Select:
    values = func.jsonb_array_elements_text(_json_array(Node.tags))
    tags = values.table_valued("value").render_derived().lateral()
    return (
        stmt.with_only_columns(
            tags.c.value, func.count(func.distinct(Node.id)).label("count"), maintain_column_froms=True,
        )
        .join(tags, true())
        .where(tags.c.value.is_not(None))
        .group_by(tags.c.value)
    )


async def _browse_facets(
    db: AsyncSession, *, team_id: uuid.UUID, query: NodeBrowseQuery,
) -> NodeBrowseFacets:
    kind_rows = await db.execute(
        _browse_query(team_id, query, "kind")
        .with_only_columns(Node.kind, func.count())
        .group_by(Node.kind)
        .order_by(Node.kind)
    )
    tag_rows = await db.execute(_tag_counts(_browse_query(team_id, query, "tags")).order_by("value"))
    return NodeBrowseFacets(
        kinds=[NodeFacetValue(value=value, count=count) for value, count in kind_rows],
        tags=[NodeFacetValue(value=value, count=count) for value, count in tag_rows],
    )


async def browse_nodes(
    db: AsyncSession, *, team_id: uuid.UUID, query: NodeBrowseQuery,
) -> NodeBrowsePage:
    # Match all levels before slicing. This lets a child surface when its parent
    # isn't in this scope, and keeps counts independent of the requested page.
    matching = (
        _browse_query(team_id, query, "parent_id")
        .with_only_columns(Node.id, Node.parent_node_id)
        .cte("matching_nodes")
    )
    page = select(matching)
    if query.parent_id is not None:
        page = page.where(matching.c.parent_node_id == query.parent_id)
    elif query.group_roots:
        page = page.where(
            or_(matching.c.parent_node_id.is_(None), matching.c.parent_node_id.not_in(select(matching.c.id)))
        )
    page = page.cte("eligible_page_rows")
    totals = select(
        select(func.count()).select_from(page if query.parent_id else matching).scalar_subquery().label("total"),
        select(func.count()).select_from(page).scalar_subquery().label("page_total"),
    ).cte("browse_totals")
    child_counts = (
        select(matching.c.parent_node_id, func.count().label("total"))
        .where(matching.c.parent_node_id.is_not(None))
        .group_by(matching.c.parent_node_id)
        .subquery()
    )
    parent = aliased(Node)
    entries = (
        select(Node.id)
        .join(page, page.c.id == Node.id)
        .order_by(*_node_order(query.q))
        .offset(query.offset)
        .limit(query.limit)
        .cte("browse_entries")
    )
    rows = (
        await db.execute(
            select(Node, func.coalesce(child_counts.c.total, 0), parent.name, totals.c.total, totals.c.page_total)
            .select_from(totals)
            .outerjoin(entries, true())
            .outerjoin(Node, Node.id == entries.c.id)
            .outerjoin(child_counts, child_counts.c.parent_node_id == Node.id)
            .outerjoin(parent, and_(parent.team_id == team_id, parent.id == Node.parent_node_id))
            .options(joinedload(Node.owner), joinedload(Node.reviewed_by))
            .order_by(*_node_order(query.q))
        )
    ).all()
    total, page_total = rows[0].total, rows[0].page_total
    nodes = [
        NodeBrowseItem(
            **NodePublic.model_validate(node).model_dump(),
            child_count=count, parent_name=name,
        )
        for node, count, name, _, _ in rows if node is not None
    ]
    return NodeBrowsePage(
        nodes=nodes,
        total=total,
        page_total=page_total,
        next_offset=_next_offset(query.offset, len(nodes), page_total),
        facets=await _browse_facets(db, team_id=team_id, query=query),
    )


async def list_nodes_for_export(
    db: AsyncSession, *, team_id: uuid.UUID, query: NodeBrowseQuery,
) -> list[Node]:
    stmt = _browse_query(team_id, query).order_by(*_node_order(query.q))
    return list((await db.scalars(stmt)).all())


async def get_parent_options(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    q: str | None,
    node_id: uuid.UUID | None,
    scope: str,
    limit: int,
    offset: int,
) -> ParentOptionsPage:
    stmt = _matching_nodes(team_id=team_id, q=q, scope=scope, lifecycle_status=["active"])
    if node_id is not None:
        descendants = (
            select(Node.id)
            .where(Node.team_id == team_id, Node.id == node_id)
            .cte("excluded_parent_ids", recursive=True)
        )
        # UNION closes over existing cycles too, so the picker cannot loop.
        descendants = descendants.union(
            select(Node.id).join(descendants, Node.parent_node_id == descendants.c.id)
            .where(Node.team_id == team_id)
        )
        stmt = stmt.where(Node.id.not_in(select(descendants.c.id)))
    total = await db.scalar(stmt.with_only_columns(func.count(Node.id)))
    nodes = (
        await db.scalars(
            stmt.options(joinedload(Node.owner), joinedload(Node.reviewed_by))
            .order_by(*_node_order(q))
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return ParentOptionsPage(
        nodes=[NodePublic.model_validate(node) for node in nodes],
        total=total or 0,
        next_offset=_next_offset(offset, len(nodes), total or 0),
    )


async def count_nodes(db: AsyncSession, *, team_id: uuid.UUID) -> int:
    res = await db.execute(select(func.count()).select_from(Node).where(Node.team_id == team_id))
    return res.scalar_one()


async def get_node_stats(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    scope: str | None = None,
    lifecycle_status: list[str] | None = None,
    top_tags_limit: int = 10,
) -> NodeStats:
    matching = _matching_nodes(team_id=team_id, scope=scope, lifecycle_status=lifecycle_status)
    now = datetime.now(timezone.utc)
    kind_metrics = (
        await db.execute(matching.with_only_columns(
            Node.kind,
            func.count(Node.id).label("node_count"),
            func.count(Node.id).filter(Node.last_seen_at >= now - timedelta(hours=24)).label("last_24h"),
            func.count(Node.id).filter(Node.last_seen_at >= now - timedelta(days=7)).label("last_7d"),
            func.count(Node.id).filter(Node.last_seen_at >= now - timedelta(days=30)).label("last_30d"),
            func.count(Node.id).filter(Node.last_seen_at.is_(None)).label("never"),
        ).group_by(Node.kind))
    ).all()
    by_kind = {row.kind: row.node_count for row in kind_metrics}

    tag_counts = _tag_counts(matching)
    tag_rows = await db.execute(
        tag_counts.order_by(tag_counts.selected_columns["count"].desc(), "value").limit(top_tags_limit)
    )

    # Some legacy collectors submitted an object or scalar instead of an
    # address list. Those records still contribute to the other aggregates.
    values = func.jsonb_array_elements(_json_array(Node.meta["ips"]))
    ip = values.table_valued(column("value", JSONB)).render_derived().lateral()
    ips = (
        matching.with_only_columns(
            Node.id.label("node_id"),
            func.coalesce(ip.c.value["network"].astext, ip.c.value["interface"].astext, "unknown").label("segment"),
            ip.c.value["family"].astext.label("family"),
        )
        .join(ip, true())
        .where(func.jsonb_typeof(ip.c.value) == "object")
        .cte("node_addresses")
    )
    node_count = func.count(func.distinct(ips.c.node_id))
    address_count = func.count()
    ip_rows = await db.execute(
        select(ips.c.segment, node_count, address_count)
        .where(ips.c.segment != "")
        .group_by(ips.c.segment)
        .order_by(node_count.desc(), address_count.desc(), ips.c.segment)
        .limit(10)
    )
    family_rows = await db.execute(
        select(ips.c.family, node_count)
        .where(ips.c.family != "")
        .group_by(ips.c.family)
        .order_by(node_count.desc(), ips.c.family)
    )

    return NodeStats(
        total=sum(by_kind.values()),
        by_kind=by_kind,
        last_seen=NodeLastSeenStats(
            last_24h=sum(row.last_24h for row in kind_metrics),
            last_7d=sum(row.last_7d for row in kind_metrics),
            last_30d=sum(row.last_30d for row in kind_metrics),
            never=sum(row.never for row in kind_metrics),
        ),
        top_tags=[TagCount(tag=value, count=count) for value, count in tag_rows],
        ip_segments=[
            IpSegmentCount(segment=segment, node_count=nodes, address_count=addresses)
            for segment, nodes, addresses in ip_rows
        ],
        ip_family_nodes={family: count for family, count in family_rows},
    )


async def get_node(db: AsyncSession, *, team_id: uuid.UUID, node_id: uuid.UUID) -> Node | None:
    res = await db.execute(
        select(Node)
        .options(joinedload(Node.owner), joinedload(Node.reviewed_by))
        .where(Node.team_id == team_id)
        .where(Node.id == node_id)
    )
    return res.scalar_one_or_none()

async def validate_parent_node_id(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    node_id: uuid.UUID | None,
    parent_node_id: uuid.UUID | None,
) -> None:
    if parent_node_id is None:
        return

    parent = await get_node(db, team_id=team_id, node_id=parent_node_id)
    if not parent:
        raise ValueError("Parent node not found")

    # For create flows we only need to validate existence in-team.
    if node_id is None:
        return

    if parent_node_id == node_id:
        raise ValueError("A node cannot be its own parent")

    # Prevent cycles by walking up the parent chain starting at the proposed parent.
    seen: set[uuid.UUID] = set()
    current: uuid.UUID | None = parent_node_id
    while current is not None:
        if current == node_id:
            raise ValueError("This parent would create a cycle")
        if current in seen:
            raise ValueError("Cycle detected in existing relationships")
        seen.add(current)

        res = await db.execute(
            select(Node.parent_node_id)
            .where(Node.team_id == team_id)
            .where(Node.id == current)
        )
        current = res.scalar_one_or_none()


async def create_node(db: AsyncSession, *, team_id: uuid.UUID, data: dict) -> Node:
    node = Node(team_id=team_id, **data)
    db.add(node)
    await db.flush()
    return node


async def update_node(db: AsyncSession, *, node: Node, data: dict) -> Node:
    mark_curated_fields(node, data)
    for k, v in data.items():
        setattr(node, k, v)
    await db.flush()
    return node


async def delete_node(db: AsyncSession, *, node: Node) -> None:
    await db.delete(node)


async def bulk_delete_nodes(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    node_ids: list[uuid.UUID],
) -> int:
    stmt = (
        sa_delete(Node)
        .where(Node.team_id == team_id)
        .where(Node.id.in_(node_ids))
    )
    result = await db.execute(stmt)
    return result.rowcount  # type: ignore[return-value]


async def bulk_update_tags(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    node_ids: list[uuid.UUID],
    add: list[str] | None = None,
    remove: list[str] | None = None,
) -> int:
    stmt = select(Node).where(Node.team_id == team_id).where(Node.id.in_(node_ids))
    res = await db.execute(stmt)
    nodes = list(res.scalars().all())
    remove_set = set(remove or [])
    add_list = add or []
    for node in nodes:
        tags = [t for t in (node.tags or []) if t not in remove_set]
        for t in add_list:
            if t not in tags:
                tags.append(t)
        mark_curated_fields(node, {"tags": tags})
        node.tags = tags
    await db.flush()
    return len(nodes)


def _stale_condition(cutoff: datetime):
    return and_(
        Node.kind.not_in(KNOWLEDGE_KINDS),
        func.coalesce(Node.last_seen_at, Node.created_at) < cutoff,
    )


def _review_due_condition(cutoff: datetime):
    source_timestamp = func.coalesce(Node.last_seen_at, Node.created_at)
    return or_(
        Node.reviewed_at.is_(None),
        Node.reviewed_at < source_timestamp,
        Node.reviewed_at < cutoff,
    )


async def get_stale_review_queue(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    stale_after_days: int,
    limit: int = 200,
) -> StaleReviewQueue:
    cutoff = datetime.now(timezone.utc) - timedelta(days=stale_after_days)
    stale = _stale_condition(cutoff)
    due = _review_due_condition(cutoff)

    pending_stmt = (
        select(Node)
        .options(joinedload(Node.owner), joinedload(Node.reviewed_by))
        .where(Node.team_id == team_id)
        .where(Node.lifecycle_status == "active")
        .where(stale)
        .where(due)
        .order_by(Node.last_seen_at.asc().nullsfirst(), Node.name.asc())
        .limit(limit)
    )
    pending_nodes = list((await db.execute(pending_stmt)).scalars().unique().all())

    counts = await db.execute(
        select(
            func.count(Node.id).filter(
                and_(Node.lifecycle_status == "active", stale, due)
            ),
            func.count(Node.id).filter(and_(Node.lifecycle_status == "ignored", stale)),
            func.count(Node.id).filter(and_(Node.lifecycle_status == "retired", stale)),
            func.count(Node.id).filter(stale),
        ).where(Node.team_id == team_id)
    )
    pending, ignored, retired, total_stale = counts.one()
    return StaleReviewQueue(
        summary=StaleReviewSummary(
            stale_after_days=stale_after_days,
            pending=int(pending or 0),
            ignored=int(ignored or 0),
            retired=int(retired or 0),
            total_stale=int(total_stale or 0),
        ),
        nodes=pending_nodes,
    )


async def apply_stale_review_decision(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    node_ids: list[uuid.UUID],
    lifecycle_status: str,
    reviewed_by_id: uuid.UUID,
    owner_user_id: uuid.UUID | None,
) -> int:
    values: dict = {
        "lifecycle_status": lifecycle_status,
        "reviewed_at": datetime.now(timezone.utc),
        "reviewed_by_id": reviewed_by_id,
    }
    if owner_user_id is not None:
        values["owner_user_id"] = owner_user_id
    result = await db.execute(
        update(Node)
        .where(Node.team_id == team_id)
        .where(Node.id.in_(node_ids))
        .values(**values)
    )
    return result.rowcount  # type: ignore[return-value]
