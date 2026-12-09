from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


MatchBy = Literal["url", "hostname", "name"]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class TagsAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tags"]
    add: list[Tag] = Field(default_factory=list, max_length=50)
    remove: list[Tag] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_changes(self) -> TagsAction:
        if not self.add and not self.remove:
            raise ValueError("Enter a tag to add or remove")
        if set(self.add) & set(self.remove):
            raise ValueError("A tag cannot be added and removed in the same batch")
        return self


class CollectionAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["collection"]
    collection_id: uuid.UUID
    membership: Literal["add", "remove"] = "add"


class ParentAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["parent"]
    parent_id: uuid.UUID | None


class KnowledgeAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["knowledge"]
    kind: Literal["link", "document", "channel"] = "link"


OrganizationAction = Annotated[
    TagsAction | CollectionAction | ParentAction | KnowledgeAction,
    Field(discriminator="type"),
]


class OrganizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    action: OrganizationAction

    @model_validator(mode="after")
    def validate_selection(self) -> OrganizationRequest:
        if len(set(self.node_ids)) != len(self.node_ids):
            raise ValueError("Each selected resource must appear only once")
        return self


class OrganizationApply(OrganizationRequest):
    preview_token: str = Field(min_length=1, max_length=2048)


class OrganizationReference(BaseModel):
    id: uuid.UUID
    name: str


class OrganizationResource(OrganizationReference):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    hostname: str | None
    url: str | None
    lifecycle_status: str


class OrganizationChange(BaseModel):
    field: Literal["tags", "collection", "parent", "kind"]
    before: list[str] | OrganizationReference | str | None
    after: list[str] | OrganizationReference | str | None


class OrganizationRow(BaseModel):
    id: uuid.UUID
    resource: OrganizationResource | None = None
    change: OrganizationChange | None = None
    conflict: str | None = None


class OrganizationPreview(BaseModel):
    rows: list[OrganizationRow]
    affected: int
    unchanged: int
    conflicts: int
    preview_token: str | None = None


class ResourceCandidates(BaseModel):
    resources: list[OrganizationResource]
    next_offset: int | None


class DuplicateResource(BaseModel):
    resource: OrganizationResource
    key: str
    matches: int


class DuplicateCandidates(BaseModel):
    resources: list[DuplicateResource]
    next_offset: int | None
