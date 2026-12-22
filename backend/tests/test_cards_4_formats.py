"""Tests for the 4-card formats, dual summaries, AI policy, FeedService, and DigestService."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.analysis_metadata import (
    extract_ai_title,
    extract_deep_summary,
    interests_input_fingerprint,
    summary_lineage_fingerprint,
)
from app.ai.analysis_policy import load_analysis_policy
from app.ai.base import LLMError
from app.ai.dto import (
    ContentUnitInput,
    ImportanceResult,
    ImportanceWeights,
    RelevanceResult,
    SummaryResult,
)
from app.ai.importance import IMPORTANCE_AGGREGATION_VERSION, IMPORTANCE_WEIGHTS
from app.ai.openai_responses import OpenAISummaryAdapter
from app.ai.openrouter import OpenRouterAdapter
from app.ai.repository import ContentUnitAnalysisRepository, SaveDisposition
from app.ai.service import SummarizationService
from app.ai.summary_parser import (
    ParsedSummary,
    SummaryParseError,
    parse_dual_summary_output,
    parse_summary_output,
)
from app.core.config import Settings
from app.db.introspect import clear_introspection_cache, has_column, has_table
from app.db.session import get_db
from app.main import app
from app.models.enums import DigestType
from app.services.digest import _format_display_title
from app.services.feed import FeedService
from app.utils.text import estimate_reading_time_minutes, truncate_complete_sentences
from tests.auth_helpers import UserClient

_DECORATIVE_EMOJIS = ("⚡", "📌", "🔥", "🚀")


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _sample_unit(unit_id: int = 101) -> ContentUnitInput:
    return ContentUnitInput.model_validate(
        {
            "kind": "feed_item",
            "id": unit_id,
            "feed_items": [
                {
                    "feed_item_id": unit_id,
                    "title": "FastAPI 0.115: новый слой сериализации",
                    "body_text": (
                        "В релизе FastAPI 0.115 переработана валидация ответов через Pydantic v2. "
                        "Сериализация ускорилась до 25% на типовых JSON-нагрузках."
                    ),
                    "original_url": "https://habr.com/ru/articles/101/",
                    "published_at": "2026-12-10T09:00:00",
                    "source_name": "Habr / Python",
                }
            ],
        }
    )


def _openrouter_settings() -> Settings:
    return Settings(
        llm_provider="openrouter",
        llm_api_key=SecretStr("sk-test-openrouter"),
        llm_base_url="https://openrouter.ai/api/v1",
        llm_model="@preset/test-cards",
        llm_timeout_seconds=15,
    )


def _openai_settings() -> Settings:
    return Settings(
        openai_api_key=SecretStr("sk-test-openai"),
        openai_base_url="https://api.openai.com/v1",
        openai_model="gpt-5-mini",
        openai_timeout_seconds=15,
    )


@pytest.fixture
def sqlite_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users ("
                "  id INTEGER PRIMARY KEY,"
                "  email TEXT,"
                "  password_hash TEXT,"
                "  is_guest BOOLEAN NOT NULL DEFAULT 0,"
                "  last_active_at DATETIME,"
                "  guest_client_key_hash VARCHAR(64) UNIQUE,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  updated_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE sources ("
                "  id INTEGER PRIMARY KEY,"
                "  type TEXT NOT NULL,"
                "  name TEXT NOT NULL,"
                "  canonical_url TEXT NOT NULL,"
                "  external_id TEXT,"
                "  last_synced_at DATETIME,"
                "  created_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_sources ("
                "  id INTEGER PRIMARY KEY,"
                "  user_id INTEGER NOT NULL,"
                "  source_id INTEGER NOT NULL,"
                "  enabled BOOLEAN NOT NULL,"
                "  created_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE feed_items ("
                "  id INTEGER PRIMARY KEY,"
                "  source_id INTEGER NOT NULL,"
                "  external_id TEXT NOT NULL,"
                "  title TEXT,"
                "  body_text TEXT NOT NULL,"
                "  original_url TEXT NOT NULL,"
                "  author TEXT,"
                "  published_at DATETIME,"
                "  collected_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  raw_payload TEXT,"
                "  extracted_entities TEXT,"
                "  content_hash TEXT,"
                "  summary TEXT,"
                "  importance_score REAL,"
                "  ai_metadata TEXT,"
                "  processing_status TEXT DEFAULT 'normalized',"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  updated_at DATETIME,"
                "  comment_refresh_stage INTEGER NOT NULL DEFAULT 0,"
                "  last_comments_synced_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE feed_item_images ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  feed_item_id INTEGER NOT NULL,"
                "  storage_key TEXT NOT NULL,"
                "  mime_type TEXT NOT NULL,"
                "  size_bytes INTEGER NOT NULL,"
                "  width INTEGER,"
                "  height INTEGER,"
                "  position INTEGER NOT NULL DEFAULT 0,"
                "  is_primary BOOLEAN NOT NULL DEFAULT 0,"
                "  source_url TEXT,"
                "  sha256 TEXT,"
                "  caption TEXT,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE content_clusters ("
                "  id INTEGER PRIMARY KEY,"
                "  title TEXT,"
                "  summary TEXT,"
                "  importance_score REAL,"
                "  ai_metadata TEXT,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE cluster_items ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  cluster_id INTEGER NOT NULL,"
                "  feed_item_id INTEGER NOT NULL,"
                "  is_primary BOOLEAN NOT NULL DEFAULT 0"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_item_scores ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  user_id INTEGER NOT NULL,"
                "  feed_item_id INTEGER,"
                "  cluster_id INTEGER,"
                "  relevance_score REAL,"
                "  rank_score REAL,"
                "  reason TEXT,"
                "  calculated_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  analysis_metadata TEXT"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE community_opinion_summaries ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  target_kind TEXT NOT NULL,"
                "  feed_item_id INTEGER,"
                "  cluster_id INTEGER,"
                "  summary_text TEXT NOT NULL,"
                "  comment_count INTEGER NOT NULL,"
                "  input_fingerprint TEXT NOT NULL,"
                "  model_name TEXT,"
                "  generated_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE source_comments ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  feed_item_id INTEGER NOT NULL,"
                "  external_id TEXT NOT NULL,"
                "  parent_external_id TEXT,"
                "  reply_depth INTEGER NOT NULL DEFAULT 0,"
                "  author_label TEXT,"
                "  body_text TEXT NOT NULL,"
                "  score INTEGER,"
                "  selection_bucket TEXT NOT NULL DEFAULT 'latest',"
                "  published_at DATETIME,"
                "  collected_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE digests ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  user_id INTEGER NOT NULL,"
                "  type TEXT NOT NULL DEFAULT 'general',"
                "  title TEXT NOT NULL,"
                "  topic TEXT,"
                "  summary_text TEXT NOT NULL,"
                "  period_start DATETIME NOT NULL,"
                "  period_end DATETIME NOT NULL,"
                "  items_count INTEGER NOT NULL DEFAULT 0,"
                "  items_snapshot JSON NOT NULL,"
                "  is_favorite BOOLEAN NOT NULL DEFAULT 0,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE digest_items ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  digest_id INTEGER NOT NULL,"
                "  feed_item_id INTEGER NOT NULL,"
                "  included_updated_at DATETIME"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_digest_settings ("
                "  user_id INTEGER PRIMARY KEY,"
                "  period_hours INTEGER NOT NULL DEFAULT 24,"
                "  max_items INTEGER NOT NULL DEFAULT 15,"
                "  created_at DATETIME,"
                "  updated_at DATETIME"
                ")"
            )
        )
    return engine


@pytest.fixture
def db_session(sqlite_engine):
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=sqlite_engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def api_client(sqlite_engine):
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=sqlite_engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with UserClient(app) as client:
        yield client
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1.1 parse_dual_summary_output
# ---------------------------------------------------------------------------


def test_parse_dual_summary_output_json_and_fences() -> None:
    raw_json = json.dumps(
        {
            "feed_lead": "  В `FastAPI 0.115` сериализация **ускорилась на 25%**.  ",
            "deep_breakdown": (
                "  Под капотом переведён слой моделей.\n\nПроверьте `model_validate`.  "
            ),
        },
        ensure_ascii=False,
    )
    lead, deep = parse_dual_summary_output(raw_json)
    assert lead == "В `FastAPI 0.115` сериализация **ускорилась на 25%**."
    assert deep == "Под капотом переведён слой моделей.\n\nПроверьте `model_validate`."

    fenced = f"```json\n{raw_json}\n```"
    lead_f, deep_f = parse_dual_summary_output(fenced)
    assert lead_f == lead
    assert deep_f == deep

    plain_fence = f"```\n{raw_json}\n```"
    lead_pf, deep_pf = parse_dual_summary_output(plain_fence)
    assert lead_pf == lead
    assert deep_pf == deep


def test_parse_dual_summary_output_fallbacks_and_edge_cases() -> None:
    # Plain text fallback (legacy summary without JSON markers)
    assert parse_dual_summary_output("  Обычный текст выжимки без JSON.  ") == (
        "Обычный текст выжимки без JSON.",
        None,
    )

    # JSON wrapped in explanatory prose and/or markdown fences is extracted cleanly
    wrapped_fence = (
        "Вот готовая выжимка:\n```json\n"
        '{"feed_lead": "Лид из **обёртки**.", "deep_breakdown": "Подробности `API`."}\n'
        "```\nНадеюсь, помогло."
    )
    assert parse_dual_summary_output(wrapped_fence) == (
        "Лид из **обёртки**.",
        "Подробности `API`.",
    )
    wrapped_inline = (
        'Результат: {"feed_lead": "Встроенный лид.", "deep_breakdown": "Встроенный разбор."}'
    )
    assert parse_dual_summary_output(wrapped_inline) == (
        "Встроенный лид.",
        "Встроенный разбор.",
    )

    # Malformed / incomplete / non-object JSON must raise SummaryParseError (never leak raw JSON)
    for bad_json_payload in (
        '["пункт 1", "пункт 2"]',
        '{"deep_breakdown": "Только глубокий разбор"}',
        '{"feed_lead": "   ", "deep_breakdown": "Разбор"}',
        '{"feed_lead": "Обрезанный JSON", "deep_breakdown": "Нет закрывающей кавычки',
        'Вот ответ:\n```json\n{"feed_lead": "Сломанный JSON"\n```',
        'Пояснение: {"feed_lead": "Сломанный встроенный JSON"',
    ):
        with pytest.raises(SummaryParseError):
            parse_dual_summary_output(bad_json_payload)

    # Empty string
    assert parse_dual_summary_output("   \n\t  ") == ("", None)

    # Invalid / empty / non-string deep_breakdown still keeps valid feed_lead
    for invalid_deep in (None, "", "   ", 123, ["a", "b"], {"nested": 1}):
        payload = json.dumps({"feed_lead": "Короткий **лид**.", "deep_breakdown": invalid_deep})
        assert parse_dual_summary_output(payload) == ("Короткий **лид**.", None)


def test_adapters_reject_malformed_json_summary_with_llm_error() -> None:
    unit = _sample_unit()
    broken_json = '{"feed_lead": "Обрезанный JSON", "deep_breakdown": "Нет конца'

    def openrouter_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": broken_json}}],
            },
        )

    def openai_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": broken_json}],
                    }
                ],
            },
        )

    async def run_openrouter():
        async with httpx.AsyncClient(transport=httpx.MockTransport(openrouter_handler)) as client:
            adapter = OpenRouterAdapter(_openrouter_settings(), client=client)
            await adapter.summarize(unit)

    async def run_openai():
        async with httpx.AsyncClient(transport=httpx.MockTransport(openai_handler)) as client:
            adapter = OpenAISummaryAdapter(_openai_settings(), client=client)
            await adapter.summarize(unit)

    with pytest.raises(LLMError):
        _run(run_openrouter())
    with pytest.raises(LLMError):
        _run(run_openai())


# ---------------------------------------------------------------------------
# 1.2 AI adapters, SummarizationService cache, lineage, repository invalidation
# ---------------------------------------------------------------------------


def test_openrouter_adapter_summarize_parses_dual_summary_via_mock_transport() -> None:
    unit = _sample_unit()
    expected_payload = {
        "feed_lead": "Релиз **FastAPI 0.115** ускорил `JSON` до **25%**.",
        "deep_breakdown": "Внутри заменили старый путь сериализации.\n\nРиск: кастомные энкодеры.",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(expected_payload, ensure_ascii=False)},
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 60,
                    "total_tokens": 180,
                    "cost": "0.0012",
                },
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(_openrouter_settings(), client=client)
            return await adapter.summarize(unit)

    result = _run(run())
    assert result.provider == "openrouter"
    assert result.summary == expected_payload["feed_lead"]
    assert result.deep_summary == expected_payload["deep_breakdown"]
    assert result.usage is not None and result.usage.total_tokens == 180
    assert result.cost_usd == Decimal("0.0012")


def test_openai_summary_adapter_json_and_plain_text_fallback() -> None:
    unit = _sample_unit()
    responses = [
        "```json\n"
        + json.dumps(
            {
                "feed_lead": "Короткий лид для **ленты**.",
                "deep_breakdown": "Глубокий разбор с `Depends()`.",
            },
            ensure_ascii=False,
        )
        + "\n```",
        "Простая текстовая выжимка без JSON.",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/responses")
        text_out = responses.pop(0)
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": text_out}],
                    }
                ],
                "usage": {"input_tokens": 50, "output_tokens": 30, "total_tokens": 80},
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenAISummaryAdapter(_openai_settings(), client=client)
            first = await adapter.summarize(unit)
            second = await adapter.summarize(unit)
            return first, second

    first, second = _run(run())
    assert first.provider == "openai"
    assert first.summary == "Короткий лид для **ленты**."
    assert first.deep_summary == "Глубокий разбор с `Depends()`."

    assert second.summary == "Простая текстовая выжимка без JSON."
    assert second.deep_summary is None


def test_summarization_service_reuses_cached_dual_summary() -> None:
    unit = _sample_unit()

    class _CountingAdapter:
        def __init__(self) -> None:
            self.calls = 0

        def validate_configuration(self) -> None:
            return None

        def fingerprint_for(self, value: ContentUnitInput) -> str:
            digest = hashlib.sha256(f"unit:{value.id}".encode()).hexdigest()
            return f"v1:{digest}"

        async def summarize(self, value: ContentUnitInput) -> SummaryResult:
            self.calls += 1
            return SummaryResult(
                summary="Лид **v1**.",
                deep_summary="Глубокий разбор **v1**.",
                fingerprint=self.fingerprint_for(value),
                provider="openrouter",
                preset="@preset/test",
            )

    adapter = _CountingAdapter()
    service = SummarizationService(adapter)

    run1 = _run(service.summarize(unit))
    assert run1.reused is False
    assert adapter.calls == 1
    assert run1.result.deep_summary == "Глубокий разбор **v1**."

    run2 = _run(service.summarize(unit, prior_result=run1.result))
    assert run2.reused is True
    assert adapter.calls == 1
    assert run2.result == run1.result


def test_summary_lineage_fingerprint_tracks_deep_summary_and_none_format() -> None:
    fp = f"v1:{'a' * 64}"
    base = SummaryResult(
        summary="Единый лид.",
        deep_summary=None,
        fingerprint=fp,
        provider="openrouter",
        preset="@preset/test",
    )
    with_deep_a = base.model_copy(update={"deep_summary": "Разбор варианта A"})
    with_deep_b = base.model_copy(update={"deep_summary": "Разбор варианта B"})

    lineage_none = summary_lineage_fingerprint(base)
    lineage_a = summary_lineage_fingerprint(with_deep_a)
    lineage_b = summary_lineage_fingerprint(with_deep_b)

    assert re.fullmatch(r"summary-lineage-v1:[0-9a-f]{64}", lineage_none)
    assert lineage_none != lineage_a
    assert lineage_a != lineage_b

    # Verify independent manual sha256 calculation when deep_summary=None (key omitted)
    expected_none_encoded = json.dumps(
        {"generation_fingerprint": fp, "summary_text": "Единый лид."},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    expected_none = (
        f"summary-lineage-v1:{hashlib.sha256(expected_none_encoded.encode('utf-8')).hexdigest()}"
    )
    assert lineage_none == expected_none


def test_repository_save_summary_load_snapshot_and_invalidate_on_deep_summary_change(
    db_session,
) -> None:
    db_session.execute(
        text("INSERT INTO users (id, email, password_hash) VALUES (1, 'u@test.com', 'h')")
    )
    db_session.execute(
        text(
            "INSERT INTO sources (id, type, name, canonical_url) "
            "VALUES (1, 'habr', 'Habr / Python', 'https://habr.com')"
        )
    )
    db_session.execute(
        text(
            "INSERT INTO feed_items "
            "(id, source_id, external_id, title, body_text, original_url, "
            "published_at, processing_status) "
            "VALUES (10, 1, 'ext-10', 'Релиз uv', 'Новый релиз uv 0.5 ускоряет установку.', "
            "'https://habr.com/p/10', '2026-12-10 10:00:00', 'normalized')"
        )
    )
    db_session.commit()

    repo = ContentUnitAnalysisRepository()
    initial = repo.load_snapshot(db_session, kind="feed_item", unit_id=10)
    assert initial is not None
    assert initial.summary_result is None

    summary_v1 = SummaryResult(
        summary="Лид про `uv`.",
        deep_summary="Глубокий разбор версия 1.",
        fingerprint=f"v1:{'1' * 64}",
        provider="openrouter",
        preset="@preset/test",
    )
    assert (
        repo.save_summary(
            db_session,
            kind="feed_item",
            unit_id=10,
            expected_input_fingerprint=initial.input_fingerprint,
            result=summary_v1,
        )
        is SaveDisposition.CURRENT
    )

    weights = ImportanceWeights.model_validate(IMPORTANCE_WEIGHTS.model_dump())
    importance_v1 = ImportanceResult(
        scale_score=2,
        significance_score=3,
        reaction_score=1,
        total_score=weights.scale * 2 + weights.significance * 3 + weights.reaction * 1,
        weights=weights,
        aggregation_version=IMPORTANCE_AGGREGATION_VERSION,
        fingerprint=f"v1:{'2' * 64}",
        provider="openai",
        model="gpt-5-mini",
    )
    lineage_v1 = summary_lineage_fingerprint(summary_v1)
    assert (
        repo.save_importance(
            db_session,
            kind="feed_item",
            unit_id=10,
            expected_input_fingerprint=initial.input_fingerprint,
            expected_summary_lineage_fingerprint=lineage_v1,
            result=importance_v1,
        )
        is SaveDisposition.CURRENT
    )

    interests_fp = interests_input_fingerprint(["python"])
    relevance_v1 = RelevanceResult(
        relevance=0.9,
        fingerprint=f"v1:{'3' * 64}",
        provider="openai",
        model="gpt-5-mini",
    )
    assert (
        repo.save_relevance(
            db_session,
            user_id=1,
            kind="feed_item",
            unit_id=10,
            source_input_fingerprint=initial.input_fingerprint,
            expected_summary_lineage_fingerprint=lineage_v1,
            interests_fingerprint=interests_fp,
            result=relevance_v1,
        )
        is SaveDisposition.CURRENT
    )
    db_session.commit()

    snap1 = repo.load_snapshot(db_session, kind="feed_item", unit_id=10)
    assert snap1 is not None
    assert snap1.summary_result == summary_v1
    assert snap1.importance_result == importance_v1
    assert (
        repo.get_relevance_prior(
            db_session,
            user_id=1,
            kind="feed_item",
            unit_id=10,
            expected_summary_lineage_fingerprint=lineage_v1,
            interests_fingerprint=interests_fp,
        )
        == relevance_v1
    )

    row = db_session.execute(
        text("SELECT ai_metadata FROM feed_items WHERE id = 10")
    ).scalar_one()
    fake_row = type("_Row", (), {"ai_metadata": json.loads(row)})()
    assert extract_deep_summary(fake_row) == "Глубокий разбор версия 1."

    # Update ONLY deep_summary -> must invalidate importance and relevance
    summary_v2 = summary_v1.model_copy(update={"deep_summary": "Глубокий разбор версия 2."})
    assert (
        repo.save_summary(
            db_session,
            kind="feed_item",
            unit_id=10,
            expected_input_fingerprint=initial.input_fingerprint,
            result=summary_v2,
        )
        is SaveDisposition.CURRENT
    )
    db_session.commit()

    snap2 = repo.load_snapshot(db_session, kind="feed_item", unit_id=10)
    assert snap2 is not None
    assert snap2.summary_result == summary_v2
    assert snap2.importance_result is None

    imp_col = db_session.execute(
        text("SELECT importance_score FROM feed_items WHERE id = 10")
    ).scalar_one()
    rel_col = db_session.execute(
        text("SELECT relevance_score FROM user_item_scores WHERE user_id = 1 AND feed_item_id = 10")
    ).scalar_one()
    assert imp_col is None
    assert rel_col is None

    assert (
        repo.get_relevance_prior(
            db_session,
            user_id=1,
            kind="feed_item",
            unit_id=10,
            expected_summary_lineage_fingerprint=lineage_v1,
            interests_fingerprint=interests_fp,
        )
        is None
    )
    assert (
        repo.get_relevance_prior(
            db_session,
            user_id=1,
            kind="feed_item",
            unit_id=10,
            expected_summary_lineage_fingerprint=summary_lineage_fingerprint(summary_v2),
            interests_fingerprint=interests_fp,
        )
        is None
    )
    # Saving importance with old summary lineage must be rejected as STALE_CANDIDATE
    assert (
        repo.save_importance(
            db_session,
            kind="feed_item",
            unit_id=10,
            expected_input_fingerprint=initial.input_fingerprint,
            expected_summary_lineage_fingerprint=lineage_v1,
            result=importance_v1,
        )
        is SaveDisposition.STALE_CANDIDATE
    )


# ---------------------------------------------------------------------------
# 1.3 analysis_policy.toml anti-neuroslop & section preservation
# ---------------------------------------------------------------------------


def test_analysis_policy_contains_anti_neuroslop_rules_and_preserves_other_sections() -> None:
    load_analysis_policy.cache_clear() if hasattr(load_analysis_policy, "cache_clear") else None
    policy = load_analysis_policy()

    summary_prompt = policy.summary.system_prompt
    assert "feed_lead" in summary_prompt
    assert "deep_breakdown" in summary_prompt
    for banned_template in (
        "Главное в цифрах",
        "Топовые фичи:",
        "Кому и зачем важно",
        "Скорость / API / Риски",
        "Ключевые выводы ИИ",
    ):
        assert banned_template in summary_prompt

    assert "[Важность:" in summary_prompt
    assert "Не проверяй истинность новости внешними знаниями" in summary_prompt
    for emoji in _DECORATIVE_EMOJIS:
        assert emoji not in summary_prompt

    assert policy.community_opinion is not None
    co_prompt = policy.community_opinion.system_prompt
    assert "без заголовков" in co_prompt.lower()
    assert "эмодзи" in co_prompt.lower()
    assert "шаблонных анкет" in co_prompt.lower()
    for emoji in _DECORATIVE_EMOJIS:
        assert emoji not in co_prompt

    # [relevance] and [importance] preserved intact
    assert policy.relevance.question_id == "relevance"
    assert "соответствует ли содержание выжимки" in policy.relevance.instructions
    assert len(policy.importance.questions) == 3
    assert [q.question_id for q in policy.importance.questions] == [
        "scale",
        "significance",
        "reaction",
    ]
    assert [len(q.criteria) for q in policy.importance.questions] == [5, 5, 3]


# ---------------------------------------------------------------------------
# 1.4 Text utilities
# ---------------------------------------------------------------------------


def test_truncate_complete_sentences_and_reading_time() -> None:
    text_two = "Первое короткое предложение. Второе предложение уже заметно длиннее остальных."
    assert truncate_complete_sentences(text_two, 40) == "Первое короткое предложение."
    assert truncate_complete_sentences(text_two, 200) == text_two

    # Single long sentence: cut on word boundary without cutting a word in half
    long_sentence = "Быстрая асинхронная сериализация ответов ускорилась вдвое на типовых тестах"
    truncated = truncate_complete_sentences(long_sentence, 35)
    assert truncated.endswith("…")
    assert len(truncated) <= 35
    prefix = truncated[:-1]
    assert prefix in long_sentence
    # Next char after prefix in source must be whitespace (proves word boundary)
    assert long_sentence[len(prefix)] == " "

    # Edge cases
    assert truncate_complete_sentences(None, 50) == ""
    assert truncate_complete_sentences("", 50) == ""
    assert truncate_complete_sentences("   \n\t ", 50) == ""
    assert truncate_complete_sentences("Привет мир", 0) == ""
    assert truncate_complete_sentences("Привет мир", -5) == ""

    # Reading time at 180 wpm boundary
    assert estimate_reading_time_minutes("") == 1
    assert estimate_reading_time_minutes(None) == 1
    assert estimate_reading_time_minutes(" ".join(["слово"] * 180)) == 1
    assert estimate_reading_time_minutes(" ".join(["слово"] * 181)) == 2
    assert estimate_reading_time_minutes(" ".join(["слово"] * 360)) == 2
    assert estimate_reading_time_minutes(" ".join(["слово"] * 361)) == 3


# ---------------------------------------------------------------------------
# 1.5 FeedService (real SQLite with images+caption, clusters, opinions, comments)
# ---------------------------------------------------------------------------


def test_feed_service_cards_contracts_on_sqlite(db_session) -> None:
    db_session.execute(
        text("INSERT INTO users (id, email, password_hash) VALUES (1, 'feed@test.com', 'h')")
    )
    db_session.execute(
        text(
            "INSERT INTO sources (id, type, name, canonical_url) VALUES "
            "(1, 'habr', 'Habr / Python', 'https://habr.com'), "
            "(2, 'telegram', 'Python Daily', 'https://t.me/pythondaily')"
        )
    )
    db_session.execute(
        text(
            "INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES "
            "(1, 1, 1, 1), (2, 1, 2, 1)"
        )
    )

    single_meta = json.dumps(
        {
            "schema_version": 2,
            "summary": {
                "last_good": {
                    "status": "current",
                    "input_fingerprint": f"input-v1:{'a' * 64}",
                    "result": {
                        "summary": "Короткий лид одиночного поста.",
                        "deep_summary": "Глубокий разбор **одиночного** поста.",
                        "fingerprint": f"v1:{'b' * 64}",
                        "provider": "openrouter",
                        "preset": "@preset/test",
                    },
                }
            },
        },
        ensure_ascii=False,
    )
    cluster_meta = json.dumps(
        {
            "schema_version": 2,
            "summary": {
                "last_good": {
                    "status": "current",
                    "input_fingerprint": f"input-v1:{'c' * 64}",
                    "result": {
                        "summary": "Короткий лид кластера.",
                        "deep_summary": "Глубокий разбор **кластера** из двух источников.",
                        "fingerprint": f"v1:{'d' * 64}",
                        "provider": "openrouter",
                        "preset": "@preset/test",
                    },
                }
            },
        },
        ensure_ascii=False,
    )

    now = datetime(2026, 12, 11, 12, 0, 0)
    db_session.execute(
        text(
            "INSERT INTO feed_items "
            "(id, source_id, external_id, title, body_text, original_url, author, "
            "published_at, summary, ai_metadata, processing_status) "
            "VALUES "
            "(:id1, 1, 's1', 'Одиночный пост с deep', 'Полный текст одиночного поста.', "
            "'https://habr.com/1', 'habr_author', :t1, 'Короткий лид одиночного поста.', "
            ":m1, 'processed'), "
            "(:id2, 1, 's2', 'Пост без deep_summary', 'Текст для fallback.', "
            "'https://habr.com/2', NULL, :t2, 'Обычный summary без deep.', NULL, 'processed'), "
            "(:id3, 1, 'c1', 'Первичный пост кластера', "
            "'Очень длинный текст первого источника про релиз и производительность "
            "инструментов разработки без короткой выжимки.', "
            "'https://habr.com/3', 'cluster_lead_author', :t3, 'Уникальный вклад Habr', "
            ":m1, 'processed'), "
            "(:id4, 2, 'c2', 'Вторичный пост кластера', "
            "'Второе длинное сообщение из Telegram с множеством подробностей "
            "для проверки обрезки по границе слова без разрыва.', "
            "'https://t.me/pythondaily/4', 'tg_author', :t4, NULL, NULL, 'processed')"
        ),
        {
            "id1": 1,
            "id2": 2,
            "id3": 3,
            "id4": 4,
            "t1": now,
            "t2": now - timedelta(minutes=10),
            "t3": now - timedelta(minutes=5),
            "t4": now - timedelta(minutes=4),
            "m1": single_meta,
        },
    )
    db_session.execute(
        text(
            "INSERT INTO content_clusters (id, title, summary, ai_metadata) VALUES "
            "(10, 'Кластер про uv и duckdb', 'Короткий лид кластера.', :cm)"
        ),
        {"cm": cluster_meta},
    )
    db_session.execute(
        text(
            "INSERT INTO cluster_items (cluster_id, feed_item_id, is_primary) VALUES "
            "(10, 3, 1), (10, 4, 0)"
        )
    )
    # Images with captions + duplicate sha256 across cluster items
    db_session.execute(
        text(
            "INSERT INTO feed_item_images "
            "(id, feed_item_id, storage_key, mime_type, size_bytes, position, "
            "is_primary, sha256, caption) VALUES "
            "(1, 1, 'img-single.png', 'image/png', 1024, 0, 1, 'hash-single', "
            "'График одиночного поста'), "
            "(2, 3, 'img-cluster-1.png', 'image/png', 2048, 0, 1, 'hash-dup', "
            "'Диаграмма из Habr'), "
            "(3, 4, 'img-cluster-dup.png', 'image/png', 2048, 0, 1, 'hash-dup', "
            "'Дубликат из Telegram'), "
            "(4, 4, 'img-cluster-2.png', 'image/png', 1500, 1, 0, 'hash-unique-2', "
            "'Второе фото Telegram')"
        )
    )
    # Community opinion on cluster 10 only (single item 1 and 2 have None)
    db_session.execute(
        text(
            "INSERT INTO community_opinion_summaries "
            "(target_kind, cluster_id, summary_text, comment_count, input_fingerprint) VALUES "
            "('cluster', 10, 'Разработчики хвалят скорость, но отмечают баги кеша.', "
            "7, 'fp-co-10')"
        )
    )
    # Comments on item 1 with different buckets and scores
    db_session.execute(
        text(
            "INSERT INTO source_comments "
            "(id, feed_item_id, external_id, parent_external_id, reply_depth, "
            "author_label, body_text, score, selection_bucket, published_at) VALUES "
            "(1, 1, 'c-recent', NULL, 0, 'Bob', 'Недавний комментарий', 2, 'recent', "
            "'2026-12-11 12:10:00'), "
            "(2, 1, 'c-top-low', NULL, 0, 'Eve', 'Топ со score 5', 5, 'top', "
            "'2026-12-11 12:01:00'), "
            "(3, 1, 'c-top-high', 'c-top-low', 1, 'Alice', 'Топ со score 20', 20, 'top', "
            "'2026-12-11 12:02:00'), "
            "(4, 1, 'c-latest', NULL, 0, 'Dan', 'Последний комментарий', 10, 'latest', "
            "'2026-12-11 12:05:00')"
        )
    )
    db_session.commit()

    service = FeedService(db_session)

    # Feed list check: preview_image carries caption and items carry author
    feed = service.get_user_feed(user_id=1)
    by_id = {item.id: item for item in feed.items}
    assert by_id[1].preview_image is not None
    assert by_id[1].preview_image.caption == "График одиночного поста"
    assert by_id[1].author == "habr_author"
    assert by_id[2].author is None
    assert by_id[3].author == "cluster_lead_author"

    # Detail for single item WITH deep_summary + comments + no community_opinion
    detail_1 = service.get_feed_item_detail(user_id=1, item_id=1)
    assert detail_1 is not None
    assert detail_1.deep_summary == "Глубокий разбор **одиночного** поста."
    assert detail_1.community_opinion is None
    assert detail_1.images[0].caption == "График одиночного поста"
    # Comment ordering: top (score desc) -> latest -> recent
    assert [c.external_id for c in detail_1.comments] == [
        "c-top-high",
        "c-top-low",
        "c-latest",
        "c-recent",
    ]
    assert detail_1.comments[0].reply_depth == 1
    assert detail_1.comments[0].author_label == "Alice"
    assert detail_1.comments[0].score == 20

    # Detail for single item WITHOUT deep_summary -> deep_summary is None, summary preserved
    detail_2 = service.get_feed_item_detail(user_id=1, item_id=2)
    assert detail_2 is not None
    assert detail_2.deep_summary is None
    assert detail_2.summary == "Обычный summary без deep."

    # Cluster detail: deep_summary, image dedup, opinion != None, related_items
    detail_cluster = service.get_feed_item_detail(user_id=1, item_id=3)
    assert detail_cluster is not None
    assert detail_cluster.is_cluster is True
    assert detail_cluster.deep_summary == "Глубокий разбор **кластера** из двух источников."
    assert detail_cluster.community_opinion is not None
    assert detail_cluster.community_opinion.comment_count == 7
    # 3 images in DB for cluster items 3 & 4, 2 share sha256='hash-dup' -> 2 deduplicated images
    assert len(detail_cluster.images) == 2
    assert [img.caption for img in detail_cluster.images] == [
        "Диаграмма из Habr",
        "Второе фото Telegram",
    ]
    assert len(detail_cluster.related_items) == 2
    secondary_rel = next(it for it in detail_cluster.related_items if it.id == 4)
    assert secondary_rel.author == "tg_author"
    assert secondary_rel.summary
    assert not secondary_rel.summary.endswith("...")


# ---------------------------------------------------------------------------
# 1.6 DigestService + /api/digests
# ---------------------------------------------------------------------------


def test_digest_generate_and_list_cards_3_and_4(sqlite_engine, api_client) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    with sqlite_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (1, 'dig@test.com', 'h')")
        )
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(1, 'habr', 'Habr / Python', 'https://habr.com'), "
                "(2, 'telegram', 'Tech Channel', 'https://t.me/tech')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES "
                "(1, 1, 1, 1), (2, 1, 2, 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feed_items "
                "(id, source_id, external_id, title, body_text, original_url, published_at, "
                "collected_at, summary, importance_score, processing_status) "
                "VALUES "
                "(101, 1, 'd1', 'Релиз FastAPI 0.115', 'Полный текст про FastAPI.', "
                "'https://habr.com/101', :t1, :t1, 'Сериализация ускорилась до **25%**.', "
                "9.0, 'processed'), "
                "(102, 2, 'd2', 'Релиз FastAPI 0.115 в Telegram', 'Повтор новости.', "
                "'https://t.me/tech/102', :t1, :t1, 'Подтверждение про FastAPI.', "
                "8.0, 'processed'), "
                "(103, 1, 'd3', 'Связка uv и duckdb', 'Подробности про ETL.', "
                "'https://habr.com/103', :t2, :t2, "
                "'Локальные пайплайны на `uv + duckdb` работают в **4 раза** быстрее.', "
                "6.0, 'processed'), "
                "(104, 2, 'd4', 'Локальные LLM 7B–14B', 'Сравнение с облачными моделями.', "
                "'https://t.me/tech/104', :t3, :t3, "
                "'Квантованные 14B модели закрывают до **80%** задач.', 5.0, 'processed')"
            ),
            {
                "t1": now - timedelta(hours=1),
                "t2": now - timedelta(hours=2),
                "t3": now - timedelta(hours=3),
            },
        )
        conn.execute(
            text(
                "INSERT INTO content_clusters (id, title, summary, importance_score) VALUES "
                "(50, 'Релиз FastAPI 0.115', "
                "'В **FastAPI 0.115** переписали валидацию: ответы ускорились до **25%**.', 9.5)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO cluster_items (cluster_id, feed_item_id, is_primary) VALUES "
                "(50, 101, 1), (50, 102, 0)"
            )
        )

    gen_resp = api_client.post(
        "/api/digests/generate",
        json={"user_id": 1, "type": "general", "period_hours": 24, "max_items": 10},
    )
    assert gen_resp.status_code == 201, gen_resp.text
    detail = gen_resp.json()

    # Check Card 4 mini-newspaper document
    summary_text = detail["summary_text"]
    assert "#### Главное в подборке" in summary_text
    assert "\n---\n" in summary_text
    assert "#### Остальные темы" in summary_text
    assert "**1. " in summary_text
    assert (
        "*Источники: [Habr / Python](https://habr.com/101), "
        "[Tech Channel](https://t.me/tech/102)*"
    ) in summary_text
    assert "*Источник: [Habr / Python](https://habr.com/103)*" in summary_text
    assert "[Важность:" not in summary_text
    assert "[Читать далее]" not in summary_text
    assert "### Общий дайджест за" not in summary_text
    for emoji in _DECORATIVE_EMOJIS:
        assert emoji not in summary_text

    # Structured blocks
    assert detail["main_story"] is not None
    assert detail["main_story"]["title"] == "Релиз FastAPI 0.115"
    assert len(detail["main_story"]["sources"]) == 2
    assert len(detail["other_stories"]) == 2
    assert [s["order"] for s in detail["other_stories"]] == [1, 2]
    assert detail["reading_time_minutes"] >= 1
    assert not re.search(r"\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}", detail["display_title"])

    # List endpoint (Card 3)
    list_resp = api_client.get("/api/digests", params={"user_id": 1})
    assert list_resp.status_code == 200
    items = list_resp.json()
    assert len(items) == 1
    card3 = items[0]
    assert card3["teaser"].startswith("Главное: ")
    assert "Релиз FastAPI 0.115" in card3["teaser"]
    assert not re.search(r"\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}", card3["display_title"])
    assert card3["reading_time_minutes"] == detail["reading_time_minutes"]


def test_digest_display_titles_and_legacy_items_snapshot_compatibility(
    sqlite_engine, api_client
) -> None:
    with sqlite_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (1, 'leg@test.com', 'h')")
        )
        # 3+ legacy digests covering morning/day/evening/topic + old items_snapshot without 500
        legacy_snapshot_full = json.dumps(
            [
                {
                    "id": 11,
                    "title": "Старая новость из снимка",
                    "summary": "Текст старой новости без новых полей.",
                    "published_at": "2026-12-09T08:00:00",
                    "source": {"id": 1, "name": "Habr", "type": "habr"},
                    "original_url": "https://habr.com/legacy/11",
                    "is_cluster": False,
                    "cluster_id": None,
                    "items_count": 1,
                    "related_sources": [],
                },
                {
                    "id": 12,
                    "title": "Вторая старая новость",
                    "summary": "Ещё один старый элемент.",
                    "published_at": "2026-12-09T09:00:00",
                    "source": {"id": 2, "name": "TG", "type": "telegram"},
                    "original_url": "https://t.me/legacy/12",
                    "is_cluster": False,
                    "cluster_id": None,
                    "items_count": 1,
                    "related_sources": [],
                },
            ],
            ensure_ascii=False,
        )
        conn.execute(
            text(
                "INSERT INTO digests "
                "(id, user_id, type, title, topic, summary_text, period_start, period_end, "
                "items_count, items_snapshot, is_favorite, created_at) "
                "VALUES "
                "(1, 1, 'general', 'Общий дайджест за 09.12.2026 08:30', NULL, "
                "'### Общий дайджест за 09.12.2026 08:30\n\nСтарый текст.', "
                "'2026-12-08 08:30:00', '2026-12-09 08:30:00', 2, :snap1, 0, "
                "'2026-12-09 08:30:00'), "
                "(2, 1, 'general', 'Общий дайджест за 09.12.2026 14:15', NULL, "
                "'Дневной старый дайджест без снимка.', "
                "'2026-12-08 14:15:00', '2026-12-09 14:15:00', 0, '[]', 1, "
                "'2026-12-09 14:15:00'), "
                "(3, 1, 'topic', 'Дайджест: Python (09.12.2026 21:00)', 'Python', "
                "'Вечерний тематический текст.', "
                "'2026-12-08 21:00:00', '2026-12-09 21:00:00', 1, :snap3, 0, "
                "'2026-12-09 21:00:00'), "
                "(4, 1, 'general', 'Общий дайджест за 09.12.2026 22:10', NULL, "
                "'Вечерний общий текст.', "
                "'2026-12-08 22:10:00', '2026-12-09 22:10:00', 0, '[]', 0, "
                "'2026-12-09 22:10:00')"
            ),
            {
                "snap1": legacy_snapshot_full,
                "snap3": json.dumps([json.loads(legacy_snapshot_full)[0]], ensure_ascii=False),
            },
        )

    list_resp = api_client.get("/api/digests", params={"user_id": 1})
    assert list_resp.status_code == 200, list_resp.text
    listed = {d["id"]: d for d in list_resp.json()}
    assert listed[1]["display_title"] == "Утренний дайджест"
    assert listed[2]["display_title"] == "Дневной дайджест"
    assert listed[3]["display_title"] == "Дайджест: Python"
    assert listed[4]["display_title"] == "Вечерний дайджест"
    for d in listed.values():
        assert not re.search(r"\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}", d["display_title"])
        assert d["reading_time_minutes"] >= 1

    # Open all legacy digests -> no 500 errors
    for digest_id in (1, 2, 3, 4):
        det_resp = api_client.get(f"/api/digests/{digest_id}", params={"user_id": 1})
        assert det_resp.status_code == 200, det_resp.text
        det_json = det_resp.json()
        assert det_json["display_title"] == listed[digest_id]["display_title"]
        assert det_json["reading_time_minutes"] >= 1

    det1 = api_client.get("/api/digests/1", params={"user_id": 1}).json()
    assert det1["main_story"] is not None
    assert det1["main_story"]["title"] == "Старая новость из снимка"
    assert len(det1["other_stories"]) == 1


def test_feed_service_backwards_compatible_without_image_caption_column() -> None:
    """FeedService must not trigger lazy-load SQL on missing feed_item_images.caption."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users ("
                "  id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT,"
                "  is_guest BOOLEAN NOT NULL DEFAULT 0, last_active_at DATETIME,"
                "  guest_client_key_hash VARCHAR(64) UNIQUE,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE sources ("
                "  id INTEGER PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL,"
                "  canonical_url TEXT NOT NULL, external_id TEXT,"
                "  last_synced_at DATETIME, created_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_sources ("
                "  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,"
                "  source_id INTEGER NOT NULL, enabled BOOLEAN NOT NULL, created_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE feed_items ("
                "  id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, external_id TEXT NOT NULL,"
                "  title TEXT, body_text TEXT NOT NULL, original_url TEXT NOT NULL, author TEXT,"
                "  published_at DATETIME, collected_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  raw_payload TEXT, extracted_entities TEXT, content_hash TEXT, summary TEXT,"
                "  importance_score REAL, ai_metadata TEXT,"
                "  processing_status TEXT DEFAULT 'processed',"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME,"
                "  comment_refresh_stage INTEGER NOT NULL DEFAULT 0,"
                "  last_comments_synced_at DATETIME)"
            )
        )
        # Legacy feed_item_images schema WITHOUT `caption` column
        conn.execute(
            text(
                "CREATE TABLE feed_item_images ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT, feed_item_id INTEGER NOT NULL,"
                "  storage_key TEXT NOT NULL, mime_type TEXT NOT NULL, size_bytes INTEGER NOT NULL,"
                "  width INTEGER, height INTEGER, position INTEGER NOT NULL DEFAULT 0,"
                "  is_primary BOOLEAN NOT NULL DEFAULT 0, source_url TEXT, sha256 TEXT,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE content_clusters ("
                "  id INTEGER PRIMARY KEY, title TEXT, summary TEXT, importance_score REAL,"
                "  ai_metadata TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE cluster_items ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT, cluster_id INTEGER NOT NULL,"
                "  feed_item_id INTEGER NOT NULL, is_primary BOOLEAN NOT NULL DEFAULT 0)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_item_scores ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
                "  feed_item_id INTEGER, cluster_id INTEGER, relevance_score REAL,"
                "  rank_score REAL, reason TEXT, calculated_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  analysis_metadata TEXT)"
            )
        )
        conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (1, 'legacy@test.com', 'h')")
        )
        conn.execute(
            text(
                "INSERT INTO sources (id, type, name, canonical_url) VALUES "
                "(1, 'habr', 'Habr', 'https://habr.com')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES (1, 1, 1, 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feed_items "
                "(id, source_id, external_id, title, body_text, original_url, published_at, "
                "summary, processing_status) VALUES "
                "(1, 1, 's1', 'Одиночный пост', 'Текст.', 'https://habr.com/1', "
                "'2026-12-11 12:00:00', 'Лид 1.', 'processed'), "
                "(2, 1, 'c1', 'Пост кластера', 'Текст 2.', 'https://habr.com/2', "
                "'2026-12-11 12:05:00', 'Лид 2.', 'processed')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO content_clusters (id, title, summary) VALUES "
                "(10, 'Кластер', 'Лид кластера.')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO cluster_items (cluster_id, feed_item_id, is_primary) "
                "VALUES (10, 2, 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feed_item_images "
                "(id, feed_item_id, storage_key, mime_type, size_bytes, position, "
                "is_primary, sha256) "
                "VALUES "
                "(1, 1, 'legacy-single.png', 'image/png', 100, 0, 1, 'h1'), "
                "(2, 2, 'legacy-cluster.png', 'image/png', 200, 0, 1, 'h2')"
            )
        )

    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionLocal() as db:
        service = FeedService(db)
        feed = service.get_user_feed(user_id=1)
        by_id = {item.id: item for item in feed.items}
        assert by_id[1].preview_image is not None
        assert by_id[1].preview_image.caption is None
        assert by_id[2].preview_image is not None
        assert by_id[2].preview_image.caption is None

        single_detail = service.get_feed_item_detail(user_id=1, item_id=1)
        assert single_detail is not None
        assert len(single_detail.images) == 1
        assert single_detail.images[0].caption is None

        cluster_detail = service.get_feed_item_detail(user_id=1, item_id=2)
        assert cluster_detail is not None
        assert len(cluster_detail.images) == 1
        assert cluster_detail.images[0].caption is None


def test_introspect_does_not_cache_false_and_supports_cache_clear() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionLocal() as db:
        assert has_table(db, "dynamic_items") is False
        assert has_column(db, "dynamic_items", "caption") is False

        db.execute(text("CREATE TABLE dynamic_items (id INTEGER PRIMARY KEY)"))
        db.commit()
        assert has_table(db, "dynamic_items") is True
        assert has_column(db, "dynamic_items", "caption") is False

        db.execute(text("ALTER TABLE dynamic_items ADD COLUMN caption TEXT"))
        db.commit()
        assert has_column(db, "dynamic_items", "caption") is True

        db.execute(text("DROP TABLE dynamic_items"))
        db.commit()
        clear_introspection_cache(engine)
        assert has_table(db, "dynamic_items") is False


def test_digest_display_title_respects_moscow_timezone_boundaries() -> None:
    # Naive UTC timestamps converted to Europe/Moscow (UTC+3)
    assert (
        _format_display_title(DigestType.GENERAL, None, datetime(2026, 12, 9, 2, 30))
        == "Утренний дайджест"
    )  # 05:30 MSK
    assert (
        _format_display_title(DigestType.GENERAL, None, datetime(2026, 12, 9, 9, 30))
        == "Дневной дайджест"
    )  # 12:30 MSK
    assert (
        _format_display_title(DigestType.GENERAL, None, datetime(2026, 12, 9, 15, 30))
        == "Вечерний дайджест"
    )  # 18:30 MSK
    assert (
        _format_display_title(DigestType.GENERAL, None, datetime(2026, 12, 9, 1, 59, tzinfo=UTC))
        == "Вечерний дайджест"
    )  # 04:59 MSK
    assert (
        _format_display_title(DigestType.TOPIC, "AI", datetime(2026, 12, 9, 15, 30))
        == "Дайджест: AI"
    )


def test_parse_summary_output_with_and_without_title() -> None:
    raw = json.dumps(
        {
            "title": "  FastAPI 0.115 ускорил\n  сериализацию   JSON  ",
            "feed_lead": "В `FastAPI 0.115` ответы ускорились до **25%**.",
            "deep_breakdown": "Под капотом переработан слой Pydantic v2.",
        },
        ensure_ascii=False,
    )
    parsed = parse_summary_output(raw)
    assert parsed == ParsedSummary(
        title="FastAPI 0.115 ускорил сериализацию JSON",
        feed_lead="В `FastAPI 0.115` ответы ускорились до **25%**.",
        deep_breakdown="Под капотом переработан слой Pydantic v2.",
    )
    assert parse_dual_summary_output(raw) == (parsed.feed_lead, parsed.deep_breakdown)

    # Missing, blank, or non-string title must not break parsing
    for extra in ({}, {"title": None}, {"title": "  \n\t "}, {"title": 42}):
        payload = json.dumps(
            {
                **extra,
                "feed_lead": "Лид без заголовка.",
                "deep_breakdown": "Разбор.",
            },
            ensure_ascii=False,
        )
        res = parse_summary_output(payload)
        assert res.title is None
        assert res.feed_lead == "Лид без заголовка."
        assert res.deep_breakdown == "Разбор."

    # Plain text fallback sets title=None
    plain = parse_summary_output("Обычный текст без JSON.")
    assert plain == ParsedSummary(
        title=None, feed_lead="Обычный текст без JSON.", deep_breakdown=None
    )


def test_adapters_populate_summary_result_title() -> None:
    unit = _sample_unit()
    payload = {
        "title": "FastAPI 0.115 ускорил JSON-сериализацию на 25%",
        "feed_lead": "Короткий лид.",
        "deep_breakdown": "Подробный разбор.",
    }

    def openrouter_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ]
            },
        )

    def openai_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [
                            {
                                "type": "output_text",
                                "text": json.dumps(payload, ensure_ascii=False),
                            }
                        ],
                    }
                ],
            },
        )

    async def run_both():
        async with httpx.AsyncClient(transport=httpx.MockTransport(openrouter_handler)) as client:
            or_res = await OpenRouterAdapter(_openrouter_settings(), client=client).summarize(unit)
        async with httpx.AsyncClient(transport=httpx.MockTransport(openai_handler)) as client:
            oa_res = await OpenAISummaryAdapter(_openai_settings(), client=client).summarize(unit)
        return or_res, oa_res

    or_res, oa_res = _run(run_both())
    assert or_res.title == payload["title"]
    assert oa_res.title == payload["title"]


def test_repository_autofills_blank_title_preserves_existing_and_keeps_lineage(db_session) -> None:
    db_session.execute(
        text(
            "INSERT INTO sources (id, type, name, canonical_url) VALUES "
            "(1, 'telegram', 'AI Newz', 'https://t.me/ai_newz'), "
            "(2, 'habr', 'Habr', 'https://habr.com')"
        )
    )
    db_session.execute(
        text(
            "INSERT INTO feed_items "
            "(id, source_id, external_id, title, body_text, original_url, "
            "published_at, processing_status) VALUES "
            "(101, 1, 'tg-1', NULL, 'Вышла открытая модель с контекстом 1M токенов.', "
            "'https://t.me/ai_newz/1', '2026-12-12 10:00:00', 'normalized'), "
            "(102, 2, 'habr-1', 'Оригинальный заголовок Habr', 'Текст статьи с Хабра.', "
            "'https://habr.com/ru/articles/102/', '2026-12-12 10:00:00', 'normalized')"
        )
    )
    db_session.commit()

    repo = ContentUnitAnalysisRepository()

    # 1. Telegram post with title=None -> title auto-filled, input_fingerprint preserved
    snap_tg = repo.load_snapshot(db_session, kind="feed_item", unit_id=101)
    assert snap_tg is not None
    tg_summary = SummaryResult(
        title="Вышла открытая модель с контекстом 1M токенов",
        summary="Лид про модель.",
        deep_summary="Глубокий разбор модели.",
        fingerprint=f"v1:{'a' * 64}",
        provider="openrouter",
        preset="@preset/test",
    )
    assert (
        repo.save_summary(
            db_session,
            kind="feed_item",
            unit_id=101,
            expected_input_fingerprint=snap_tg.input_fingerprint,
            result=tg_summary,
        )
        is SaveDisposition.CURRENT
    )
    db_session.commit()

    saved_tg_title = db_session.execute(
        text("SELECT title FROM feed_items WHERE id = 101")
    ).scalar_one()
    assert saved_tg_title == "Вышла открытая модель с контекстом 1M токенов"

    # Reload snapshot: input_fingerprint must stay identical so importance & reuse stay valid
    snap_tg_after = repo.load_snapshot(db_session, kind="feed_item", unit_id=101)
    assert snap_tg_after is not None
    assert snap_tg_after.input_fingerprint == snap_tg.input_fingerprint
    assert snap_tg_after.summary_result == tg_summary

    weights = ImportanceWeights.model_validate(IMPORTANCE_WEIGHTS.model_dump())
    imp = ImportanceResult(
        scale_score=2,
        significance_score=2,
        reaction_score=1,
        total_score=weights.scale * 2 + weights.significance * 2 + weights.reaction * 1,
        weights=weights,
        aggregation_version=IMPORTANCE_AGGREGATION_VERSION,
        fingerprint=f"v1:{'b' * 64}",
        provider="openai",
        model="gpt-5-mini",
    )
    assert (
        repo.save_importance(
            db_session,
            kind="feed_item",
            unit_id=101,
            expected_input_fingerprint=snap_tg.input_fingerprint,
            expected_summary_lineage_fingerprint=summary_lineage_fingerprint(tg_summary),
            result=imp,
        )
        is SaveDisposition.CURRENT
    )
    db_session.commit()

    # 2. Habr post with existing title -> MUST NOT overwrite existing title
    snap_habr = repo.load_snapshot(db_session, kind="feed_item", unit_id=102)
    assert snap_habr is not None
    habr_summary = SummaryResult(
        title="Сгенерированный AI-заголовок",
        summary="Лид статьи с Хабра.",
        deep_summary="Разбор статьи.",
        fingerprint=f"v1:{'c' * 64}",
        provider="openrouter",
        preset="@preset/test",
    )
    assert (
        repo.save_summary(
            db_session,
            kind="feed_item",
            unit_id=102,
            expected_input_fingerprint=snap_habr.input_fingerprint,
            result=habr_summary,
        )
        is SaveDisposition.CURRENT
    )
    db_session.commit()

    saved_habr_title = db_session.execute(
        text("SELECT title FROM feed_items WHERE id = 102")
    ).scalar_one()
    assert saved_habr_title == "Оригинальный заголовок Habr"

    # 3. summary_lineage_fingerprint includes title only when title is not None
    no_title = tg_summary.model_copy(update={"title": None})
    assert summary_lineage_fingerprint(tg_summary) != summary_lineage_fingerprint(no_title)


def test_feed_service_falls_back_to_extract_ai_title_before_untitled(db_session) -> None:
    db_session.execute(
        text("INSERT INTO users (id, email, password_hash) VALUES (1, 'ai-title@test.com', 'h')")
    )
    db_session.execute(
        text(
            "INSERT INTO sources (id, type, name, canonical_url) VALUES "
            "(1, 'telegram', 'AI Newz', 'https://t.me/ai_newz')"
        )
    )
    db_session.execute(
        text("INSERT INTO user_sources (id, user_id, source_id, enabled) VALUES (1, 1, 1, 1)")
    )
    meta_with_title = json.dumps(
        {
            "schema_version": 2,
            "summary": {
                "last_good": {
                    "status": "current",
                    "input_fingerprint": f"input-v1:{'a' * 64}",
                    "result": {
                        "title": "AI-заголовок из метаданных",
                        "summary": "Короткий лид.",
                        "deep_summary": "Разбор.",
                        "fingerprint": f"v1:{'b' * 64}",
                        "provider": "openrouter",
                        "preset": "@preset/test",
                    },
                }
            },
        },
        ensure_ascii=False,
    )
    db_session.execute(
        text(
            "INSERT INTO feed_items "
            "(id, source_id, external_id, title, body_text, original_url, published_at, "
            "summary, ai_metadata, processing_status) VALUES "
            "(1, 1, 'tg-meta', NULL, 'Текст поста.', 'https://t.me/ai_newz/10', "
            "'2026-12-12 10:00:00', 'Короткий лид.', :meta, 'processed'), "
            "(2, 1, 'tg-none', NULL, 'Пост совсем без заголовка.', 'https://t.me/ai_newz/11', "
            "'2026-12-12 09:00:00', 'Лид без заголовка.', NULL, 'processed')"
        ),
        {"meta": meta_with_title},
    )
    db_session.commit()

    fake_row = type("_Row", (), {"ai_metadata": json.loads(meta_with_title)})()
    assert extract_ai_title(fake_row) == "AI-заголовок из метаданных"

    service = FeedService(db_session)
    feed = service.get_user_feed(user_id=1)
    by_id = {item.id: item for item in feed.items}
    assert by_id[1].title == "AI-заголовок из метаданных"
    assert by_id[2].title == "Без названия"

    detail_1 = service.get_feed_item_detail(user_id=1, item_id=1)
    assert detail_1 is not None
    assert detail_1.title == "AI-заголовок из метаданных"

    detail_2 = service.get_feed_item_detail(user_id=1, item_id=2)
    assert detail_2 is not None
    assert detail_2.title == "Без названия"
