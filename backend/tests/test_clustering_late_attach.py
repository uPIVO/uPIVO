"""Тесты сохранения ИИ-результатов при позднем добавлении дублей в кластеры."""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.ai.repository import ContentUnitAnalysisRepository
from app.clustering.persist import _migrate_user_item_scores_to_cluster, cluster_feed
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus
from app.models.feed_item import FeedItem
from app.models.user_item_score import UserItemScore


@pytest.fixture
def sqlite_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys = ON"))
        conn.execute(
            text(
                "CREATE TABLE users ("
                "  id INTEGER PRIMARY KEY"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE sources ("
                "  id INTEGER PRIMARY KEY"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE feed_items ("
                "  id INTEGER PRIMARY KEY,"
                "  source_id INTEGER NOT NULL REFERENCES sources(id),"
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
                "  id INTEGER PRIMARY KEY,"
                "  cluster_id INTEGER NOT NULL REFERENCES content_clusters(id),"
                "  feed_item_id INTEGER NOT NULL REFERENCES feed_items(id),"
                "  is_primary BOOLEAN NOT NULL DEFAULT 0,"
                "  UNIQUE(cluster_id, feed_item_id),"
                "  UNIQUE(feed_item_id)"
                ")"
            )
        )
        conn.execute(
            text(
                "CREATE UNIQUE INDEX uq_cluster_items_primary_per_cluster "
                "ON cluster_items(cluster_id) WHERE is_primary = 1"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE user_item_scores ("
                "  id INTEGER PRIMARY KEY,"
                "  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
                "  feed_item_id INTEGER REFERENCES feed_items(id) ON DELETE CASCADE,"
                "  cluster_id INTEGER REFERENCES content_clusters(id) ON DELETE CASCADE,"
                "  relevance_score REAL,"
                "  rank_score REAL,"
                "  reason TEXT,"
                "  calculated_at DATETIME DEFAULT CURRENT_TIMESTAMP,"
                "  analysis_metadata TEXT,"
                "  CHECK ((feed_item_id IS NOT NULL AND cluster_id IS NULL) OR "
                "         (feed_item_id IS NULL AND cluster_id IS NOT NULL)),"
                "  UNIQUE(user_id, feed_item_id),"
                "  UNIQUE(user_id, cluster_id)"
                ")"
            )
        )
        conn.execute(text("INSERT INTO users (id) VALUES (1), (2)"))
        conn.execute(text("INSERT INTO sources (id) VALUES (10), (20), (30)"))

    with Session(engine) as session:
        yield session


def _make_item(
    *,
    item_id: int,
    source_id: int,
    title: str,
    body_text: str,
    content_hash: str,
    status: ProcessingStatus,
    summary: str | None = None,
    importance_score: float | None = None,
    ai_metadata: dict | None = None,
) -> FeedItem:
    return FeedItem(
        id=item_id,
        source_id=source_id,
        external_id=f"ext-{item_id}",
        title=title,
        body_text=body_text,
        original_url=f"https://example.com/{item_id}",
        published_at=datetime(2026, 12, 22, 12, 0, 0),
        content_hash=content_hash,
        processing_status=status,
        summary=summary,
        importance_score=importance_score,
        ai_metadata=ai_metadata,
    )


def test_late_attach_to_summarized_cluster_preserves_summary_and_scores(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalidated: list[tuple[str, int]] = []
    monkeypatch.setattr(
        ContentUnitAnalysisRepository,
        "invalidate_target",
        lambda self, session, *, kind, unit_id: invalidated.append((kind, unit_id)),
    )

    item_a = _make_item(
        item_id=1,
        source_id=10,
        title="Релиз Python 3.14",
        body_text="Вышла новая версия языка Python с ускоренным интерпретатором.",
        content_hash="hash-py314",
        status=ProcessingStatus.PROCESSED,
    )
    item_b = _make_item(
        item_id=2,
        source_id=20,
        title="Релиз Python 3.14",
        body_text="Вышла новая версия языка Python с ускоренным интерпретатором.",
        content_hash="hash-py314",
        status=ProcessingStatus.PROCESSED,
    )
    item_late = _make_item(
        item_id=3,
        source_id=30,
        title="Обновлённый заголовок дубликата Python 3.14",
        body_text=(
            "Вышла новая версия языка Python с ускоренным интерпретатором "
            "и расширенным описанием деталей релиза для позднего источника."
        ),
        content_hash="hash-py314",
        status=ProcessingStatus.NORMALIZED,
    )
    cluster = ContentCluster(
        id=100,
        title="Готовый заголовок кластера",
        summary="Готовое саммари кластера.",
        importance_score=0.82,
        ai_metadata={"summary_lineage_fingerprint": "fp-cluster-100"},
    )
    score = UserItemScore(
        id=501,
        user_id=1,
        cluster_id=100,
        feed_item_id=None,
        relevance_score=0.91,
        rank_score=0.88,
    )
    sqlite_session.add_all([item_a, item_b, item_late, cluster])
    sqlite_session.flush()
    sqlite_session.add_all(
        [
            ClusterItem(cluster_id=100, feed_item_id=1, is_primary=True),
            ClusterItem(cluster_id=100, feed_item_id=2, is_primary=False),
            score,
        ]
    )
    sqlite_session.commit()

    cluster_feed(sqlite_session, write=True)
    sqlite_session.commit()

    refreshed_cluster = sqlite_session.get(ContentCluster, 100)
    assert refreshed_cluster is not None
    assert refreshed_cluster.title == "Готовый заголовок кластера"
    assert refreshed_cluster.summary == "Готовое саммари кластера."
    assert refreshed_cluster.importance_score == pytest.approx(0.82)
    assert refreshed_cluster.ai_metadata == {"summary_lineage_fingerprint": "fp-cluster-100"}

    links = sqlite_session.scalars(
        select(ClusterItem)
        .where(ClusterItem.cluster_id == 100)
        .order_by(ClusterItem.feed_item_id)
    ).all()
    assert [(link.feed_item_id, link.is_primary) for link in links] == [
        (1, True),
        (2, False),
        (3, False),
    ]

    refreshed_late = sqlite_session.get(FeedItem, 3)
    assert refreshed_late is not None
    assert refreshed_late.processing_status == ProcessingStatus.PROCESSED

    refreshed_score = sqlite_session.get(UserItemScore, 501)
    assert refreshed_score is not None
    assert refreshed_score.cluster_id == 100
    assert refreshed_score.relevance_score == pytest.approx(0.91)
    assert invalidated == []


def test_late_duplicate_of_processed_singleton_promotes_and_migrates_scores(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalidated: list[tuple[str, int]] = []
    monkeypatch.setattr(
        ContentUnitAnalysisRepository,
        "invalidate_target",
        lambda self, session, *, kind, unit_id: invalidated.append((kind, unit_id)),
    )

    standalone = _make_item(
        item_id=1,
        source_id=10,
        title="Готовый заголовок новости",
        body_text="Короткий текст уже обработанной публикации.",
        content_hash="hash-story-1",
        status=ProcessingStatus.PROCESSED,
        summary="Готовое саммари одиночной новости.",
        importance_score=0.77,
        ai_metadata={"summary_lineage_fingerprint": "fp-singleton-1"},
    )
    late_dup = _make_item(
        item_id=2,
        source_id=20,
        title="Поздний дубликат с более длинным текстом",
        body_text=(
            "Значительно более длинный текст позднего дубликата той же самой новости, "
            "который не должен затереть готовое саммари первой публикации."
        ),
        content_hash="hash-story-1",
        status=ProcessingStatus.NORMALIZED,
    )
    score_u1 = UserItemScore(
        id=601,
        user_id=1,
        feed_item_id=1,
        cluster_id=None,
        relevance_score=0.95,
        rank_score=0.89,
    )
    score_u2 = UserItemScore(
        id=602,
        user_id=2,
        feed_item_id=1,
        cluster_id=None,
        relevance_score=0.42,
        rank_score=0.51,
    )
    sqlite_session.add_all([standalone, late_dup])
    sqlite_session.flush()
    sqlite_session.add_all([score_u1, score_u2])
    sqlite_session.commit()

    views, unclustered = cluster_feed(sqlite_session, write=True)
    sqlite_session.commit()

    assert unclustered == 0
    assert len(views) == 1
    cluster_id = views[0].cluster_id
    assert cluster_id is not None

    cluster = sqlite_session.get(ContentCluster, cluster_id)
    assert cluster is not None
    assert cluster.title == "Готовый заголовок новости"
    assert cluster.summary == "Готовое саммари одиночной новости."
    assert cluster.importance_score == pytest.approx(0.77)
    assert cluster.ai_metadata == {"summary_lineage_fingerprint": "fp-singleton-1"}

    links = sqlite_session.scalars(
        select(ClusterItem)
        .where(ClusterItem.cluster_id == cluster_id)
        .order_by(ClusterItem.feed_item_id)
    ).all()
    assert [(link.feed_item_id, link.is_primary) for link in links] == [
        (1, True),
        (2, False),
    ]

    refreshed_late = sqlite_session.get(FeedItem, 2)
    assert refreshed_late is not None
    assert refreshed_late.processing_status == ProcessingStatus.PROCESSED

    migrated = sqlite_session.scalars(
        select(UserItemScore).order_by(UserItemScore.user_id)
    ).all()
    assert [(row.user_id, row.feed_item_id, row.cluster_id) for row in migrated] == [
        (1, None, cluster_id),
        (2, None, cluster_id),
    ]
    assert invalidated == []


def test_migrate_user_item_scores_skips_unique_conflict(sqlite_session: Session) -> None:
    item = _make_item(
        item_id=1,
        source_id=10,
        title="Новость",
        body_text="Текст",
        content_hash="hash-conflict",
        status=ProcessingStatus.PROCESSED,
    )
    cluster = ContentCluster(id=200, title="Кластер", summary="Саммари")
    sqlite_session.add_all([item, cluster])
    sqlite_session.flush()
    sqlite_session.add_all(
        [
            UserItemScore(id=701, user_id=1, cluster_id=200, feed_item_id=None, rank_score=0.9),
            UserItemScore(id=702, user_id=1, feed_item_id=1, cluster_id=None, rank_score=0.5),
            UserItemScore(id=703, user_id=2, feed_item_id=1, cluster_id=None, rank_score=0.7),
        ]
    )
    sqlite_session.commit()

    _migrate_user_item_scores_to_cluster(sqlite_session, feed_item_id=1, cluster_id=200)
    sqlite_session.commit()

    rows = sqlite_session.scalars(
        select(UserItemScore).order_by(UserItemScore.user_id)
    ).all()
    assert [(r.user_id, r.feed_item_id, r.cluster_id, r.rank_score) for r in rows] == [
        (1, None, 200, 0.9),
        (2, None, 200, 0.7),
    ]


def test_unprocessed_pair_creates_normal_unsummarized_cluster(sqlite_session: Session) -> None:
    item_a = _make_item(
        item_id=1,
        source_id=10,
        title="Необработанная новость",
        body_text="Первая публикация до этапа ИИ-анализа.",
        content_hash="hash-raw-1",
        status=ProcessingStatus.NORMALIZED,
    )
    item_b = _make_item(
        item_id=2,
        source_id=20,
        title="Необработанная новость",
        body_text="Вторая публикация до этапа ИИ-анализа.",
        content_hash="hash-raw-1",
        status=ProcessingStatus.NORMALIZED,
    )
    sqlite_session.add_all([item_a, item_b])
    sqlite_session.commit()

    views, unclustered = cluster_feed(sqlite_session, write=True)
    sqlite_session.commit()

    assert unclustered == 0
    assert len(views) == 1
    cluster_id = views[0].cluster_id
    assert cluster_id is not None

    cluster = sqlite_session.get(ContentCluster, cluster_id)
    assert cluster is not None
    assert cluster.summary is None
    assert cluster.importance_score is None
    assert cluster.ai_metadata is None

    for item_id in (1, 2):
        item = sqlite_session.get(FeedItem, item_id)
        assert item is not None
        assert item.processing_status == ProcessingStatus.NORMALIZED


def test_cluster_feed_protects_processing_cluster_and_defers_late_duplicate(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalidated: list[tuple[str, int]] = []
    monkeypatch.setattr(
        ContentUnitAnalysisRepository,
        "invalidate_target",
        lambda self, session, *, kind, unit_id: invalidated.append((kind, unit_id)),
    )

    item_a = _make_item(
        item_id=1,
        source_id=10,
        title="Срочная новость о Python",
        body_text="Вышло крупное обновление рантайма Python.",
        content_hash="hash-inflight-1",
        status=ProcessingStatus.PROCESSING,
    )
    item_b = _make_item(
        item_id=2,
        source_id=20,
        title="Срочная новость о Python",
        body_text="Вышло крупное обновление рантайма Python.",
        content_hash="hash-inflight-1",
        status=ProcessingStatus.PROCESSING,
    )
    item_late = _make_item(
        item_id=3,
        source_id=30,
        title="Более длинный заголовок дубликата",
        body_text="Вышло крупное обновление рантайма Python с дополнительными деталями.",
        content_hash="hash-inflight-1",
        status=ProcessingStatus.NORMALIZED,
    )
    cluster = ContentCluster(id=300, title="Срочная новость о Python", summary=None)
    sqlite_session.add_all([item_a, item_b, item_late, cluster])
    sqlite_session.flush()
    sqlite_session.add_all(
        [
            ClusterItem(cluster_id=300, feed_item_id=1, is_primary=True),
            ClusterItem(cluster_id=300, feed_item_id=2, is_primary=False),
        ]
    )
    sqlite_session.commit()

    cluster_feed(sqlite_session, write=True)
    sqlite_session.commit()

    refreshed = sqlite_session.get(ContentCluster, 300)
    assert refreshed is not None
    assert refreshed.title == "Срочная новость о Python"
    assert invalidated == []

    links = sqlite_session.scalars(
        select(ClusterItem)
        .where(ClusterItem.cluster_id == 300)
        .order_by(ClusterItem.feed_item_id)
    ).all()
    assert [(link.feed_item_id, link.is_primary) for link in links] == [(1, True), (2, False)]

    late_row = sqlite_session.get(FeedItem, 3)
    assert late_row is not None
    assert late_row.processing_status is ProcessingStatus.PENDING

    # Когда воркер завершает кластер, отложенный дубликат прикрепляется без новой карточки.
    refreshed.summary = "Готовое саммари кластера."
    sqlite_session.get(FeedItem, 1).processing_status = ProcessingStatus.PROCESSED  # type: ignore[union-attr]
    sqlite_session.get(FeedItem, 2).processing_status = ProcessingStatus.PROCESSED  # type: ignore[union-attr]
    late_row.processing_status = ProcessingStatus.NORMALIZED
    sqlite_session.commit()

    cluster_feed(sqlite_session, write=True)
    sqlite_session.commit()

    links_after = sqlite_session.scalars(
        select(ClusterItem)
        .where(ClusterItem.cluster_id == 300)
        .order_by(ClusterItem.feed_item_id)
    ).all()
    assert [(link.feed_item_id, link.is_primary) for link in links_after] == [
        (1, True),
        (2, False),
        (3, False),
    ]
    assert sqlite_session.get(FeedItem, 3).processing_status is ProcessingStatus.PROCESSED  # type: ignore[union-attr]


def test_cluster_feed_protects_deferred_overflow_cluster_from_deletion(
    sqlite_session: Session,
) -> None:
    item_a = _make_item(
        item_id=1,
        source_id=10,
        title="Отложенная новость",
        body_text="Текст новости сверх квоты.",
        content_hash="hash-overflow-1",
        status=ProcessingStatus.PENDING,
    )
    item_b = _make_item(
        item_id=2,
        source_id=20,
        title="Отложенная новость",
        body_text="Текст новости сверх квоты.",
        content_hash="hash-overflow-1",
        status=ProcessingStatus.PENDING,
    )
    cluster = ContentCluster(id=400, title="Отложенная новость", summary=None)
    sqlite_session.add_all([item_a, item_b, cluster])
    sqlite_session.flush()
    sqlite_session.add_all(
        [
            ClusterItem(cluster_id=400, feed_item_id=1, is_primary=True),
            ClusterItem(cluster_id=400, feed_item_id=2, is_primary=False),
        ]
    )
    sqlite_session.commit()

    cluster_feed(sqlite_session, write=True, protected_cluster_ids={400})
    sqlite_session.commit()

    assert sqlite_session.get(ContentCluster, 400) is not None
    links = sqlite_session.scalars(
        select(ClusterItem)
        .where(ClusterItem.cluster_id == 400)
        .order_by(ClusterItem.feed_item_id)
    ).all()
    assert [(link.feed_item_id, link.is_primary) for link in links] == [(1, True), (2, False)]
