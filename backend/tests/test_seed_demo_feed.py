"""Тесты живого режима seed_demo_feed: лимиты AI и ограничение/конкурентность мнений."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import (
    ClusterItem,
    ContentCluster,
    FeedItem,
    ProcessingStatus,
    Source,
    SourceComment,
    SourceType,
    User,
    UserSource,
)
from app.pipeline.run import PipelineResult
from app.processing.normalize import NormalizeStats
from app.services.collect import UserCollectResult
from scripts import seed_demo_feed
from scripts.demo_snapshot import ExportStats


def _create_sqlite_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  email TEXT UNIQUE,"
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
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  type TEXT NOT NULL,"
                "  name TEXT NOT NULL,"
                "  canonical_url TEXT NOT NULL,"
                "  external_id TEXT,"
                "  last_synced_at DATETIME,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_sources ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  user_id INTEGER NOT NULL,"
                "  source_id INTEGER NOT NULL,"
                "  enabled BOOLEAN NOT NULL DEFAULT 1,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  UNIQUE(user_id, source_id)"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE feed_items ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  source_id INTEGER NOT NULL,"
                "  external_id TEXT NOT NULL,"
                "  title TEXT,"
                "  body_text TEXT NOT NULL,"
                "  original_url TEXT NOT NULL,"
                "  author TEXT,"
                "  published_at DATETIME,"
                "  collected_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  raw_payload JSON,"
                "  extracted_entities JSON,"
                "  content_hash TEXT,"
                "  summary TEXT,"
                "  importance_score REAL,"
                "  ai_metadata JSON,"
                "  processing_status TEXT NOT NULL DEFAULT 'pending',"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  updated_at DATETIME,"
                "  comment_refresh_stage INTEGER NOT NULL DEFAULT 0,"
                "  last_comments_synced_at DATETIME,"
                "  UNIQUE(source_id, external_id)"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE content_clusters ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  title TEXT,"
                "  summary TEXT,"
                "  importance_score REAL,"
                "  ai_metadata JSON,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE cluster_items ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  cluster_id INTEGER NOT NULL,"
                "  feed_item_id INTEGER NOT NULL UNIQUE,"
                "  is_primary BOOLEAN NOT NULL DEFAULT 0,"
                "  UNIQUE(cluster_id, feed_item_id)"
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
                "  collected_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  UNIQUE(feed_item_id, external_id)"
                ")"
            )
        )
    return sessionmaker(bind=engine)


def test_parse_args_supports_ai_limit_and_validates_positive() -> None:
    default_args = seed_demo_feed.parse_args(["--live", "--limit", "2"])
    assert default_args.ai_limit is None

    explicit_args = seed_demo_feed.parse_args(["--live", "--limit", "2", "--ai-limit", "10"])
    assert explicit_args.ai_limit == 10

    with pytest.raises(SystemExit):
        seed_demo_feed.parse_args(["--live", "--ai-limit", "0"])


def test_run_live_passes_scaled_ai_limit_and_caps_community_opinions(monkeypatch) -> None:
    factory = _create_sqlite_session_factory()
    pipeline_calls: list[dict[str, object]] = []
    opinion_calls: list[dict[str, object]] = []

    async def fake_run_pipeline(identifier, *, session_factory, limit, ai_limit, dispatch):
        pipeline_calls.append(
            {
                "identifier": identifier,
                "limit": limit,
                "ai_limit": ai_limit,
            }
        )
        return PipelineResult(
            user_id=1,
            email=identifier,
            collect=UserCollectResult(user_id=1, email=identifier, outcomes=[]),
            normalize=NormalizeStats(processed=0, failed=0, skipped=0),
            clusters=[],
            unclustered=0,
            dry_run=False,
        )

    async def fake_refresh_opinions(session_factory, *, user_id, min_comments, limit=None):
        opinion_calls.append(
            {
                "user_id": user_id,
                "min_comments": min_comments,
                "limit": limit,
            }
        )
        return {"refreshed": 2, "failed": 0}

    def fake_export(db, *, user_id, snapshot_path, media_dir):
        return ExportStats(
            sources=4,
            feed_items=8,
            clusters=1,
            comments=6,
            community_opinions=2,
            images=0,
            media_files_copied=0,
        )

    monkeypatch.setattr(seed_demo_feed, "_check_telegram_env", lambda: None)
    monkeypatch.setattr(seed_demo_feed, "run_pipeline", fake_run_pipeline)
    monkeypatch.setattr(
        seed_demo_feed, "_refresh_community_opinions_for_user", fake_refresh_opinions
    )
    monkeypatch.setattr(seed_demo_feed, "export_demo_snapshot", fake_export)
    monkeypatch.setattr(
        seed_demo_feed,
        "get_settings",
        lambda: SimpleNamespace(community_opinion_min_comments=3),
    )

    asyncio.run(seed_demo_feed._run_live(factory, limit=2, export_repo=False))
    expected_default_ai_limit = 2 * len(seed_demo_feed.DEFAULT_LIVE_SOURCES)
    assert pipeline_calls == [
        {
            "identifier": seed_demo_feed.DEMO_EMAIL,
            "limit": 2,
            "ai_limit": expected_default_ai_limit,
        }
    ]
    assert opinion_calls == [
        {
            "user_id": 1,
            "min_comments": 3,
            "limit": expected_default_ai_limit,
        }
    ]

    asyncio.run(seed_demo_feed._run_live(factory, limit=2, export_repo=False, ai_limit=5))
    assert pipeline_calls[-1]["ai_limit"] == 5
    assert opinion_calls[-1]["limit"] == 5


def test_refresh_community_opinions_selects_newest_caps_limit_and_runs_concurrently(
    monkeypatch,
) -> None:
    factory = _create_sqlite_session_factory()
    with factory() as db:
        user = User(email="demo@upivo.ru", password_hash="hashed")
        source = Source(
            type=SourceType.HABR,
            name="Habr",
            canonical_url="https://habr.com/ru/rss/articles/",
            external_id="habr:articles",
        )
        db.add_all([user, source])
        db.flush()
        db.add(UserSource(user_id=user.id, source_id=source.id, enabled=True))

        # 2 кластера (каждый с 2 комментариями) и 4 одиночные публикации (каждая с 2 комментариями).
        cluster_ids: list[int] = []
        for idx in range(2):
            cluster = ContentCluster(title=f"Cluster {idx}")
            db.add(cluster)
            db.flush()
            cluster_ids.append(cluster.id)
            item = FeedItem(
                source_id=source.id,
                external_id=f"c-item-{idx}",
                title=f"Cluster item {idx}",
                body_text="Body",
                original_url=f"https://habr.com/ru/articles/c{idx}/",
                processing_status=ProcessingStatus.PROCESSED,
            )
            db.add(item)
            db.flush()
            db.add(ClusterItem(cluster_id=cluster.id, feed_item_id=item.id, is_primary=True))
            db.add_all(
                [
                    SourceComment(
                        feed_item_id=item.id, external_id=f"cc-{idx}-1", body_text="Comment 1"
                    ),
                    SourceComment(
                        feed_item_id=item.id, external_id=f"cc-{idx}-2", body_text="Comment 2"
                    ),
                ]
            )

        solo_ids: list[int] = []
        for idx in range(4):
            item = FeedItem(
                source_id=source.id,
                external_id=f"solo-{idx}",
                title=f"Solo {idx}",
                body_text="Body",
                original_url=f"https://habr.com/ru/articles/s{idx}/",
                processing_status=ProcessingStatus.PROCESSED,
            )
            db.add(item)
            db.flush()
            solo_ids.append(item.id)
            db.add_all(
                [
                    SourceComment(
                        feed_item_id=item.id, external_id=f"sc-{idx}-1", body_text="Comment 1"
                    ),
                    SourceComment(
                        feed_item_id=item.id, external_id=f"sc-{idx}-2", body_text="Comment 2"
                    ),
                ]
            )

        user_id = user.id
        db.commit()

    called: list[tuple[str, int]] = []
    in_flight = 0
    max_in_flight = 0

    async def fake_refresh_unit(_factory, *, kind, unit_id):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        try:
            await asyncio.sleep(0.02)
            called.append((kind, unit_id))
            if kind == "feed_item" and unit_id == solo_ids[-1]:
                raise RuntimeError("OpenRouter timeout")
            return "created"
        finally:
            in_flight -= 1

    monkeypatch.setattr(seed_demo_feed, "refresh_community_opinion_for_unit", fake_refresh_unit)

    stats = asyncio.run(
        seed_demo_feed._refresh_community_opinions_for_user(
            factory,
            user_id=user_id,
            min_comments=2,
            limit=4,
            concurrency=2,
        )
    )

    # 2 самых свежих кластера (desc) + 2 самые свежие одиночные публикации (desc) = 4.
    assert set(called) == {
        ("cluster", cluster_ids[1]),
        ("cluster", cluster_ids[0]),
        ("feed_item", solo_ids[3]),
        ("feed_item", solo_ids[2]),
    }
    assert max_in_flight == 2
    assert stats == {"refreshed": 3, "failed": 1}


def _seed_stale_rows(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        stale_user = User(email="stale@example.com", password_hash="x")
        stale_source = Source(
            type=SourceType.HABR,
            name="Stale Habr",
            canonical_url="https://habr.com/ru/rss/articles/",
            external_id="stale:habr",
        )
        db.add_all([stale_user, stale_source])
        db.flush()
        db.add(UserSource(user_id=stale_user.id, source_id=stale_source.id, enabled=True))
        db.add(
            FeedItem(
                source_id=stale_source.id,
                external_id="stale-item-1",
                title="Старая публикация",
                body_text="Старый текст",
                original_url="https://habr.com/ru/articles/stale-1/",
                processing_status=ProcessingStatus.PROCESSED,
            )
        )
        db.commit()


def test_run_live_resets_database_before_seeding(monkeypatch) -> None:
    factory = _create_sqlite_session_factory()
    _seed_stale_rows(factory)

    async def fake_run_pipeline(identifier, *, session_factory, limit, ai_limit, dispatch):
        with session_factory() as db:
            # Старые строки очищены до запуска конвейера; остался только свежий demo@upivo.ru.
            assert db.scalar(select(User).where(User.email == "stale@example.com")) is None
            assert db.scalar(select(FeedItem).where(FeedItem.external_id == "stale-item-1")) is None
            assert (
                db.scalar(select(User).where(User.email == seed_demo_feed.DEMO_EMAIL)) is not None
            )
        return PipelineResult(
            user_id=1,
            email=identifier,
            collect=UserCollectResult(user_id=1, email=identifier, outcomes=[]),
            normalize=NormalizeStats(processed=0, failed=0, skipped=0),
            clusters=[],
            unclustered=0,
            dry_run=False,
        )

    async def fake_refresh_opinions(session_factory, *, user_id, min_comments, limit=None):
        return {"refreshed": 0, "failed": 0}

    def fake_export(db, *, user_id, snapshot_path, media_dir):
        return ExportStats()

    monkeypatch.setattr(seed_demo_feed, "_check_telegram_env", lambda: None)
    monkeypatch.setattr(seed_demo_feed, "run_pipeline", fake_run_pipeline)
    monkeypatch.setattr(
        seed_demo_feed, "_refresh_community_opinions_for_user", fake_refresh_opinions
    )
    monkeypatch.setattr(seed_demo_feed, "export_demo_snapshot", fake_export)
    monkeypatch.setattr(
        seed_demo_feed,
        "get_settings",
        lambda: SimpleNamespace(community_opinion_min_comments=3),
    )

    asyncio.run(seed_demo_feed._run_live(factory, limit=2, export_repo=False))


def test_main_restore_resets_database_while_standalone_export_keeps_it(
    monkeypatch, tmp_path: Path
) -> None:
    factory = _create_sqlite_session_factory()
    _seed_stale_rows(factory)

    snapshot_path = tmp_path / "snap.json"
    snapshot_path.write_text(
        json.dumps(
            {
                "version": 2,
                "sources": [
                    {
                        "key": "habr:habr:articles",
                        "type": "habr",
                        "name": "Habr",
                        "canonical_url": "https://habr.com/ru/rss/articles/",
                        "external_id": "habr:articles",
                    }
                ],
                "feed_items": [
                    {
                        "source_key": "habr:habr:articles",
                        "external_id": "fresh-1",
                        "title": "Новая публикация",
                        "body_text": "Свежий текст",
                        "original_url": "https://habr.com/ru/articles/fresh-1/",
                        "processing_status": "processed",
                    }
                ],
                "clusters": [],
                "comments": [],
                "community_opinions": [],
                "images": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    fake_settings = SimpleNamespace(
        log_level="INFO",
        database_url=SimpleNamespace(get_secret_value=lambda: "sqlite://"),
    )
    monkeypatch.setattr(seed_demo_feed, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(seed_demo_feed, "configure_logging", lambda _lvl: None)
    monkeypatch.setattr(seed_demo_feed, "create_engine", lambda _url: factory.kw["bind"])
    monkeypatch.setattr(seed_demo_feed, "sessionmaker", lambda bind: factory)

    rc = seed_demo_feed.main(["--input", str(snapshot_path)])
    assert rc == 0

    with factory() as db:
        assert db.scalar(select(User).where(User.email == "stale@example.com")) is None
        assert db.scalar(select(FeedItem).where(FeedItem.external_id == "stale-item-1")) is None
        assert db.scalar(select(User).where(User.email == seed_demo_feed.DEMO_EMAIL)) is not None
        assert db.scalar(select(FeedItem).where(FeedItem.external_id == "fresh-1")) is not None

    # Самостоятельный --export-repo не должен очищать БД.
    export_target = tmp_path / "exported.json"
    monkeypatch.setattr(seed_demo_feed, "REPO_SNAPSHOT_PATH", export_target)
    monkeypatch.setattr(
        seed_demo_feed,
        "export_demo_snapshot",
        lambda db, *, user_id, snapshot_path, media_dir: ExportStats(
            sources=1, feed_items=len(db.scalars(select(FeedItem)).all())
        ),
    )

    rc_export = seed_demo_feed.main(["--export-repo"])
    assert rc_export == 0

    with factory() as db:
        assert db.scalar(select(User).where(User.email == seed_demo_feed.DEMO_EMAIL)) is not None
        assert db.scalar(select(FeedItem).where(FeedItem.external_id == "fresh-1")) is not None
