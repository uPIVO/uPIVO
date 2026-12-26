"""Интеграционные и негативные тесты пакетного PUT интересов и пересчёта ленты (US3)."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.analysis_metadata import (
    FeedItemAIMetadata,
    StoredSummaryResult,
    SummaryResultHistory,
    content_input_fingerprint,
)
from app.ai.base import LLMError
from app.ai.dto import RelevanceResult, SummaryResult
from app.ai.repository import content_unit_from_feed_item
from app.core.config import Settings
from app.core.redis import set_redis_client_override
from app.db.session import get_db
from app.main import app
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import SourceType
from app.models.feed_item import FeedItem
from app.models.source import Source
from app.models.user import User
from app.models.user_interest import UserInterest
from app.models.user_source import UserSource
from app.services.user_relevance import (
    PostgresAdvisoryLock,
    UserRelevanceService,
    UserRelevanceStatus,
    get_interests_recalculation_status,
    interests_recalc_gen_key,
    trigger_interests_recalculation,
)
from app.services.user_relevance_storage import (
    ContentUnitRef,
    InterestGuardedRepository,
    UserRelevanceCatalog,
)
from tests.auth_helpers import UserClient as TestClient


class _FakeRedis:
    """Минимальный in-memory Redis с поддержкой GET/SET/INCR/EXPIRE и ZSET."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.ttls: dict[str, int] = {}

    def get(self, key: str) -> str | None:
        return self.kv.get(key)

    def set(self, key: str, value: str, *, ex: int | None = None) -> bool:
        self.kv[key] = value
        if ex is not None:
            self.ttls[key] = ex
        return True

    def incr(self, key: str) -> int:
        current = int(self.kv.get(key, "0")) + 1
        self.kv[key] = str(current)
        return current

    def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return True

    def zremrangebyscore(self, key: str, min_score: float | str, max_score: float | str) -> int:
        zset = self.zsets.get(key)
        if not zset:
            return 0
        lo = float("-inf") if min_score == "-inf" else float(min_score)
        hi = float("inf") if max_score == "+inf" else float(max_score)
        to_delete = [member for member, score in zset.items() if lo <= score <= hi]
        for member in to_delete:
            del zset[member]
        return len(to_delete)

    def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    def zrange(
        self, key: str, start: int, end: int, *, withscores: bool = False
    ) -> list[Any]:
        zset = self.zsets.get(key, {})
        ordered = sorted(zset.items(), key=lambda pair: (pair[1], pair[0]))
        stop = None if end == -1 else end + 1
        sliced = ordered[start:stop]
        if withscores:
            return [(member, score) for member, score in sliced]
        return [member for member, _score in sliced]

    def zadd(self, key: str, mapping: dict[str, float]) -> int:
        zset = self.zsets.setdefault(key, {})
        added = 0
        for member, score in mapping.items():
            if member not in zset:
                added += 1
            zset[member] = float(score)
        return added


class _RecordingSendTask:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def send_task(self, name: str, kwargs: dict[str, Any] | None = None) -> None:
        self.sent.append((name, dict(kwargs or {})))


_TABLES = (
    "CREATE TABLE users ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT, "
    "password_hash TEXT, is_guest BOOLEAN NOT NULL DEFAULT 0, "
    "last_active_at DATETIME, guest_client_key_hash VARCHAR(64) UNIQUE, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME)",
    "CREATE TABLE user_interests ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
    "text TEXT NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME, "
    "CONSTRAINT ck_user_interests_text_not_blank CHECK (length(trim(text)) > 0))",
    "CREATE UNIQUE INDEX uq_user_interests_user_text_lower "
    "ON user_interests (user_id, lower(trim(text)))",
    "CREATE TABLE sources ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, "
    "name TEXT NOT NULL, canonical_url TEXT NOT NULL, external_id TEXT, "
    "last_synced_at DATETIME, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE user_sources ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
    "source_id INTEGER NOT NULL, enabled BOOLEAN NOT NULL DEFAULT 1, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, UNIQUE (user_id, source_id))",
    "CREATE TABLE feed_items ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, source_id INTEGER NOT NULL, "
    "external_id TEXT NOT NULL, title TEXT, body_text TEXT NOT NULL, "
    "original_url TEXT NOT NULL, author TEXT, published_at DATETIME, "
    "collected_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "raw_payload TEXT, extracted_entities TEXT, content_hash TEXT, summary TEXT, "
    "importance_score REAL, ai_metadata TEXT, "
    "processing_status TEXT NOT NULL DEFAULT 'processed', "
    "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME, "
    "comment_refresh_stage INTEGER NOT NULL DEFAULT 0, last_comments_synced_at DATETIME)",
    "CREATE TABLE content_clusters ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, summary TEXT, "
    "importance_score REAL, ai_metadata TEXT, "
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE cluster_items ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, cluster_id INTEGER NOT NULL, "
    "feed_item_id INTEGER NOT NULL, is_primary BOOLEAN NOT NULL, "
    "UNIQUE (cluster_id, feed_item_id))",
    "CREATE TABLE user_item_scores ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
    "feed_item_id INTEGER, cluster_id INTEGER, relevance_score REAL, "
    "rank_score REAL, reason TEXT, "
    "calculated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "analysis_metadata TEXT)",
)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    with engine.begin() as conn:
        for stmt in _TABLES:
            conn.execute(text(stmt))
    factory = sessionmaker(bind=engine)
    fake_redis = _FakeRedis()
    recorder = _RecordingSendTask()

    set_redis_client_override(fake_redis)
    monkeypatch.setattr("app.workers.scheduler.celery_app", recorder)
    monkeypatch.setattr("app.services.user_relevance.get_engine", lambda: engine)

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            yield client, factory, fake_redis, recorder, engine
    finally:
        app.dependency_overrides.clear()
        set_redis_client_override(None)
        engine.dispose()


def _add_user(factory, email: str) -> int:
    with factory() as session:
        user = User(email=email, password_hash="test-hash")
        session.add(user)
        session.commit()
        return user.id


def _insert_score(
    factory, user_id: int, feed_item_id: int, *, relevance: float = 0.85
) -> None:
    metadata = {
        "schema_version": 2,
        "relevance": {
            "last_good": {
                "status": "current",
                "input_fingerprint": f"v1:{'a' * 64}",
                "source_input_fingerprint": f"input-v1:{'b' * 64}",
                "summary_lineage_fingerprint": f"summary-lineage-v1:{'c' * 64}",
                "interests_fingerprint": f"interests-v1:{'d' * 64}",
                "result": {
                    "relevance": relevance,
                    "fingerprint": f"v1:{'a' * 64}",
                    "provider": "fake",
                    "model": "test",
                },
            }
        },
    }
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO user_item_scores (user_id, feed_item_id, relevance_score, "
                "rank_score, reason, analysis_metadata) "
                "VALUES (:uid, :fid, :rel, 0.9, 'old reason', :meta)"
            ),
            {"uid": user_id, "fid": feed_item_id, "rel": relevance, "meta": json.dumps(metadata)},
        )
        session.commit()


def test_put_interests_single_cycle_invalidates_scores_and_enforces_auth(env):
    client, factory, _redis, recorder, _engine = env
    owner_id = _add_user(factory, "owner@example.com")
    other_id = _add_user(factory, "other@example.com")
    _insert_score(factory, owner_id, 101, relevance=0.9)
    _insert_score(factory, owner_id, 102, relevance=0.7)

    # Проверка require_same_user: без авторизации 401, чужой user_id — 403.
    unauth_put = client.put(
        "/api/users/999/interests",
        json={"interests": [{"text": "ИИ"}]},
    )
    unauth_status = client.get("/api/users/999/interests/recalculation-status")
    assert unauth_put.status_code == 401
    assert unauth_status.status_code == 401

    from app.auth.tokens import issue_token
    from app.core.auth import get_auth_secret

    other_token = issue_token(user_id=other_id, secret=get_auth_secret(), ttl_seconds=3600)
    forbidden_put = client.put(
        f"/api/users/{owner_id}/interests",
        json={"interests": [{"text": "ИИ"}]},
        headers={"Authorization": f"Bearer {other_token}"},
    )
    forbidden_status = client.get(
        f"/api/users/{owner_id}/interests/recalculation-status",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert forbidden_put.status_code == 403
    assert forbidden_status.status_code == 403

    # Начальный статус до изменений — idle.
    initial_status = client.get(f"/api/users/{owner_id}/interests/recalculation-status")
    assert initial_status.status_code == 200
    assert initial_status.json()["status"] == "idle"

    # Пакетное сохранение с дедупликацией без учёта регистра — один цикл пересчёта.
    put_resp = client.put(
        f"/api/users/{owner_id}/interests",
        json={
            "interests": [
                {"text": "  Искусственный интеллект  "},
                {"text": "искусственный интеллект"},
                {"text": "Веб-разработка"},
            ]
        },
    )
    assert put_resp.status_code == 200
    body = put_resp.json()
    assert [i["text"] for i in body["interests"]] == [
        "Искусственный интеллект",
        "Веб-разработка",
    ]
    assert body["recalculation"]["status"] == "queued"
    assert body["recalculation"]["generation"] == 1
    assert recorder.sent == [
        ("relevance.recalculate_user", {"user_id": owner_id, "generation": 1})
    ]

    # Все прежние оценки (вкл. rank_score и reason) сброшены в NULL.
    with factory() as session:
        rows = session.execute(
            text(
                "SELECT relevance_score, rank_score, reason FROM user_item_scores "
                "WHERE user_id = :uid"
            ),
            {"uid": owner_id},
        ).all()
    assert rows == [(None, None, None), (None, None, None)]

    # Статус читается из Redis.
    status_resp = client.get(f"/api/users/{owner_id}/interests/recalculation-status")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "queued"
    assert status_resp.json()["generation"] == 1

    # Повторный PUT с тем же списком — no-op (новый пересчёт не ставится).
    noop_resp = client.put(
        f"/api/users/{owner_id}/interests",
        json={
            "interests": [
                {"text": "Искусственный интеллект"},
                {"text": "Веб-разработка"},
            ]
        },
    )
    assert noop_resp.status_code == 200
    assert len(recorder.sent) == 1


def test_put_empty_interests_clears_scores_and_returns_idle_without_enqueue(env):
    client, factory, _redis, recorder, _engine = env
    user_id = _add_user(factory, "empty-list@example.com")
    client.put(f"/api/users/{user_id}/interests", json={"interests": [{"text": "ИИ"}]})
    _insert_score(factory, user_id, 201, relevance=0.75)
    recorder.sent.clear()

    resp = client.put(f"/api/users/{user_id}/interests", json={"interests": []})
    assert resp.status_code == 200
    body = resp.json()
    assert body["interests"] == []
    assert body["recalculation"]["status"] == "idle"
    assert body["recalculation"]["generation"] == 2
    assert recorder.sent == []

    with factory() as session:
        rel = session.scalar(
            text("SELECT relevance_score FROM user_item_scores WHERE user_id = :uid"),
            {"uid": user_id},
        )
    assert rel is None


def test_sliding_rate_limit_5_per_5_min_still_saves_interests(env):
    client, factory, _redis, recorder, _engine = env
    user_id = _add_user(factory, "ratelimit@example.com")

    for idx in range(1, 6):
        resp = client.put(
            f"/api/users/{user_id}/interests",
            json={"interests": [{"text": f"Тема {idx}"}]},
        )
        assert resp.status_code == 200
        assert resp.json()["recalculation"]["status"] == "queued"

    assert len(recorder.sent) == 5

    # 6-е сохранение за 5 минут: интересы сохраняются в БД, статус rate_limited, задача не ставится.
    sixth = client.put(
        f"/api/users/{user_id}/interests",
        json={"interests": [{"text": "Тема 6 — новая"}]},
    )
    assert sixth.status_code == 200
    sixth_body = sixth.json()
    assert [i["text"] for i in sixth_body["interests"]] == ["Тема 6 — новая"]
    assert sixth_body["recalculation"]["status"] == "rate_limited"
    assert sixth_body["recalculation"]["retry_after_seconds"] >= 1
    assert "слишком часто" in (sixth_body["recalculation"]["message"] or "")
    assert len(recorder.sent) == 5

    # GET /recalculation-status также возвращает rate_limited.
    status_resp = client.get(f"/api/users/{user_id}/interests/recalculation-status")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "rate_limited"
    assert status_resp.json()["retry_after_seconds"] >= 1


def test_recent_candidate_units_enforces_window_limit_and_enabled_sources(env):
    _client, factory, _redis, _recorder, _engine = env
    now = datetime(2026, 12, 26, 12, 0, 0)

    with factory() as session:
        user = User(email="window@example.com", password_hash="hash")
        src_on = Source(
            type=SourceType.TELEGRAM,
            name="Включённый",
            canonical_url="https://t.me/src_on",
        )
        src_off = Source(
            type=SourceType.TELEGRAM,
            name="Выключенный",
            canonical_url="https://t.me/src_off",
        )
        session.add_all([user, src_on, src_off])
        session.flush()
        session.add_all(
            [
                UserSource(user_id=user.id, source_id=src_on.id, enabled=True),
                UserSource(user_id=user.id, source_id=src_off.id, enabled=False),
            ]
        )

        # 4 свежих публикации (внутри 7 дней), 1 старая (10 дней назад),
        # 1 без выжимки, 1 из выключенного источника, 1 кластер (свежий).
        fresh_items = [
            FeedItem(
                source_id=src_on.id,
                external_id=f"fresh-{i}",
                title=f"Свежая {i}",
                body_text=f"Текст {i}",
                original_url=f"https://t.me/src_on/{i}",
                published_at=now - timedelta(hours=i + 1),
                summary=f"Выжимка {i}",
            )
            for i in range(4)
        ]
        old_item = FeedItem(
            source_id=src_on.id,
            external_id="old-1",
            title="Старая",
            body_text="Старый текст",
            original_url="https://t.me/src_on/old",
            published_at=now - timedelta(days=10),
            summary="Старая выжимка",
        )
        blank_summary = FeedItem(
            source_id=src_on.id,
            external_id="blank-1",
            title="Пустая",
            body_text="Текст",
            original_url="https://t.me/src_on/blank",
            published_at=now - timedelta(minutes=5),
            summary="   ",
        )
        disabled_item = FeedItem(
            source_id=src_off.id,
            external_id="off-1",
            title="Выключенная",
            body_text="Текст",
            original_url="https://t.me/src_off/1",
            published_at=now - timedelta(minutes=1),
            summary="Выжимка выкл",
        )
        cluster_member = FeedItem(
            source_id=src_on.id,
            external_id="cm-1",
            title="Участник кластера",
            body_text="Текст",
            original_url="https://t.me/src_on/cm1",
            published_at=now - timedelta(minutes=10),
            summary="Выжимка участника",
        )
        session.add_all([*fresh_items, old_item, blank_summary, disabled_item, cluster_member])
        session.flush()

        cluster = ContentCluster(
            title="Кластер",
            summary="Выжимка кластера",
            created_at=now - timedelta(minutes=10),
        )
        session.add(cluster)
        session.flush()
        session.add(
            ClusterItem(cluster_id=cluster.id, feed_item_id=cluster_member.id, is_primary=True)
        )
        session.commit()
        user_id = user.id
        expected_top3 = [
            ContentUnitRef(kind="cluster", unit_id=cluster.id),
            ContentUnitRef(kind="feed_item", unit_id=fresh_items[0].id),
            ContentUnitRef(kind="feed_item", unit_id=fresh_items[1].id),
        ]

    catalog = UserRelevanceCatalog(session_factory=factory)
    selected = catalog.recent_candidate_units(user_id, max_units=3, window_days=7, now=now)
    assert selected == expected_top3


def _seed_items_for_worker(factory, *, count: int, now: datetime) -> tuple[int, list[int]]:
    with factory() as session:
        user = User(email=f"worker-{time.time_ns()}@example.com", password_hash="hash")
        source = Source(
            type=SourceType.TELEGRAM,
            name="Источник",
            canonical_url=f"https://t.me/src_{time.time_ns()}",
        )
        session.add_all([user, source])
        session.flush()
        session.add(UserSource(user_id=user.id, source_id=source.id, enabled=True))
        session.add(UserInterest(user_id=user.id, text="ИИ"))
        items = [
            FeedItem(
                source_id=source.id,
                external_id=f"w-{i}",
                title=f"Заголовок {i}",
                body_text=f"Текст {i}",
                original_url=f"https://t.me/src/{i}",
                published_at=now - timedelta(hours=i + 1),
            )
            for i in range(count)
        ]
        session.add_all(items)
        session.flush()
        for item in items:
            unit = content_unit_from_feed_item(item, source.name)
            summary = SummaryResult(
                summary=f"Выжимка {item.id}",
                fingerprint=f"v1:{'a' * 64}",
                provider="fake",
                preset="test",
            )
            item.summary = summary.summary
            item.ai_metadata = FeedItemAIMetadata(
                summary=SummaryResultHistory(
                    last_good=StoredSummaryResult(
                        status="current",
                        input_fingerprint=content_input_fingerprint(unit),
                        result=summary,
                    )
                )
            ).model_dump(mode="json", exclude_none=True)
        session.commit()
        return user.id, [item.id for item in items]


class _FakeRelevanceScorer:
    def __init__(self, fail_unit_ids: set[int] | None = None, on_call=None) -> None:
        self.fail_unit_ids = fail_unit_ids or set()
        self.on_call = on_call
        self.calls: list[int] = []

    def validate_configuration(self) -> None:
        return None

    async def score_relevance(self, value: dict[str, Any], *, prior_result: Any, force: bool):
        unit_id = int(str(value["summary"]).rsplit(" ", 1)[-1])
        self.calls.append(unit_id)
        if self.on_call is not None:
            await self.on_call(unit_id)
        if unit_id in self.fail_unit_ids:
            raise LLMError("AI provider error")
        return SimpleNamespace(
            result=RelevanceResult(
                relevance=0.91,
                fingerprint=f"v1:{'c' * 64}",
                provider="fake",
                model="test",
            ),
            reused=False,
        )


def test_generation_guard_aborts_stale_worker_without_overwriting_status(env):
    _client, factory, fake_redis, _recorder, engine = env
    now = datetime(2026, 12, 26, 12, 0, 0)
    user_id, _item_ids = _seed_items_for_worker(factory, count=4, now=now)

    # Поколение 1 поставлено в очередь.
    first_status = trigger_interests_recalculation(user_id, has_interests=True)
    assert first_status.generation == 1

    async def bump_generation_on_first_call(_unit_id: int) -> None:
        # Пока воркер поколения 1 оценивает первую единицу, пользователь сохраняет новые интересы.
        if int(fake_redis.get(interests_recalc_gen_key(user_id)) or "0") == 1:
            trigger_interests_recalculation(user_id, has_interests=True)

    scorer = _FakeRelevanceScorer(on_call=bump_generation_on_first_call)
    service = UserRelevanceService(
        session_factory=factory,
        relevance_service_factory=lambda: scorer,
        repository=InterestGuardedRepository(),
        catalog=UserRelevanceCatalog(session_factory=factory),
        scheduler=_RecordingSendTask(),
        lock=PostgresAdvisoryLock(engine_factory=lambda: engine),
    )
    settings = Settings(interests_recalc_concurrency=1, interests_recalc_max_units=40)

    asyncio.run(
        service.recalculate_recent_window_for_user(
            user_id, generation=1, settings=settings, now=now
        )
    )

    # Воркер поколения 1 остановился после 1-й единицы и не перетёр статус поколения 2.
    assert len(scorer.calls) == 1
    current = get_interests_recalculation_status(user_id)
    assert current.generation == 2
    assert current.status == "queued"


def test_recalculation_honest_statuses_completed_warnings_and_failed(env):
    _client, factory, _redis, _recorder, engine = env
    now = datetime(2026, 12, 26, 12, 0, 0)
    user_id, item_ids = _seed_items_for_worker(factory, count=2, now=now)
    settings = Settings(interests_recalc_concurrency=2, interests_recalc_max_units=40)
    lock = PostgresAdvisoryLock(engine_factory=lambda: engine)

    # 1. Частичный сбой AI -> completed_with_warnings.
    gen1 = trigger_interests_recalculation(user_id, has_interests=True).generation
    partial_service = UserRelevanceService(
        session_factory=factory,
        relevance_service_factory=lambda: _FakeRelevanceScorer(fail_unit_ids={item_ids[0]}),
        repository=InterestGuardedRepository(),
        catalog=UserRelevanceCatalog(session_factory=factory),
        scheduler=_RecordingSendTask(),
        lock=lock,
    )
    partial = asyncio.run(
        partial_service.recalculate_recent_window_for_user(
            user_id, generation=gen1, settings=settings, now=now
        )
    )
    assert partial.status == "completed_with_warnings"
    assert partial.total_units == 2
    assert partial.processed_units == 2
    assert partial.failed_units == 1

    # 2. Полный сбой AI -> failed (не маскируется под completed).
    gen2 = trigger_interests_recalculation(user_id, has_interests=True).generation
    failing_service = UserRelevanceService(
        session_factory=factory,
        relevance_service_factory=lambda: _FakeRelevanceScorer(fail_unit_ids=set(item_ids)),
        repository=InterestGuardedRepository(),
        catalog=UserRelevanceCatalog(session_factory=factory),
        scheduler=_RecordingSendTask(),
        lock=lock,
    )
    failed = asyncio.run(
        failing_service.recalculate_recent_window_for_user(
            user_id, generation=gen2, settings=settings, now=now
        )
    )
    assert failed.status == "failed"
    assert failed.total_units == 2
    assert failed.processed_units == 2
    assert failed.failed_units == 2

    # 3. Полный успех -> completed и оценки сохранены в БД.
    gen3 = trigger_interests_recalculation(user_id, has_interests=True).generation
    ok_service = UserRelevanceService(
        session_factory=factory,
        relevance_service_factory=lambda: _FakeRelevanceScorer(),
        repository=InterestGuardedRepository(),
        catalog=UserRelevanceCatalog(session_factory=factory),
        scheduler=_RecordingSendTask(),
        lock=lock,
    )
    ok = asyncio.run(
        ok_service.recalculate_recent_window_for_user(
            user_id, generation=gen3, settings=settings, now=now
        )
    )
    assert ok.status == "completed"
    assert ok.total_units == 2
    assert ok.processed_units == 2
    assert ok.failed_units == 0
    assert get_interests_recalculation_status(user_id).status == "completed"


def test_celery_recalculate_user_task_with_generation_returns_status_dict(
    env, monkeypatch: pytest.MonkeyPatch
):
    from app.workers import tasks

    _client, factory, _redis, _recorder, engine = env
    now = datetime(2026, 12, 26, 12, 0, 0)
    user_id, _item_ids = _seed_items_for_worker(factory, count=1, now=now)
    gen = trigger_interests_recalculation(user_id, has_interests=True).generation

    fake_service = UserRelevanceService(
        session_factory=factory,
        relevance_service_factory=lambda: _FakeRelevanceScorer(),
        repository=InterestGuardedRepository(),
        catalog=UserRelevanceCatalog(session_factory=factory),
        scheduler=_RecordingSendTask(),
        lock=PostgresAdvisoryLock(engine_factory=lambda: engine),
    )
    monkeypatch.setattr(tasks, "build_default_service", lambda **_kwargs: fake_service)

    result = tasks.recalculate_user_task(user_id, generation=gen)
    assert isinstance(result, dict)
    assert result["status"] == "completed"
    assert result["generation"] == gen
    assert result["total_units"] == 1
    assert result["processed_units"] == 1
    assert result["failed_units"] == 0
    assert UserRelevanceStatus.CURRENT.value == "current"


def test_legacy_post_patch_delete_enqueue_only_bounded_task_even_with_viewed_provider(
    env, monkeypatch: pytest.MonkeyPatch
):
    client, factory, _redis, recorder, _engine = env
    user_id = _add_user(factory, "legacy-single@example.com")

    class _StubViewedProvider:
        def was_viewed(self, _user_id: int, _kind: str, _unit_id: int) -> bool:
            return False

    monkeypatch.setattr(
        "app.services.viewed_status.get_viewed_status_provider",
        lambda: _StubViewedProvider(),
    )

    created = client.post(f"/api/users/{user_id}/interests", json={"text": "ИИ"})
    assert created.status_code == 201
    interest_id = created.json()["id"]
    assert recorder.sent == [
        ("relevance.recalculate_user", {"user_id": user_id, "generation": 1})
    ]

    patched = client.patch(
        f"/api/users/{user_id}/interests/{interest_id}", json={"text": "Роботы"}
    )
    assert patched.status_code == 200
    assert recorder.sent == [
        ("relevance.recalculate_user", {"user_id": user_id, "generation": 1}),
        ("relevance.recalculate_user", {"user_id": user_id, "generation": 2}),
    ]

    deleted = client.delete(f"/api/users/{user_id}/interests/{interest_id}")
    assert deleted.status_code == 204
    # Удаление последнего интереса не ставит задачу и переводит статус в idle.
    assert len(recorder.sent) == 2
    status = get_interests_recalculation_status(user_id)
    assert status.status == "idle"
    assert status.generation == 3


def test_noop_put_returns_idle_for_stale_terminal_status_and_keeps_active_status(env):
    from app.services.user_relevance import interests_recalc_status_key

    client, factory, fake_redis, recorder, _engine = env
    user_id = _add_user(factory, "noop-status@example.com")

    first = client.put(f"/api/users/{user_id}/interests", json={"interests": [{"text": "ИИ"}]})
    assert first.status_code == 200
    assert first.json()["recalculation"]["status"] == "queued"
    recorder.sent.clear()

    # Пока статус активен (queued / running), no-op PUT возвращает его без нового запуска.
    noop_queued = client.put(
        f"/api/users/{user_id}/interests", json={"interests": [{"text": "ИИ"}]}
    )
    assert noop_queued.status_code == 200
    assert noop_queued.json()["recalculation"]["status"] == "queued"
    assert recorder.sent == []

    status_key = interests_recalc_status_key(user_id)
    fake_redis.set(
        status_key,
        json.dumps(
            {
                "status": "running",
                "generation": 1,
                "total_units": 5,
                "processed_units": 2,
                "failed_units": 0,
                "retry_after_seconds": None,
                "message": "Подстраиваем ленту под новые интересы…",
                "updated_at": "2026-12-26T12:00:00Z",
            }
        ),
    )
    noop_running = client.put(
        f"/api/users/{user_id}/interests", json={"interests": [{"text": "ИИ"}]}
    )
    assert noop_running.status_code == 200
    assert noop_running.json()["recalculation"]["status"] == "running"
    assert noop_running.json()["recalculation"]["processed_units"] == 2

    # Устаревшие rate_limited / failed не должны возвращаться на no-op PUT — возвращается idle.
    for stale_status in ("rate_limited", "failed", "completed"):
        fake_redis.set(
            status_key,
            json.dumps(
                {
                    "status": stale_status,
                    "generation": 1,
                    "total_units": 0,
                    "processed_units": 0,
                    "failed_units": 0,
                    "retry_after_seconds": 120 if stale_status == "rate_limited" else None,
                    "message": "Старое сообщение",
                    "updated_at": "2026-12-26T12:00:00Z",
                }
            ),
        )
        noop_resp = client.put(
            f"/api/users/{user_id}/interests", json={"interests": [{"text": "ИИ"}]}
        )
        assert noop_resp.status_code == 200
        recalc = noop_resp.json()["recalculation"]
        assert recalc["status"] == "idle"
        assert recalc["retry_after_seconds"] is None
        assert recalc["message"] is None
        assert recorder.sent == []
