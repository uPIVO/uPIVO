"""Тесты экспорта/импорта снимков демо-ленты и CLI seed_demo_feed."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.connectors.habr.client import HabrClient
from app.models import (
    ClusterItem,
    CommunityOpinionSummary,
    ContentCluster,
    FeedItem,
    FeedItemImage,
    ProcessingStatus,
    Source,
    SourceComment,
    SourceType,
    User,
    UserSource,
)
from app.storage import LocalMediaStorage
from scripts.demo_snapshot import (
    SNAPSHOT_VERSION,
    export_demo_snapshot,
    import_demo_snapshot,
)
from scripts.seed_demo_feed import (
    ensure_default_live_sources,
    parse_args,
)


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
        conn.execute(
            text(
                "CREATE TABLE community_opinion_summaries ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  target_kind TEXT NOT NULL,"
                "  feed_item_id INTEGER UNIQUE,"
                "  cluster_id INTEGER UNIQUE,"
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
                "CREATE TABLE feed_item_images ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  feed_item_id INTEGER NOT NULL,"
                "  storage_key TEXT NOT NULL UNIQUE,"
                "  mime_type TEXT NOT NULL,"
                "  size_bytes INTEGER NOT NULL,"
                "  width INTEGER,"
                "  height INTEGER,"
                "  position INTEGER NOT NULL DEFAULT 0,"
                "  is_primary BOOLEAN NOT NULL DEFAULT 0,"
                "  source_url TEXT,"
                "  sha256 TEXT,"
                "  caption TEXT,"
                "  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  UNIQUE(feed_item_id, sha256)"
                ")"
            )
        )
    return sessionmaker(bind=engine)


def _seed_rich_source_db(db: Session, storage_dir: Path) -> tuple[User, str]:
    user = User(email="demo@upivo.ru", password_hash="hashed")
    db.add(user)
    db.flush()

    sources = [
        Source(
            type=SourceType.HABR,
            name="Habr",
            canonical_url="https://habr.com/ru/rss/articles/",
            external_id="habr:articles",
        ),
        Source(
            type=SourceType.REDDIT,
            name="r/localllama",
            canonical_url="https://www.reddit.com/r/localllama/",
            external_id="localllama",
        ),
        Source(
            type=SourceType.YOUTUBE,
            name="AI Explained",
            canonical_url="https://www.youtube.com/channel/UCNJ1Ymd5yFuUPtn21xtRbbw",
            external_id="UCNJ1Ymd5yFuUPtn21xtRbbw",
        ),
        Source(
            type=SourceType.TELEGRAM,
            name="AI Newz",
            canonical_url="https://t.me/ai_newz",
            external_id="-1001234567890",
        ),
    ]
    db.add_all(sources)
    db.flush()
    for src in sources:
        db.add(UserSource(user_id=user.id, source_id=src.id, enabled=True))

    now_naive = datetime(2026, 12, 13, 12, 0, 0)
    now_aware = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)

    habr_item = FeedItem(
        source_id=sources[0].id,
        external_id="habr-1",
        title="Вышла новая открытая модель LLM",
        body_text="Подробный разбор архитектуры и бенчмарков модели.",
        original_url="https://habr.com/ru/articles/1/",
        author="author_habr",
        published_at=now_naive,
        raw_payload={"kind": "habr", "tags": ["ai", "llm"]},
        extracted_entities={"models": ["OpenLLM-3"]},
        content_hash="hash-habr-1",
        summary="Краткая выжимка статьи с Хабра.",
        importance_score=0.88,
        ai_metadata={"provider": "openrouter"},
        processing_status=ProcessingStatus.PROCESSED,
    )
    reddit_item = FeedItem(
        source_id=sources[1].id,
        external_id="reddit-1",
        title="OpenLLM-3 weights released on HuggingFace",
        body_text="Community benchmarks on consumer GPUs.",
        original_url="https://www.reddit.com/r/localllama/comments/1/",
        author="redditor",
        published_at=now_naive,
        raw_payload={"subreddit": "localllama"},
        extracted_entities={"models": ["OpenLLM-3"]},
        content_hash="hash-reddit-1",
        summary="Обсуждение релиза OpenLLM-3 на Reddit.",
        importance_score=0.81,
        ai_metadata={"provider": "openrouter"},
        processing_status=ProcessingStatus.PROCESSED,
    )
    yt_item = FeedItem(
        source_id=sources[2].id,
        external_id="yt-vid-1",
        title="OpenLLM-3 Deep Dive",
        body_text="Transcript of the video review.",
        original_url="https://www.youtube.com/watch?v=yt-vid-1",
        author="AI Explained",
        published_at=now_naive,
        raw_payload={"transcript": "Transcript of the video review."},
        extracted_entities={"models": ["OpenLLM-3"]},
        content_hash="hash-yt-1",
        summary="Разбор видео про OpenLLM-3.",
        importance_score=0.79,
        processing_status=ProcessingStatus.PROCESSED,
    )
    tg_item = FeedItem(
        source_id=sources[3].id,
        external_id="tg-42",
        title=None,
        body_text="Короткий пост в Telegram о новом релизе.",
        original_url="https://t.me/ai_newz/42",
        author=None,
        published_at=now_naive,
        raw_payload={"message_id": 42},
        content_hash="hash-tg-42",
        summary="Выжимка поста из Telegram.",
        importance_score=0.72,
        processing_status=ProcessingStatus.PROCESSED,
    )
    db.add_all([habr_item, reddit_item, yt_item, tg_item])
    db.flush()

    cluster = ContentCluster(
        title="Релиз OpenLLM-3",
        summary="Сводка по релизу OpenLLM-3 из нескольких источников.",
        importance_score=0.91,
        ai_metadata={"version": 1},
    )
    db.add(cluster)
    db.flush()
    db.add_all(
        [
            ClusterItem(cluster_id=cluster.id, feed_item_id=habr_item.id, is_primary=True),
            ClusterItem(cluster_id=cluster.id, feed_item_id=reddit_item.id, is_primary=False),
        ]
    )

    db.add_all(
        [
            SourceComment(
                feed_item_id=habr_item.id,
                external_id="c1",
                parent_external_id=None,
                reply_depth=0,
                author_label="dev1",
                body_text="Отличные результаты на локальных картах!",
                score=15,
                selection_bucket="top",
                published_at=now_aware,
            ),
            SourceComment(
                feed_item_id=habr_item.id,
                external_id="c2",
                parent_external_id="c1",
                reply_depth=1,
                author_label="dev2",
                body_text="Подтверждаю, квантование работает стабильно.",
                score=7,
                selection_bucket="latest",
                published_at=now_aware,
            ),
            SourceComment(
                feed_item_id=tg_item.id,
                external_id="tg-c1",
                body_text="Ждём поддержку в llama.cpp",
                score=4,
                selection_bucket="top",
                published_at=now_aware,
            ),
        ]
    )

    db.add_all(
        [
            CommunityOpinionSummary(
                target_kind="cluster",
                cluster_id=cluster.id,
                summary_text="Сообщество высоко оценивает скорость и открытые веса.",
                comment_count=12,
                input_fingerprint="a" * 64,
                model_name="deepseek-v4",
                generated_at=now_aware,
                updated_at=now_aware,
            ),
            CommunityOpinionSummary(
                target_kind="feed_item",
                feed_item_id=tg_item.id,
                summary_text="Подписчики ждут быстрой интеграции в локальные движки.",
                comment_count=4,
                input_fingerprint="b" * 64,
                model_name="deepseek-v4",
                generated_at=now_aware,
                updated_at=now_aware,
            ),
        ]
    )

    storage = LocalMediaStorage(storage_dir)
    image_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    storage_key = storage.save(image_bytes, extension="png")
    db.add(
        FeedItemImage(
            feed_item_id=habr_item.id,
            storage_key=storage_key,
            mime_type="image/png",
            size_bytes=len(image_bytes),
            width=120,
            height=80,
            position=0,
            is_primary=True,
            source_url="https://habr.com/img/1.png",
            sha256="c" * 64,
            caption="Архитектура модели OpenLLM-3",
        )
    )
    db.commit()
    return user, storage_key


def test_roundtrip_export_and_import_with_and_without_media(tmp_path: Path) -> None:
    src_factory = _create_sqlite_session_factory()
    src_storage_dir = tmp_path / "src_storage"
    snapshot_path = tmp_path / "demo_snapshot.json"
    cache_media_dir = tmp_path / "cache_media"

    with src_factory() as src_db:
        user, storage_key = _seed_rich_source_db(src_db, src_storage_dir)
        export_stats = export_demo_snapshot(
            src_db,
            user_id=user.id,
            snapshot_path=snapshot_path,
            media_dir=cache_media_dir,
            storage_dir=src_storage_dir,
        )

    assert export_stats.sources == 4
    assert export_stats.feed_items == 4
    assert export_stats.clusters == 1
    assert export_stats.comments == 3
    assert export_stats.community_opinions == 2
    assert export_stats.images == 1
    assert export_stats.media_files_copied == 1
    assert (cache_media_dir / storage_key).is_file()

    raw_doc = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert raw_doc["version"] == SNAPSHOT_VERSION

    # Импорт в чистую БД С локальными медиафайлами
    dst_factory = _create_sqlite_session_factory()
    dst_storage_dir = tmp_path / "dst_storage"
    with dst_factory() as dst_db:
        dst_user = User(email="demo@upivo.ru", password_hash="hashed")
        dst_db.add(dst_user)
        dst_db.flush()

        stats = import_demo_snapshot(
            dst_db,
            user=dst_user,
            snapshot_path=snapshot_path,
            media_dir=cache_media_dir,
            storage_dir=dst_storage_dir,
        )
        dst_db.commit()

        assert stats.format_version == SNAPSHOT_VERSION
        assert stats.sources_added == 4
        assert stats.feed_items_added == 4
        assert stats.clusters_added == 1
        assert stats.comments_added == 3
        assert stats.community_opinions_added == 2
        assert stats.images_added == 1
        assert stats.images_skipped_missing_media == 0
        assert (dst_storage_dir / storage_key).is_file()

        imported_sources = list(dst_db.scalars(select(Source)).all())
        assert {s.type for s in imported_sources} == {
            SourceType.HABR,
            SourceType.REDDIT,
            SourceType.YOUTUBE,
            SourceType.TELEGRAM,
        }
        user_links = list(
            dst_db.scalars(select(UserSource).where(UserSource.user_id == dst_user.id)).all()
        )
        assert len(user_links) == 4
        assert all(link.enabled for link in user_links)

        habr_imported = dst_db.scalar(select(FeedItem).where(FeedItem.external_id == "habr-1"))
        assert habr_imported is not None
        assert habr_imported.raw_payload == {"kind": "habr", "tags": ["ai", "llm"]}
        assert habr_imported.extracted_entities == {"models": ["OpenLLM-3"]}
        assert habr_imported.summary == "Краткая выжимка статьи с Хабра."
        assert habr_imported.importance_score == pytest.approx(0.88)

        cluster_links = list(dst_db.scalars(select(ClusterItem)).all())
        assert len(cluster_links) == 2
        assert sum(1 for link in cluster_links if link.is_primary) == 1

        opinions = list(dst_db.scalars(select(CommunityOpinionSummary)).all())
        assert {op.target_kind for op in opinions} == {"cluster", "feed_item"}

        imported_images = list(dst_db.scalars(select(FeedItemImage)).all())
        assert len(imported_images) == 1
        assert imported_images[0].caption == "Архитектура модели OpenLLM-3"

        # Повторный импорт должен быть полностью идемпотентным
        second_stats = import_demo_snapshot(
            dst_db,
            user=dst_user,
            snapshot_path=snapshot_path,
            media_dir=cache_media_dir,
            storage_dir=dst_storage_dir,
        )
        dst_db.commit()

        assert second_stats.sources_added == 0
        assert second_stats.feed_items_added == 0
        assert second_stats.clusters_added == 0
        assert second_stats.comments_added == 0
        assert second_stats.community_opinions_added == 0
        assert second_stats.images_added == 0
        assert len(dst_db.scalars(select(FeedItem)).all()) == 4
        assert len(dst_db.scalars(select(ContentCluster)).all()) == 1
        assert len(dst_db.scalars(select(SourceComment)).all()) == 3
        assert len(dst_db.scalars(select(CommunityOpinionSummary)).all()) == 2
        assert len(dst_db.scalars(select(FeedItemImage)).all()) == 1

    # Импорт в чистую БД БЕЗ локальных медиафайлов (например, из снимка репозитория)
    nomedia_factory = _create_sqlite_session_factory()
    nomedia_storage_dir = tmp_path / "nomedia_storage"
    with nomedia_factory() as nomedia_db:
        nomedia_user = User(email="demo@upivo.ru", password_hash="hashed")
        nomedia_db.add(nomedia_user)
        nomedia_db.flush()

        nomedia_stats = import_demo_snapshot(
            nomedia_db,
            user=nomedia_user,
            snapshot_path=snapshot_path,
            media_dir=None,
            storage_dir=nomedia_storage_dir,
        )
        nomedia_db.commit()

        assert nomedia_stats.feed_items_added == 4
        assert nomedia_stats.images_added == 0
        assert nomedia_stats.images_skipped_missing_media == 1
        assert len(nomedia_db.scalars(select(FeedItemImage)).all()) == 0


def test_import_legacy_v1_list_format_and_idempotency(tmp_path: Path) -> None:
    legacy_path = tmp_path / "legacy_demo_feed.json"
    legacy_path.write_text(
        json.dumps(
            [
                {
                    "external_id": "1119006",
                    "title": "Статья с Хабра",
                    "summary": None,
                    "body_text": "Длинный текст публикации " * 20,
                    "original_url": "https://habr.com/ru/articles/1119006/",
                    "author": "mnv",
                    "published_at": "2026-12-11T13:48:48",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    factory = _create_sqlite_session_factory()
    with factory() as db:
        user = User(email="demo@upivo.ru", password_hash="hashed")
        db.add(user)
        db.flush()

        first = import_demo_snapshot(db, user=user, snapshot_path=legacy_path)
        db.commit()
        assert first.format_version == 1
        assert first.sources_added == 1
        assert first.feed_items_added == 1

        item = db.scalar(select(FeedItem).where(FeedItem.external_id == "1119006"))
        assert item is not None
        assert item.summary is not None and item.summary.endswith("…")
        assert item.processing_status is ProcessingStatus.PROCESSED

        second = import_demo_snapshot(db, user=user, snapshot_path=legacy_path)
        db.commit()
        assert second.sources_added == 0
        assert second.feed_items_added == 0


def test_cli_parse_args_and_default_live_sources() -> None:
    default_args = parse_args([])
    assert default_args.live is False
    assert default_args.export_repo is False
    assert default_args.input is None
    assert default_args.limit == 5

    live_args = parse_args(["--live", "--limit", "3", "--export-repo"])
    assert live_args.live is True
    assert live_args.limit == 3
    assert live_args.export_repo is True

    input_args = parse_args(["--input", "custom.json"])
    assert input_args.input == Path("custom.json")

    with pytest.raises(SystemExit):
        parse_args(["--limit", "0"])
    with pytest.raises(SystemExit):
        parse_args(["--live", "--input", "custom.json"])
    with pytest.raises(SystemExit):
        parse_args(["--export-repo", "--input", "custom.json"])

    factory = _create_sqlite_session_factory()
    with factory() as db:
        user = User(email="demo@upivo.ru", password_hash="hashed")
        db.add(user)
        db.flush()

        # Добавим пользовательский источник заранее — он должен сохраниться
        extra_reddit = Source(
            type=SourceType.REDDIT,
            name="r/machinelearning",
            canonical_url="https://www.reddit.com/r/machinelearning/",
            external_id="machinelearning",
        )
        db.add(extra_reddit)
        db.flush()
        db.add(UserSource(user_id=user.id, source_id=extra_reddit.id, enabled=True))
        db.flush()

        added = ensure_default_live_sources(db, user)
        db.commit()

        # Reddit уже подключён, поэтому добавляются только 3 недостающих типа
        assert {src.type for src in added} == {
            SourceType.HABR,
            SourceType.YOUTUBE,
            SourceType.TELEGRAM,
        }
        all_sources = list(
            db.scalars(
                select(Source)
                .join(UserSource, UserSource.source_id == Source.id)
                .where(UserSource.user_id == user.id, UserSource.enabled.is_(True))
            ).all()
        )
        by_type = {src.type: src for src in all_sources}
        assert set(by_type.keys()) == {
            SourceType.HABR,
            SourceType.REDDIT,
            SourceType.YOUTUBE,
            SourceType.TELEGRAM,
        }
        assert by_type[SourceType.REDDIT].external_id == "machinelearning"
        assert by_type[SourceType.HABR].external_id == "habr:articles"
        assert by_type[SourceType.YOUTUBE].external_id == "UCsBjURrPoezykLs9EqgamOA"
        assert (
            by_type[SourceType.YOUTUBE].canonical_url
            == "https://www.youtube.com/channel/UCsBjURrPoezykLs9EqgamOA"
        )
        assert by_type[SourceType.TELEGRAM].external_id is None

        # Повторный вызов ничего не дублирует
        added_again = ensure_default_live_sources(db, user)
        assert added_again == []


def test_legacy_habr_all_and_existing_youtube_canonical_source(tmp_path: Path) -> None:
    factory = _create_sqlite_session_factory()
    with factory() as db:
        user = User(email="demo@upivo.ru", password_hash="hashed")
        db.add(user)
        db.flush()

        # Устаревший Habr-источник из старого seed_demo_feed.py (несовместим с sync_source)
        legacy_habr = Source(
            type=SourceType.HABR,
            name="Habr",
            canonical_url="https://habr.com/ru/all/",
            external_id="habr_all",
        )
        # Уже существующий в БД канонический YouTube-канал (например, от другого пользователя)
        existing_yt = Source(
            type=SourceType.YOUTUBE,
            name="Fireship",
            canonical_url="https://www.youtube.com/channel/UCsBjURrPoezykLs9EqgamOA",
            external_id="UCsBjURrPoezykLs9EqgamOA",
        )
        db.add_all([legacy_habr, existing_yt])
        db.flush()
        db.add(UserSource(user_id=user.id, source_id=legacy_habr.id, enabled=True))
        db.flush()

        ensure_default_live_sources(db, user)
        db.commit()

        habr_sources = list(
            db.scalars(
                select(Source)
                .join(UserSource, UserSource.source_id == Source.id)
                .where(
                    UserSource.user_id == user.id,
                    UserSource.enabled.is_(True),
                    Source.type == SourceType.HABR,
                )
            ).all()
        )
        assert any(
            s.canonical_url == HabrClient.RSS_URL and s.external_id == "habr:articles"
            for s in habr_sources
        )

        # Канонический YouTube-источник переиспользован без дублирования строки в sources
        all_yt = list(db.scalars(select(Source).where(Source.type == SourceType.YOUTUBE)).all())
        assert len(all_yt) == 1
        assert all_yt[0].id == existing_yt.id

    # _import_legacy_v1 также должен привязывать статьи к совместимому Habr-источнику, а не habr_all
    legacy_path = tmp_path / "v1.json"
    legacy_path.write_text(
        json.dumps(
            [
                {
                    "external_id": "999",
                    "title": "Habr v1 item",
                    "summary": "Summary",
                    "body_text": "Body",
                    "original_url": "https://habr.com/ru/articles/999/",
                }
            ]
        ),
        encoding="utf-8",
    )
    v1_factory = _create_sqlite_session_factory()
    with v1_factory() as db:
        user = User(email="demo@upivo.ru", password_hash="hashed")
        db.add(user)
        db.flush()
        legacy_habr = Source(
            type=SourceType.HABR,
            name="Habr",
            canonical_url="https://habr.com/ru/all/",
            external_id="habr_all",
        )
        db.add(legacy_habr)
        db.flush()

        stats = import_demo_snapshot(db, user=user, snapshot_path=legacy_path)
        db.commit()

        assert stats.sources_added == 1
        assert stats.feed_items_added == 1
        item = db.scalar(select(FeedItem).where(FeedItem.external_id == "999"))
        assert item is not None
        item_source = db.get(Source, item.source_id)
        assert item_source is not None
        assert item_source.canonical_url == HabrClient.RSS_URL
        assert item_source.external_id == "habr:articles"


def test_image_duplicate_skips_before_copy_and_invalid_storage_keys_rejected(
    tmp_path: Path,
) -> None:
    key_existing = "a" * 32 + ".png"
    key_dup_sha = "b" * 32 + ".png"
    key_newline = "c" * 32 + ".png\n"
    key_traversal = "../evil.png"

    media_dir = tmp_path / "cache_media"
    media_dir.mkdir()
    (media_dir / key_dup_sha).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x01" * 16)

    storage_dir = tmp_path / "storage"
    snapshot_path = tmp_path / "snap.json"
    snapshot_path.write_text(
        json.dumps(
            {
                "version": SNAPSHOT_VERSION,
                "sources": [
                    {
                        "key": "habr:habr:articles",
                        "type": "habr",
                        "name": "Habr",
                        "canonical_url": HabrClient.RSS_URL,
                        "external_id": "habr:articles",
                    }
                ],
                "feed_items": [
                    {
                        "source_key": "habr:habr:articles",
                        "external_id": "item-1",
                        "title": "Post",
                        "body_text": "Body",
                        "original_url": "https://habr.com/ru/articles/1/",
                        "processing_status": "processed",
                    }
                ],
                "clusters": [],
                "comments": [],
                "community_opinions": [],
                "images": [
                    {
                        "source_key": "habr:habr:articles",
                        "feed_item_external_id": "item-1",
                        "storage_key": key_existing,
                        "mime_type": "image/png",
                        "size_bytes": 24,
                        "position": 0,
                        "is_primary": True,
                        "sha256": "1" * 64,
                    },
                    {
                        "source_key": "habr:habr:articles",
                        "feed_item_external_id": "item-1",
                        "storage_key": key_dup_sha,
                        "mime_type": "image/png",
                        "size_bytes": 24,
                        "position": 1,
                        "is_primary": False,
                        "sha256": "1" * 64,
                    },
                    {
                        "source_key": "habr:habr:articles",
                        "feed_item_external_id": "item-1",
                        "storage_key": key_newline,
                        "mime_type": "image/png",
                        "size_bytes": 24,
                        "position": 2,
                        "is_primary": False,
                        "sha256": "2" * 64,
                    },
                    {
                        "source_key": "habr:habr:articles",
                        "feed_item_external_id": "item-1",
                        "storage_key": key_traversal,
                        "mime_type": "image/png",
                        "size_bytes": 24,
                        "position": 3,
                        "is_primary": False,
                        "sha256": "3" * 64,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    factory = _create_sqlite_session_factory()
    with factory() as db:
        user = User(email="demo@upivo.ru", password_hash="hashed")
        db.add(user)
        db.flush()
        src = Source(
            type=SourceType.HABR,
            name="Habr",
            canonical_url=HabrClient.RSS_URL,
            external_id="habr:articles",
        )
        db.add(src)
        db.flush()
        item = FeedItem(
            source_id=src.id,
            external_id="item-1",
            title="Post",
            body_text="Body",
            original_url="https://habr.com/ru/articles/1/",
            processing_status=ProcessingStatus.PROCESSED,
        )
        db.add(item)
        db.flush()
        # Уже импортированная строка изображения (даже без файла на диске)
        db.add(
            FeedItemImage(
                feed_item_id=item.id,
                storage_key=key_existing,
                mime_type="image/png",
                size_bytes=24,
                position=0,
                is_primary=True,
                sha256="1" * 64,
            )
        )
        db.commit()

        stats = import_demo_snapshot(
            db,
            user=user,
            snapshot_path=snapshot_path,
            media_dir=media_dir,
            storage_dir=storage_dir,
        )
        db.commit()

        # key_existing и key_dup_sha пропущены как дубли ДО копирования (не считаются missing);
        # key_newline и key_traversal отклонены как некорректные ключи.
        assert stats.images_added == 0
        assert stats.images_skipped_missing_media == 2
        assert not (storage_dir / key_dup_sha).exists()
        assert len(db.scalars(select(FeedItemImage)).all()) == 1


def test_import_v2_snapshot_without_image_caption_key_is_backwards_compatible(
    tmp_path: Path,
) -> None:
    storage_key = "d" * 32 + ".png"
    media_dir = tmp_path / "cache_media"
    media_dir.mkdir()
    (media_dir / storage_key).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x02" * 16)

    storage_dir = tmp_path / "storage"
    snapshot_path = tmp_path / "snap_no_caption.json"
    snapshot_path.write_text(
        json.dumps(
            {
                "version": SNAPSHOT_VERSION,
                "sources": [
                    {
                        "key": "habr:habr:articles",
                        "type": "habr",
                        "name": "Habr",
                        "canonical_url": HabrClient.RSS_URL,
                        "external_id": "habr:articles",
                    }
                ],
                "feed_items": [
                    {
                        "source_key": "habr:habr:articles",
                        "external_id": "item-no-cap",
                        "title": "Post",
                        "body_text": "Body",
                        "original_url": "https://habr.com/ru/articles/2/",
                        "processing_status": "processed",
                    }
                ],
                "clusters": [],
                "comments": [],
                "community_opinions": [],
                "images": [
                    {
                        "source_key": "habr:habr:articles",
                        "feed_item_external_id": "item-no-cap",
                        "storage_key": storage_key,
                        "mime_type": "image/png",
                        "size_bytes": 24,
                        "position": 0,
                        "is_primary": True,
                        "sha256": "9" * 64,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    factory = _create_sqlite_session_factory()
    with factory() as db:
        user = User(email="demo@upivo.ru", password_hash="hashed")
        db.add(user)
        db.flush()
        stats = import_demo_snapshot(
            db,
            user=user,
            snapshot_path=snapshot_path,
            media_dir=media_dir,
            storage_dir=storage_dir,
        )
        db.commit()
        assert stats.images_added == 1
        img = db.scalar(select(FeedItemImage).where(FeedItemImage.storage_key == storage_key))
        assert img is not None
        assert img.caption is None
