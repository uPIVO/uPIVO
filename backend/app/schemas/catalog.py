"""Request and response models for per-user sources and topics.

Callers pass an existing users.id. The HTTP routes require that user's bearer token.
"""

from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.models.enums import SourceType


class SourcePreviewRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4096)


class SourcePreviewResponse(BaseModel):
    platform: SourceType
    canonical_url: str
    external_id: str | None = None
    name: str
    existing_source_id: int | None = None


class SourceAttachRequest(BaseModel):
    type: SourceType
    url: str = Field(min_length=1, max_length=4096)
    name: str | None = Field(default=None, max_length=255)


class SourceEnabledRequest(BaseModel):
    enabled: bool


class SourceUpdateRequest(BaseModel):
    enabled: bool | None = None
    url: str | None = Field(default=None, min_length=1, max_length=4096)
    name: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def _validate_non_empty(self) -> "SourceUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Укажите хотя бы одно поле для обновления: enabled, url или name")
        if "enabled" in self.model_fields_set and self.enabled is None:
            raise ValueError("Поле enabled должно быть булевым значением")
        if "url" in self.model_fields_set and self.url is None:
            raise ValueError("Поле url не может быть null")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Поле name не может быть null")
        return self


class SourceLinkResponse(BaseModel):
    id: int
    user_id: int
    source_id: int
    enabled: bool
    type: SourceType
    name: str
    canonical_url: str
    external_id: str | None
    status: str = "active"
    last_synced_at: datetime | None = None
    error_reason: str | None = None
    created_at: datetime


class TopicCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    parent_id: int | None = Field(default=None, ge=1)


class TopicUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None


class TopicItemRequest(BaseModel):
    feed_item_id: int = Field(ge=1)


class TopicResponse(BaseModel):
    id: int
    user_id: int
    name: str
    description: str | None
    parent_id: int | None
    feed_item_ids: list[int]
    created_at: datetime
    updated_at: datetime | None
