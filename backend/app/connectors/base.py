from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


class ConnectorError(Exception):
    """Base error for source connectors."""


class InvalidSourceError(ConnectorError):
    """URL or identifier is not a supported source."""


class SourceFetchError(ConnectorError):
    """Network or upstream failure while reading a source."""


@dataclass(frozen=True)
class RawImageCandidate:
    """Кандидат изображения из коннектора (внешний URL или уже скачанные байты)."""

    source_url: str | None = None
    raw_bytes: bytes | None = None


@dataclass(frozen=True)
class RawComment:
    """Публичный комментарий, полученный из внешнего источника."""

    external_id: str
    body_text: str
    parent_external_id: str | None = None
    reply_depth: int = 0
    author_label: str | None = None
    score: int | None = None
    published_at: datetime | None = None


@dataclass(frozen=True)
class RawPublication:
    """Raw record from a connector, before normalization / AI."""

    external_id: str
    original_url: str
    title: str | None
    body_text: str
    published_at: datetime | None
    author: str | None = None
    raw_payload: dict[str, Any] = field(default_factory=dict)
    image_candidates: list[RawImageCandidate] = field(default_factory=list)
    comments: list[RawComment] = field(default_factory=list)


@dataclass(frozen=True)
class FetchResult:
    source_name: str
    source_external_id: str
    canonical_url: str
    items: list[RawPublication]


class SourceConnector(Protocol):
    """Fetches raw publications. Normalization into FeedItem semantics is a later stage."""

    def fetch(self, canonical_url: str) -> FetchResult: ...
