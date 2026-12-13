from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.dto import ContentUnitInput, ImportanceResult, RelevanceResult, SummaryResult

if TYPE_CHECKING:
    from app.models.content_cluster import ContentCluster
    from app.models.feed_item import FeedItem

_INPUT_FINGERPRINT = r"^input-v1:[0-9a-f]{64}$"
_INTERESTS_FINGERPRINT = r"^interests-v1:[0-9a-f]{64}$"
_SUMMARY_LINEAGE_FINGERPRINT = r"^summary-lineage-v1:[0-9a-f]{64}$"


class StoredSummaryResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["current", "stale"]
    input_fingerprint: str = Field(pattern=_INPUT_FINGERPRINT)
    result: SummaryResult
    # Добавлено аддитивно: метаданные без поля читаются как False.
    title_generated_by_ai: bool = False


class StaleSummaryCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["stale"] = "stale"
    input_fingerprint: str = Field(pattern=_INPUT_FINGERPRINT)
    result: SummaryResult


class SummaryResultHistory(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    last_good: StoredSummaryResult | None = None
    stale_candidate: StaleSummaryCandidate | None = None


class StoredImportanceResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["current", "stale"]
    input_fingerprint: str = Field(pattern=_INPUT_FINGERPRINT)
    summary_lineage_fingerprint: str = Field(pattern=_SUMMARY_LINEAGE_FINGERPRINT)
    result: ImportanceResult


class StaleImportanceCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["stale"] = "stale"
    input_fingerprint: str = Field(pattern=_INPUT_FINGERPRINT)
    summary_lineage_fingerprint: str = Field(pattern=_SUMMARY_LINEAGE_FINGERPRINT)
    result: ImportanceResult


class ImportanceResultHistory(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    last_good: StoredImportanceResult | None = None
    stale_candidate: StaleImportanceCandidate | None = None


class RelevanceDispatchReceipt(BaseModel):
    """Квитанция успешной постановки персональной оценки в брокер.

    Привязана к входу единицы и к происхождению выжимки: после изменения текста,
    состава или выжимки старая квитанция не совпадает, и следующий запуск снова
    ставит задачу. Квитанция подтверждает только факт принятия сообщения
    брокером, а не доставку или выполнение оценки.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    input_fingerprint: str = Field(pattern=_INPUT_FINGERPRINT)
    summary_lineage_fingerprint: str = Field(pattern=_SUMMARY_LINEAGE_FINGERPRINT)


class FeedItemAIMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[2] = 2
    summary: SummaryResultHistory = Field(default_factory=SummaryResultHistory)
    importance: ImportanceResultHistory = Field(default_factory=ImportanceResultHistory)
    # Добавлено аддитивно: метаданные без поля читаются как отсутствие квитанции.
    relevance_dispatch: RelevanceDispatchReceipt | None = None


class StoredRelevanceResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["current", "stale"]
    input_fingerprint: str = Field(pattern=r"^v1:[0-9a-f]{64}$")
    source_input_fingerprint: str = Field(pattern=_INPUT_FINGERPRINT)
    summary_lineage_fingerprint: str = Field(pattern=_SUMMARY_LINEAGE_FINGERPRINT)
    interests_fingerprint: str = Field(pattern=_INTERESTS_FINGERPRINT)
    result: RelevanceResult


class StaleRelevanceCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["stale"] = "stale"
    input_fingerprint: str = Field(pattern=r"^v1:[0-9a-f]{64}$")
    source_input_fingerprint: str = Field(pattern=_INPUT_FINGERPRINT)
    summary_lineage_fingerprint: str = Field(pattern=_SUMMARY_LINEAGE_FINGERPRINT)
    interests_fingerprint: str = Field(pattern=_INTERESTS_FINGERPRINT)
    result: RelevanceResult


class RelevanceResultHistory(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    last_good: StoredRelevanceResult | None = None
    stale_candidate: StaleRelevanceCandidate | None = None


class UserItemScoreAIMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[2] = 2
    relevance: RelevanceResultHistory = Field(default_factory=RelevanceResultHistory)


def summary_lineage_fingerprint(result: SummaryResult) -> str:
    payload: dict[str, str] = {
        "generation_fingerprint": result.fingerprint,
        "summary_text": result.summary,
    }
    title = getattr(result, "title", None)
    if title is not None:
        payload["title"] = title
    deep_summary = getattr(result, "deep_summary", None)
    if deep_summary is not None:
        payload["deep_summary"] = deep_summary
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"summary-lineage-v1:{digest}"


def _extract_summary_result_field(row: FeedItem | ContentCluster | None, field: str) -> str | None:
    if row is None:
        return None
    metadata = getattr(row, "ai_metadata", None)
    if not isinstance(metadata, dict):
        return None
    summary_section = metadata.get("summary")
    if not isinstance(summary_section, dict):
        return None
    last_good = summary_section.get("last_good")
    if not isinstance(last_good, dict):
        return None
    result = last_good.get("result")
    if not isinstance(result, dict):
        return None
    value = result.get(field)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def extract_deep_summary(row: FeedItem | ContentCluster | None) -> str | None:
    """Read `deep_summary` safely from `row.ai_metadata`."""
    return _extract_summary_result_field(row, "deep_summary")


def extract_ai_title(row: FeedItem | ContentCluster | None) -> str | None:
    """Read AI-generated `title` safely from `row.ai_metadata`."""
    return _extract_summary_result_field(row, "title")


def content_input_fingerprint(unit: ContentUnitInput) -> str:
    encoded = json.dumps(
        unit.model_dump(mode="json", exclude_none=True),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"input-v1:{digest}"


def interests_input_fingerprint(interests: list[str]) -> str:
    encoded = json.dumps(interests, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"interests-v1:{digest}"
