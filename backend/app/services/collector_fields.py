from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.orm.attributes import flag_modified

from app.models.node import Node

# These fields describe the observed asset. Older collector-owned rows did not
# store individual field provenance, so only these fields can be adopted as-is.
OBSERVED_FIELDS = ("name", "hostname", "ip")
COLLECTOR_FIELDS = (*OBSERVED_FIELDS, "url", "notes")


def mark_curated_fields(node: Node, data: dict) -> None:
    """Persist ownership when a user edits or clears an observed field."""
    state = node.collector_values or {}
    fields = set(state.get("curated_fields", ()))
    metadata = set(state.get("curated_meta", ()))
    reported_tags = set(state.get("tags", ()))
    for field in (*COLLECTOR_FIELDS, "parent_node_id"):
        if field in data and data[field] != getattr(node, field):
            fields.add(field)

    if "meta" in data:
        current = node.meta or {}
        incoming = data["meta"] or {}
        missing = object()
        metadata.update(
            key for key in current.keys() | incoming.keys() if current.get(key, missing) != incoming.get(key, missing)
        )
    if "tags" in data:
        reported_tags.update(set(node.tags or []) - set(data["tags"] or []))

    for key, values in (("curated_fields", fields), ("curated_meta", metadata), ("tags", reported_tags)):
        if values != set(state.get(key, ())):
            state = {**state, key: sorted(values)}
    if state != (node.collector_values or {}):
        node.collector_values = state


def has_legacy_observations(node: Node | None, *, source_id: uuid.UUID | None = None) -> bool:
    return bool(node and not (node.collector_values or {}).get("observed") and (
        (source_id and node.inventory_source_id == source_id) or node.last_seen_source == "register-node"
    ))


def reported_parent(data: dict) -> str | None:
    meta = data.get("meta") or {}
    value = data.get("parent_hostname") or meta.get("parent_hostname") or meta.get("docker_host") or meta.get("lxd_host")
    return value if isinstance(value, str) else None


def collector_patch(
    node: Node | None,
    data: dict,
    *,
    legacy_managed: bool = False,
    parent_id: uuid.UUID | None = None,
) -> tuple[dict, dict]:
    """Plan the visible patch and the provenance of the collector's own writes."""
    state = (node.collector_values or {}) if node else {}
    fields = dict(state.get("fields", {}))
    curated_fields = set(state.get("curated_fields", ()))
    patch = {}
    for field in COLLECTOR_FIELDS:
        if field not in data or field in curated_fields:
            continue
        current = getattr(node, field) if node else None
        incoming = data[field]
        if field in fields:
            available = current == fields[field]
        else:
            available = current is None or (legacy_managed and field in OBSERVED_FIELDS)
        if available:
            fields[field] = incoming
            if not node or current != incoming:
                patch[field] = incoming

    if not node:
        patch["kind"] = data.get("kind", "device")

    current_meta = (node.meta or {}) if node else {}
    meta = dict(current_meta)
    meta_fields = dict(state.get("meta", {}))
    curated_meta = set(state.get("curated_meta", ()))
    incoming_meta = dict(data.get("meta") or {})
    parent_hint = reported_parent(data)
    # A parent selected by a user takes precedence over an inference.
    previous_parent = state.get("parent_id")
    allow_inferred_parent = not node or (
        "parent_node_id" not in curated_fields and node.parent_node_id is None and previous_parent is None
    )
    if allow_inferred_parent and parent_id:
        patch["parent_node_id"] = parent_id
        previous_parent = str(parent_id)
        incoming_meta.pop("parent_hostname", None)
        if (
            "parent_hostname" not in curated_meta and "parent_hostname" in meta_fields
            and meta.get("parent_hostname") == meta_fields["parent_hostname"]
        ):
            meta.pop("parent_hostname", None)
            meta_fields.pop("parent_hostname")
    elif allow_inferred_parent and parent_hint:
        incoming_meta.setdefault("parent_hostname", parent_hint)
    elif not allow_inferred_parent:
        incoming_meta.pop("parent_hostname", None)

    for key, incoming in incoming_meta.items():
        if key in curated_meta:
            continue
        if (key in meta_fields and key in meta and meta[key] == meta_fields[key]) or (key not in meta_fields and key not in meta):
            meta[key] = incoming
            meta_fields[key] = incoming
    if meta != current_meta:
        patch["meta"] = meta

    current_tags = (node.tags or []) if node else []
    reported_tags = dict.fromkeys(state.get("tags", []))
    tags = list(current_tags)
    seen = set(tags)
    for tag in data.get("tags", []):
        if tag and tag not in seen and tag not in reported_tags:
            tags.append(tag)
            seen.add(tag)
        if tag:
            reported_tags[tag] = None
    if tags != current_tags:
        patch["tags"] = tags

    return patch, {
        **state,
        "observed": True,
        "fields": fields,
        "meta": meta_fields,
        "tags": list(reported_tags),
        "parent_id": previous_parent,
    }


def observe_node(node: Node, *, now: datetime, source: str, content_changed: bool) -> None:
    node.last_seen_at = now
    node.last_seen_source = source
    if content_changed:
        node.updated_at = now
    elif node.updated_at is not None:
        # Supply the existing timestamp explicitly so the ORM column's default
        # on-update behavior does not move records on observation-only writes.
        flag_modified(node, "updated_at")
