from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator


class NodeCreate(BaseModel):
    summary: str | None = Field(default=None, max_length=20000)
    source_name: str | None = Field(default=None, max_length=120)
    document_created_at: AwareDatetime | None = Field(default=None, description="Remote document creation time, including timezone; supplied manually or by an integration.")
    document_updated_at: AwareDatetime | None = Field(default=None, description="Remote document modification time, including timezone; independent of NodeByte updates.")
    kind: str = Field(default="device", max_length=30)
    name: str = Field(min_length=1, max_length=200)
    hostname: str | None = Field(default=None, max_length=255)
    parent_node_id: uuid.UUID | None = None
    ip: str | None = Field(default=None, max_length=64)
    url: str | None = Field(default=None, max_length=2048)
    tags: list[str] = Field(default_factory=list)
    meta: dict = Field(default_factory=dict)
    notes: str | None = None
    external_id: str | None = Field(default=None, max_length=255)


class NodeUpdate(BaseModel):
    summary: str | None = Field(default=None, max_length=20000)
    source_name: str | None = Field(default=None, max_length=120)
    document_created_at: AwareDatetime | None = None
    document_updated_at: AwareDatetime | None = None
    kind: str | None = Field(default=None, max_length=30)
    name: str | None = Field(default=None, max_length=200)
    hostname: str | None = Field(default=None, max_length=255)
    parent_node_id: uuid.UUID | None = None
    ip: str | None = Field(default=None, max_length=64)
    url: str | None = Field(default=None, max_length=2048)
    tags: list[str] | None = None
    meta: dict | None = None
    notes: str | None = None
    last_seen_at: datetime | None = None
    last_seen_source: str | None = Field(default=None, max_length=100)
    external_id: str | None = Field(default=None, max_length=255)


class NodePublic(BaseModel):
    summary: str | None = None
    source_name: str | None = None
    document_created_at: datetime | None = None
    document_updated_at: datetime | None = None
    id: uuid.UUID
    team_id: uuid.UUID
    parent_node_id: uuid.UUID | None
    inventory_source_id: uuid.UUID | None
    external_id: str | None
    kind: str
    name: str
    hostname: str | None
    ip: str | None
    url: str | None
    tags: list[str]
    meta: dict
    notes: str | None
    last_seen_at: datetime | None
    last_seen_source: str | None
    lifecycle_status: str
    reviewed_at: datetime | None
    reviewed_by_id: uuid.UUID | None
    reviewed_by_email: str | None = None
    owner_user_id: uuid.UUID | None
    owner_email: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class NodeBrowseQuery(BaseModel):
    scope: Literal["inventory", "knowledge", "all"] = "inventory"
    q: str | None = Field(default=None, max_length=2048)
    collection_id: uuid.UUID | None = None
    exclude_collection_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    kind: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    has_url: bool | None = None
    is_orphan: bool | None = None
    lifecycle_status: list[Literal["active", "ignored", "retired"]] = Field(
        default_factory=lambda: ["active"]
    )
    stale_after_days: int | None = Field(default=None, ge=1, le=3650)
    group_roots: bool = False
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class NodeBrowseItem(NodePublic):
    child_count: int
    parent_name: str | None


class NodeFacetValue(BaseModel):
    value: str
    count: int


class NodeBrowseFacets(BaseModel):
    kinds: list[NodeFacetValue]
    tags: list[NodeFacetValue]


class NodeBrowsePage(BaseModel):
    nodes: list[NodeBrowseItem]
    total: int
    page_total: int
    next_offset: int | None
    facets: NodeBrowseFacets


class ParentOptionsPage(BaseModel):
    nodes: list[NodePublic]
    total: int
    next_offset: int | None


class BulkDeleteRequest(BaseModel):
    node_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class BulkTagRequest(BaseModel):
    node_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_add_or_remove(self) -> "BulkTagRequest":
        if not self.add and not self.remove:
            raise ValueError("At least one of 'add' or 'remove' must be provided")
        return self


class BulkActionResponse(BaseModel):
    affected: int


class StaleReviewDecision(BaseModel):
    node_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    lifecycle_status: str
    owner_user_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _valid_status(self) -> "StaleReviewDecision":
        if self.lifecycle_status not in {"active", "ignored", "retired"}:
            raise ValueError("lifecycle_status must be active, ignored, or retired")
        return self


class StaleReviewSummary(BaseModel):
    stale_after_days: int
    pending: int
    ignored: int
    retired: int
    total_stale: int


class StaleReviewQueue(BaseModel):
    summary: StaleReviewSummary
    nodes: list[NodePublic]


class TagCount(BaseModel):
    tag: str
    count: int


class NodeLastSeenStats(BaseModel):
    last_24h: int
    last_7d: int
    last_30d: int
    never: int


class NodeStats(BaseModel):
    total: int
    by_kind: dict[str, int]
    last_seen: NodeLastSeenStats
    top_tags: list[TagCount]
    ip_segments: list["IpSegmentCount"] = Field(default_factory=list)
    ip_family_nodes: dict[str, int] = Field(default_factory=dict)


class IpSegmentCount(BaseModel):
    segment: str
    node_count: int
    address_count: int
