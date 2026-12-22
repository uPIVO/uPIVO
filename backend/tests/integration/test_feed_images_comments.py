import asyncio
import io
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.ai.dto import CommunityOpinionInput, CommunityOpinionResult
from app.api.security import require_query_user
from app.connectors.base import RawComment, RawImageCandidate
from app.core.config import get_settings
from app.db.session import get_db
from app.main import app
from app.models.community_opinion import CommunityOpinionSummary
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus, SourceType
from app.models.feed_item import FeedItem
from app.models.feed_item_image import FeedItemImage
from app.models.source import Source
from app.models.source_comment import SourceComment
from app.models.user import User
from app.models.user_source import UserSource
from app.services.comments import upsert_item_comments
from app.services.community_opinion import CommunityOpinionService
from app.services.feed import FeedService
from app.services.media import ingest_item_images
from app.storage.local import LocalMediaStorage


def _make_png(color: str = "green") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (20, 10), color=color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def db_session():
    from sqlalchemy.exc import OperationalError

    settings = get_settings()
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        connection = engine.connect()
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL недоступен для интеграционного теста")
    transaction = connection.begin()
    session_local = sessionmaker(bind=connection)
    session = session_local()
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


def test_feed_service_hydrates_images_opinion_and_comments(
    db_session: Session, tmp_path: Path, monkeypatch
):
    # 1. Создаём пользователя и источник
    user = User(email="img-test@example.com", password_hash="hash")
    db_session.add(user)
    source = Source(
        type=SourceType.HABR,
        name="Habr Test",
        canonical_url="https://habr.com/ru/rss/articles/test-img",
        external_id="habr-img-test",
    )
    db_session.add(source)
    db_session.flush()
    db_session.add(UserSource(user_id=user.id, source_id=source.id, enabled=True))

    now = datetime.now(UTC)
    item_with_media = FeedItem(
        source_id=source.id,
        external_id="ext-1",
        title="Новость с картинками и комментариями",
        body_text="Полный текст новости для проверки.",
        original_url="https://habr.com/ru/articles/1/",
        published_at=now.replace(tzinfo=None),
        summary="Краткая AI-выжимка новости с картинками.",
        processing_status=ProcessingStatus.PROCESSED,
    )
    item_plain = FeedItem(
        source_id=source.id,
        external_id="ext-2",
        title="Новость без картинок",
        body_text="Просто текст.",
        original_url="https://habr.com/ru/articles/2/",
        published_at=now.replace(tzinfo=None),
        summary="Краткая AI-выжимка новости без картинок.",
        processing_status=ProcessingStatus.PROCESSED,
    )
    db_session.add_all([item_with_media, item_plain])
    db_session.flush()

    storage = LocalMediaStorage(tmp_path)
    png1 = _make_png("red")
    png2 = _make_png("blue")
    key1 = storage.save(png1, extension="png")
    key2 = storage.save(png2, extension="png")

    db_session.add_all(
        [
            FeedItemImage(
                feed_item_id=item_with_media.id,
                storage_key=key1,
                mime_type="image/png",
                size_bytes=len(png1),
                width=20,
                height=10,
                position=0,
                is_primary=True,
                sha256="a" * 64,
            ),
            FeedItemImage(
                feed_item_id=item_with_media.id,
                storage_key=key2,
                mime_type="image/png",
                size_bytes=len(png2),
                width=20,
                height=10,
                position=1,
                is_primary=False,
                sha256="b" * 64,
            ),
        ]
    )

    db_session.add_all(
        [
            SourceComment(
                feed_item_id=item_with_media.id,
                external_id="c1",
                author_label="alice",
                body_text="Первый содержательный комментарий с высоким рейтингом.",
                score=50,
                selection_bucket="top",
                published_at=now,
            ),
            SourceComment(
                feed_item_id=item_with_media.id,
                external_id="c2",
                author_label="bob",
                body_text="Свежий комментарий из recent-выборки.",
                score=1,
                selection_bucket="recent",
                published_at=now,
            ),
        ]
    )

    db_session.add(
        CommunityOpinionSummary(
            target_kind="feed_item",
            feed_item_id=item_with_media.id,
            summary_text="Читатели положительно оценили новость.",
            comment_count=3,
            input_fingerprint="f" * 64,
            model_name="test-model",
            generated_at=now,
            updated_at=now,
        )
    )
    db_session.flush()

    svc = FeedService(db_session)

    # Проверка списка ленты (preview_image: 1 для новости с медиа, None для новости без медиа)
    feed = svc.get_user_feed(user.id)
    by_id = {card.id: card for card in feed.items}
    assert by_id[item_with_media.id].preview_image is not None
    assert by_id[item_with_media.id].preview_image.url == f"/media/{key1}"
    assert by_id[item_plain.id].preview_image is None

    # Проверка детальной карточки
    detail = svc.get_feed_item_detail(user.id, item_with_media.id)
    assert detail is not None
    assert len(detail.images) == 2
    assert detail.images[0].is_primary is True
    assert detail.community_opinion is not None
    assert detail.community_opinion.summary == "Читатели положительно оценили новость."
    assert [c.external_id for c in detail.comments] == ["c1", "c2"]

    detail_plain = svc.get_feed_item_detail(user.id, item_plain.id)
    assert detail_plain is not None
    assert detail_plain.images == []
    assert detail_plain.community_opinion is None
    assert detail_plain.comments == []

    # Проверка кластера с дедупликацией изображений по sha256 и кластерным мнением
    cluster = ContentCluster(title="Общий инфоповод", summary="Сводка кластера")
    db_session.add(cluster)
    db_session.flush()
    db_session.add_all(
        [
            ClusterItem(cluster_id=cluster.id, feed_item_id=item_with_media.id, is_primary=True),
            ClusterItem(cluster_id=cluster.id, feed_item_id=item_plain.id, is_primary=False),
            FeedItemImage(
                feed_item_id=item_plain.id,
                storage_key=storage.save(png1, extension="png"),
                mime_type="image/png",
                size_bytes=len(png1),
                position=0,
                is_primary=True,
                sha256="a" * 64,  # дубликат по sha256
            ),
            CommunityOpinionSummary(
                target_kind="cluster",
                cluster_id=cluster.id,
                summary_text="Общее мнение по всему кластеру.",
                comment_count=5,
                input_fingerprint="c" * 64,
                model_name="test-model",
                generated_at=now,
                updated_at=now,
            ),
        ]
    )
    db_session.flush()

    cluster_detail = svc.get_feed_item_detail(user.id, item_with_media.id)
    assert cluster_detail is not None
    assert cluster_detail.is_cluster is True
    assert len(cluster_detail.images) == 2  # дубликат sha256 отфильтрован
    assert cluster_detail.community_opinion is not None
    assert cluster_detail.community_opinion.summary == "Общее мнение по всему кластеру."

    # Проверка публичной выдачи /media/{storage_key} через FastAPI TestClient
    monkeypatch.setattr("app.api.media.get_media_storage", lambda: storage)
    client = TestClient(app)
    resp = client.get(f"/media/{key1}")
    assert resp.status_code == 200
    assert resp.content == png1
    assert "immutable" in resp.headers["cache-control"]
    assert resp.headers["x-content-type-options"] == "nosniff"


class _FakeLLMAdapter:
    """Бесплатная заглушка LLM для сквозного теста пайплайна."""

    def __init__(self) -> None:
        self.calls: list[CommunityOpinionInput] = []

    def community_opinion_fingerprint_for(self, value: CommunityOpinionInput) -> str:
        import hashlib

        raw = f"{value.target_kind}:{value.target_id}:{len(value.comments)}"
        return hashlib.sha256(raw.encode()).hexdigest()

    async def summarize_community_opinion(
        self, value: CommunityOpinionInput
    ) -> CommunityOpinionResult:
        self.calls.append(value)
        return CommunityOpinionResult(
            summary=f"Сводка мнений по {len(value.comments)} комментариям.",
            fingerprint=self.community_opinion_fingerprint_for(value),
            provider="fake",
            model="fake-flash",
        )


def test_full_pipeline_ingest_opinion_and_http_routes(
    db_session: Session, tmp_path: Path, monkeypatch
):
    """Сквозной бесплатный тест: ingest_item_images + upsert_item_comments +
    CommunityOpinionService (с фейк-LLM) + реальные HTTP-маршруты FastAPI."""
    user = User(email="e2e-pipe@example.com", password_hash="hash")
    db_session.add(user)
    source = Source(
        type=SourceType.YOUTUBE,
        name="Fireship Test",
        canonical_url="https://www.youtube.com/channel/UCtest_e2e",
        external_id="UCtest_e2e",
    )
    db_session.add(source)
    db_session.flush()
    db_session.add(UserSource(user_id=user.id, source_id=source.id, enabled=True))

    now = datetime.now(UTC)
    item = FeedItem(
        source_id=source.id,
        external_id="vid-e2e-1",
        title="Сквозная проверка пайплайна",
        body_text="Описание тестового видео.",
        original_url="https://www.youtube.com/watch?v=vid-e2e-1",
        published_at=now.replace(tzinfo=None),
        summary="Краткая AI-выжимка тестового видео.",
        processing_status=ProcessingStatus.PROCESSED,
    )
    db_session.add(item)
    db_session.flush()

    # 1. Реальная загрузка и дедупликация изображений в LocalMediaStorage
    storage = LocalMediaStorage(tmp_path)
    png_a = _make_png("red")
    png_b = _make_png("yellow")
    stored_imgs = ingest_item_images(
        db_session,
        feed_item_id=item.id,
        candidates=[
            RawImageCandidate(source_url="https://cdn.example/a.png", raw_bytes=png_a),
            RawImageCandidate(source_url="https://cdn.example/a-dup.png", raw_bytes=png_a),
            RawImageCandidate(source_url="https://cdn.example/bad.svg", raw_bytes=b"<svg/>"),
            RawImageCandidate(source_url="https://cdn.example/b.png", raw_bytes=png_b),
        ],
        storage=storage,
    )
    assert len(stored_imgs) == 2

    # 2. Реальный upsert комментариев (включая шум < 10 символов и эмодзи)
    raw_comments = [
        RawComment(external_id="c1", body_text="Отличный разбор архитектуры!", score=20),
        RawComment(external_id="c2", body_text="Мы пробовали такой подход в проде.", score=15),
        RawComment(external_id="c3", body_text="Есть сомнения по поводу масштабирования.", score=5),
        RawComment(external_id="c_noise1", body_text="+1", score=100),
        RawComment(external_id="c_noise2", body_text="🔥🔥🔥👍👍👍", score=50),
    ]
    upsert_item_comments(db_session, feed_item_id=item.id, raw_comments=raw_comments)
    db_session.flush()

    # 3. Реальный CommunityOpinionService с фейк-LLM на той же тестовой транзакции
    fake_llm = _FakeLLMAdapter()
    # Используем сессию поверх того же соединения (без commit внешней транзакции)
    bind_conn = db_session.connection()

    class _NestedSessionCtx:
        def __enter__(self) -> Session:
            self._s = Session(bind=bind_conn)
            return self._s

        def __exit__(self, *args) -> None:
            self._s.flush()
            self._s.close()

    monkeypatch.setattr(Session, "commit", Session.flush)
    opinion_svc = CommunityOpinionService(
        lambda: _NestedSessionCtx(),  # type: ignore[arg-type]
        adapter=fake_llm,  # type: ignore[arg-type]
    )

    status1 = asyncio.run(opinion_svc.refresh_for_feed_item(item.id))
    assert status1 == "created"
    assert len(fake_llm.calls) == 1
    # Шум отфильтрован: в LLM ушли ровно 3 содержательных комментария
    assert len(fake_llm.calls[0].comments) == 3

    # Повторный запуск без новых комментариев -> noop (0 новых вызовов LLM)
    status2 = asyncio.run(opinion_svc.refresh_for_feed_item(item.id))
    assert status2 == "noop"
    assert len(fake_llm.calls) == 1

    # 4. Реальные HTTP-маршруты FastAPI (/api/feed, /api/feed/{id}, /media/{key})
    monkeypatch.setattr("app.api.media.get_media_storage", lambda: storage)
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[require_query_user] = lambda: user.id
    try:
        client = TestClient(app)
        feed_resp = client.get(f"/api/feed?user_id={user.id}")
        assert feed_resp.status_code == 200
        feed_data = feed_resp.json()
        card = next(c for c in feed_data["items"] if c["id"] == item.id)
        assert card["preview_image"] is not None
        preview_url = card["preview_image"]["url"]

        detail_resp = client.get(f"/api/feed/{item.id}?user_id={user.id}")
        assert detail_resp.status_code == 200
        detail_data = detail_resp.json()
        assert len(detail_data["images"]) == 2
        assert detail_data["community_opinion"]["summary"] == "Сводка мнений по 3 комментариям."
        assert detail_data["community_opinion"]["comment_count"] == 3
        assert len(detail_data["comments"]) == 5

        media_resp = client.get(preview_url)
        assert media_resp.status_code == 200
        assert media_resp.content == png_a
    finally:
        app.dependency_overrides.clear()


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_TESTS") != "1",
    reason="Платный/внешний live E2E-тест запускается вручную с RUN_LIVE_TESTS=1",
)
def test_live_e2e_auth_youtube_llm_and_feed(
    db_session: Session, tmp_path: Path, monkeypatch
):
    """Полный Live E2E-путь юзера: регистрация и логин → реальный YouTube
    (превью + комментарии Data API v3) → сохранение в PostgreSQL и LocalMediaStorage →
    реальная LLM («Мнение общества») → GET /api/feed → GET /api/feed/{id} → GET /media/{key}."""
    from app.ai.factory import create_summary_adapter
    from app.connectors.youtube.parser import YouTubeConnector, fetch_youtube_comments

    settings = get_settings()
    yt_key = settings.youtube_api_key.get_secret_value().strip()
    assert yt_key, "Для live E2E-теста требуется YOUTUBE_API_KEY"

    storage = LocalMediaStorage(tmp_path)
    monkeypatch.setattr("app.api.media.get_media_storage", lambda: storage)
    monkeypatch.setattr(Session, "commit", Session.flush)
    app.dependency_overrides[get_db] = lambda: db_session

    try:
        client = TestClient(app)

        # 1. Реальная регистрация и логин (получаем настоящий Bearer-токен)
        email = "live-e2e@example.com"
        password = "LiveE2ePassword123!"
        reg_resp = client.post("/api/auth/register", json={"email": email, "password": password})
        assert reg_resp.status_code == 201
        user_id = reg_resp.json()["id"]

        login_resp = client.post("/api/auth/login", json={"email": email, "password": password})
        assert login_resp.status_code == 200
        token = login_resp.json()["token"]
        auth_headers = {"Authorization": f"Bearer {token}"}

        # 2. Подписка пользователя на YouTube-источник и живой сбор 1 видео
        yt_result = YouTubeConnector(timeout=15.0).fetch(
            "https://www.youtube.com/channel/UCsBjURrPoezykLs9EqgamOA", limit=1
        )
        video = yt_result.items[0]

        source = Source(
            type=SourceType.YOUTUBE,
            name=yt_result.source_name,
            canonical_url=yt_result.canonical_url,
            external_id=yt_result.source_external_id,
        )
        db_session.add(source)
        db_session.flush()
        db_session.add(UserSource(user_id=user_id, source_id=source.id, enabled=True))

        pub_at = (
            video.published_at.replace(tzinfo=None)
            if video.published_at is not None
            else datetime.now(UTC).replace(tzinfo=None)
        )
        item = FeedItem(
            source_id=source.id,
            external_id=video.external_id,
            title=video.title,
            body_text=video.body_text or "No description",
            original_url=video.original_url,
            author=video.author,
            published_at=pub_at,
            raw_payload=video.raw_payload,
            summary="Краткая AI-выжимка видео для live E2E-проверки.",
            processing_status=ProcessingStatus.PROCESSED,
        )
        db_session.add(item)
        db_session.flush()

        # 3. Живое скачивание превью и сбор комментариев YouTube Data API v3
        stored_imgs = ingest_item_images(
            db_session,
            feed_item_id=item.id,
            candidates=video.image_candidates,
            storage=storage,
        )
        assert len(stored_imgs) >= 1

        raw_comments = fetch_youtube_comments(video.external_id, api_key=yt_key, max_results=30)
        saved_comments = upsert_item_comments(
            db_session, feed_item_id=item.id, raw_comments=raw_comments
        )
        assert saved_comments >= 3
        db_session.flush()

        # 4. Реальный вызов LLM через CommunityOpinionService
        bind_conn = db_session.connection()

        class _NestedSessionCtx:
            def __enter__(self) -> Session:
                self._s = Session(bind=bind_conn)
                return self._s

            def __exit__(self, *args) -> None:
                self._s.flush()
                self._s.close()

        opinion_svc = CommunityOpinionService(
            lambda: _NestedSessionCtx(),  # type: ignore[arg-type]
            adapter=create_summary_adapter(settings),
        )
        op_status = asyncio.run(opinion_svc.refresh_for_feed_item(item.id))
        assert op_status == "created"

        # 5. Реальные HTTP-запросы юзера с Bearer-токеном
        feed_resp = client.get(f"/api/feed?user_id={user_id}", headers=auth_headers)
        assert feed_resp.status_code == 200
        card = next(c for c in feed_resp.json()["items"] if c["id"] == item.id)
        assert card["preview_image"] is not None
        preview_url = card["preview_image"]["url"]

        detail_resp = client.get(f"/api/feed/{item.id}?user_id={user_id}", headers=auth_headers)
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert len(detail["images"]) >= 1
        assert detail["community_opinion"] is not None
        assert len(detail["community_opinion"]["summary"]) > 30
        assert len(detail["comments"]) >= 3

        # 6. Публичная выдача сохранённого превью без авторизации
        media_resp = client.get(preview_url)
        assert media_resp.status_code == 200
        assert len(media_resp.content) > 0
        assert "immutable" in media_resp.headers["cache-control"]
        assert media_resp.headers["x-content-type-options"] == "nosniff"

        # 7. Сохраняем все артефакты live-прогона в .test-artifacts/live/ без обрезки
        import json

        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        artifacts_dir = (
            Path(__file__).resolve().parents[2]
            / ".test-artifacts"
            / "live"
            / f"{ts}_test_live_e2e_auth_youtube_llm_and_feed"
        )
        images_dir = artifacts_dir / "images"
        images_dir.mkdir(parents=True, exist_ok=True)

        saved_files: list[str] = []
        for idx, img_info in enumerate(detail["images"]):
            img_resp = client.get(img_info["url"])
            ext = img_info["url"].rsplit(".", 1)[-1]
            fname = f"{idx:02d}_{img_info['url'].rsplit('/', 1)[-1]}"
            (images_dir / fname).write_bytes(img_resp.content)
            dims = f"{img_info['width']}x{img_info['height']}"
            saved_files.append(f"images/{fname} ({img_info['mime_type']}, {dims}, ext={ext})")

        all_comments_md = "\n\n".join(
            f"### {i}. {c.get('author_label') or 'Аноним'} "
            f"(`{c.get('selection_bucket')}`, score={c.get('score')}, "
            f"depth={c.get('reply_depth')})\n\n{c['body_text']}"
            for i, c in enumerate(detail["comments"], start=1)
        )
        report_md = (
            f"# Live E2E Report: test_live_e2e_auth_youtube_llm_and_feed\n\n"
            f"- **Timestamp (UTC)**: {ts}\n"
            f"- **Source**: {yt_result.source_name} (`{yt_result.source_external_id}`)\n"
            f"- **Video**: {video.title} (`{video.external_id}`)\n"
            f"- **URL**: {video.original_url}\n"
            f"- **Images stored**: {len(detail['images'])}\n"
            f"- **Comments stored**: {len(detail['comments'])} "
            f"(substantive in opinion: {detail['community_opinion']['comment_count']})\n\n"
            f"## Изображения\n"
            + "\n".join(f"- `{line}`" for line in saved_files)
            + "\n\n## Мнение общества\n\n"
            + detail["community_opinion"]["summary"]
            + f"\n\n## Все собранные комментарии ({len(detail['comments'])})\n\n"
            + all_comments_md
            + "\n"
        )
        (artifacts_dir / "report.md").write_text(report_md, encoding="utf-8")
        (artifacts_dir / "response.json").write_text(
            json.dumps(detail, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    finally:
        app.dependency_overrides.clear()
