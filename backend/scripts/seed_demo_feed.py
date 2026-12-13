"""Загрузка, живой прогон и экспорт снимков демо-ленты для локальной разработки.

Примеры запуска из директории ``backend/``:
    uv run python scripts/seed_demo_feed.py
    uv run python scripts/seed_demo_feed.py --input path/to/snapshot.json
    uv run python scripts/seed_demo_feed.py --live --limit 5
    uv run python scripts/seed_demo_feed.py --export-repo
    uv run python scripts/seed_demo_feed.py --live --limit 5 --export-repo
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from sqlalchemy import create_engine, delete, func, inspect, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.connectors.habr.client import HabrClient  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.models import (  # noqa: E402
    ClusterItem,
    FeedItem,
    Source,
    SourceComment,
    SourceType,
    User,
    UserSource,
)
from app.pipeline.analysis import UnitKind, refresh_community_opinion_for_unit  # noqa: E402
from app.pipeline.run import run_pipeline  # noqa: E402
from app.services.auth import DuplicateEmailError, register_user  # noqa: E402
from scripts.demo_snapshot import (  # noqa: E402
    export_demo_snapshot,
    import_demo_snapshot,
)

logger = logging.getLogger(__name__)

DEMO_EMAIL = "demo@upivo.ru"
DEMO_PASSWORD = "demo12345"
DEFAULT_OPINION_CONCURRENCY = 4

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_SNAPSHOT_PATH = Path(__file__).with_name("demo_feed.json")
LOCAL_CACHE_DIR = REPO_ROOT / ".local"
LOCAL_SNAPSHOT_PATH = LOCAL_CACHE_DIR / "demo_snapshot.json"
LOCAL_MEDIA_DIR = LOCAL_CACHE_DIR / "demo_media"


@dataclass(frozen=True, slots=True)
class DefaultSourceSpec:
    """Описание стандартного демо-источника для живого прогона."""

    source_type: SourceType
    name: str
    canonical_url: str
    external_id: str | None


# Набор AI/tech источников по всем 4 реализованным типам для максимального
# пересечения тем и склейки в кластеры:
# - Habr: HabrService использует canonical_url=HabrClient.RSS_URL и external_id="habr:articles".
# - Reddit: sync_reddit нормализует имя subreddit к нижнему регистру ("localllama").
# - YouTube: сразу канонический channel_id (UC...) и /channel/UC..., чтобы не было
#   конфликта uq_sources_youtube_external_id при повторном или параллельном подключении канала.
# - Telegram: external_id=None, чтобы source_sync разрешил канал и записал numeric peer ID.
DEFAULT_LIVE_SOURCES: tuple[DefaultSourceSpec, ...] = (
    DefaultSourceSpec(
        source_type=SourceType.HABR,
        name="Habr",
        canonical_url=HabrClient.RSS_URL,
        external_id="habr:articles",
    ),
    DefaultSourceSpec(
        source_type=SourceType.REDDIT,
        name="r/localllama",
        canonical_url="https://www.reddit.com/r/localllama/",
        external_id="localllama",
    ),
    DefaultSourceSpec(
        source_type=SourceType.YOUTUBE,
        name="Fireship",
        canonical_url="https://www.youtube.com/channel/UCsBjURrPoezykLs9EqgamOA",
        external_id="UCsBjURrPoezykLs9EqgamOA",
    ),
    DefaultSourceSpec(
        source_type=SourceType.TELEGRAM,
        name="AI Newz",
        canonical_url="https://t.me/ai_newz",
        external_id=None,
    ),
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Восстановление демо-ленты из снимка, живой прогон конвейера по 4 источникам "
            "и экспорт снимка для репозитория."
        )
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help=(
            "Путь к JSON-снимку для восстановления (по умолчанию используется "
            ".local/demo_snapshot.json, иначе backend/scripts/demo_feed.json)"
        ),
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help=(
            "Запустить реальный конвейер (сбор, нормализация, кластеризация, AI-анализ, "
            "«Мнение общества») и сохранить результат в .local/demo_snapshot.json"
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Максимум публикаций на источник в режиме --live (по умолчанию 5)",
    )
    parser.add_argument(
        "--ai-limit",
        type=int,
        default=None,
        help=(
            "Максимум единиц контента для AI-анализа и «Мнения общества» в режиме --live "
            "(по умолчанию limit * число стандартных источников)"
        ),
    )
    parser.add_argument(
        "--export-repo",
        action="store_true",
        help=(
            "Экспортировать текущее состояние БД пользователя demo@upivo.ru "
            "в backend/scripts/demo_feed.json (без бинарных файлов)"
        ),
    )
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit должен быть >= 1")
    if args.ai_limit is not None and args.ai_limit < 1:
        parser.error("--ai-limit должен быть >= 1")
    if args.live and args.input is not None:
        parser.error("Нельзя совмещать --live и --input")
    if args.export_repo and args.input is not None:
        parser.error("Нельзя совмещать --export-repo и --input")
    return args


def reset_database(db: Session) -> None:
    """Очистить все существующие таблицы БД в обратном порядке зависимостей."""
    existing_tables = set(inspect(db.get_bind()).get_table_names())
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in existing_tables:
            db.execute(delete(table))
    db.flush()


def ensure_demo_user(db: Session) -> User:
    """Найти или создать демо-пользователя demo@upivo.ru."""
    user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
    if user is not None:
        return user
    try:
        return register_user(db, DEMO_EMAIL, DEMO_PASSWORD)
    except DuplicateEmailError:
        return db.scalar(select(User).where(User.email == DEMO_EMAIL))  # type: ignore[return-value]


def _is_syncable_source(source: Source) -> bool:
    """Проверить, совместим ли уже подключённый источник с живым ``sync_source``."""
    if source.type is SourceType.HABR:
        return source.canonical_url == HabrClient.RSS_URL and source.external_id == "habr:articles"
    if source.type is SourceType.REDDIT:
        return bool(source.external_id)
    return True


def ensure_default_live_sources(db: Session, user: User) -> list[Source]:
    """Гарантировать хотя бы по одному совместимому включённому источнику каждого из 4 типов.

    Уже подключённые источники пользователя сохраняются без изменений.
    """
    enabled_sources = list(
        db.scalars(
            select(Source)
            .join(UserSource, UserSource.source_id == Source.id)
            .where(UserSource.user_id == user.id, UserSource.enabled.is_(True))
        ).all()
    )
    existing_syncable_types = {
        src.type for src in enabled_sources if _is_syncable_source(src)
    }

    added: list[Source] = []
    for spec in DEFAULT_LIVE_SOURCES:
        if spec.source_type in existing_syncable_types:
            continue

        source: Source | None = None
        if spec.external_id is not None:
            source = db.scalar(
                select(Source).where(
                    Source.type == spec.source_type,
                    Source.external_id == spec.external_id,
                )
            )
        if source is None:
            source = db.scalar(
                select(Source).where(
                    Source.type == spec.source_type,
                    Source.canonical_url == spec.canonical_url,
                )
            )
        if source is None:
            source = Source(
                type=spec.source_type,
                name=spec.name,
                canonical_url=spec.canonical_url,
                external_id=spec.external_id,
            )
            db.add(source)
            db.flush()

        link = db.scalar(
            select(UserSource).where(
                UserSource.user_id == user.id,
                UserSource.source_id == source.id,
            )
        )
        if link is None:
            db.add(UserSource(user_id=user.id, source_id=source.id, enabled=True))
        elif not link.enabled:
            link.enabled = True
        added.append(source)

    db.flush()
    return added


def _noop_dispatch(kind: str, unit_id: int) -> None:
    """Безопасная заглушка постановки relevance-задач без запущенного Celery worker."""
    logger.debug(
        "Пропуск постановки relevance-задачи (нет worker): kind=%s unit_id=%s",
        kind,
        unit_id,
    )


def _check_telegram_env() -> None:
    settings = get_settings()
    missing = [
        name
        for name, val in (
            ("TELEGRAM_API_ID", settings.telegram_api_id),
            ("TELEGRAM_API_HASH", settings.telegram_api_hash.get_secret_value()),
            ("TELEGRAM_SESSION", settings.telegram_session.get_secret_value()),
        )
        if not val.strip()
    ]
    if missing:
        logger.warning(
            "Telegram не настроен (не заданы %s) — Telegram-источник будет пропущен с ошибкой, "
            "остальные сборщики продолжат работу.",
            ", ".join(missing),
        )


async def _refresh_community_opinions_for_user(
    session_factory: sessionmaker[Session],
    *,
    user_id: int,
    min_comments: int,
    limit: int | None = None,
    concurrency: int = DEFAULT_OPINION_CONCURRENCY,
) -> dict[str, int]:
    """Обновить «Мнение общества» для самых свежих подходящих кластеров и публикаций."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")
    if isinstance(concurrency, bool) or concurrency < 1:
        raise ValueError("concurrency must be >= 1")

    with session_factory() as db:
        source_ids = list(
            db.scalars(
                select(UserSource.source_id).where(
                    UserSource.user_id == user_id,
                    UserSource.enabled.is_(True),
                )
            ).all()
        )
        if not source_ids:
            return {"refreshed": 0, "failed": 0}

        cluster_stmt = (
            select(ClusterItem.cluster_id, func.count(SourceComment.id))
            .join(FeedItem, FeedItem.id == ClusterItem.feed_item_id)
            .join(SourceComment, SourceComment.feed_item_id == FeedItem.id)
            .where(FeedItem.source_id.in_(source_ids))
            .group_by(ClusterItem.cluster_id)
            .having(func.count(SourceComment.id) >= min_comments)
            .order_by(ClusterItem.cluster_id.desc())
        )
        if limit is not None:
            cluster_stmt = cluster_stmt.limit(limit)
        cluster_rows = db.execute(cluster_stmt).all()
        eligible_cluster_ids = [cluster_id for cluster_id, _ in cluster_rows]

        remaining = None if limit is None else max(limit - len(eligible_cluster_ids), 0)
        eligible_item_ids: list[int] = []
        if remaining is None or remaining > 0:
            clustered_subq = select(ClusterItem.feed_item_id)
            item_stmt = (
                select(FeedItem.id, func.count(SourceComment.id))
                .join(SourceComment, SourceComment.feed_item_id == FeedItem.id)
                .where(
                    FeedItem.source_id.in_(source_ids),
                    FeedItem.id.notin_(clustered_subq),
                )
                .group_by(FeedItem.id)
                .having(func.count(SourceComment.id) >= min_comments)
                .order_by(FeedItem.id.desc())
            )
            if remaining is not None:
                item_stmt = item_stmt.limit(remaining)
            item_rows = db.execute(item_stmt).all()
            eligible_item_ids = [item_id for item_id, _ in item_rows]

    targets: list[tuple[UnitKind, int]] = [
        ("cluster", cluster_id) for cluster_id in eligible_cluster_ids
    ]
    targets.extend(("feed_item", item_id) for item_id in eligible_item_ids)
    if limit is not None:
        targets = targets[:limit]

    if not targets:
        return {"refreshed": 0, "failed": 0}

    refreshed = 0
    failed = 0
    semaphore = asyncio.Semaphore(concurrency)

    async def _refresh_one(kind: UnitKind, unit_id: int) -> None:
        nonlocal refreshed, failed
        async with semaphore:
            try:
                status = await refresh_community_opinion_for_unit(
                    session_factory, kind=kind, unit_id=unit_id
                )
                if status in {"created", "regenerated"}:
                    refreshed += 1
            except Exception as exc:
                failed += 1
                label = "cluster_id" if kind == "cluster" else "feed_item_id"
                logger.warning(
                    "Не удалось обновить «Мнение общества» для %s=%s: %s",
                    label,
                    unit_id,
                    exc,
                )

    await asyncio.gather(*(_refresh_one(kind, unit_id) for kind, unit_id in targets))
    return {"refreshed": refreshed, "failed": failed}


def _resolve_restore_paths(input_path: Path | None) -> tuple[Path, Path | None]:
    if input_path is not None:
        resolved = input_path.resolve()
        if resolved == LOCAL_SNAPSHOT_PATH.resolve():
            return resolved, LOCAL_MEDIA_DIR
        sibling_media = resolved.with_name("demo_media")
        return resolved, sibling_media if sibling_media.is_dir() else None

    if LOCAL_SNAPSHOT_PATH.is_file():
        return LOCAL_SNAPSHOT_PATH, LOCAL_MEDIA_DIR
    return REPO_SNAPSHOT_PATH, None


async def _run_live(
    session_factory: sessionmaker[Session],
    *,
    limit: int,
    export_repo: bool,
    ai_limit: int | None = None,
) -> None:
    _check_telegram_env()
    with session_factory() as db:
        reset_database(db)
        user = ensure_demo_user(db)
        ensure_default_live_sources(db, user)
        user_id = user.id
        db.commit()

    effective_ai_limit = ai_limit if ai_limit is not None else limit * len(DEFAULT_LIVE_SOURCES)

    result = await run_pipeline(
        DEMO_EMAIL,
        session_factory=session_factory,
        limit=limit,
        ai_limit=effective_ai_limit,
        dispatch=_noop_dispatch,
    )
    outcomes_summary = ", ".join(
        f"{row.source_type}:{row.status}({row.saved})" for row in result.collect.outcomes
    )
    print(f"Сбор завершён ({outcomes_summary}); кластеров: {len(result.clusters)}.")

    settings = get_settings()
    opinion_stats = await _refresh_community_opinions_for_user(
        session_factory,
        user_id=user_id,
        min_comments=settings.community_opinion_min_comments,
        limit=effective_ai_limit,
    )
    print(
        f"Мнение общества: обновлено {opinion_stats['refreshed']}, "
        f"ошибок {opinion_stats['failed']}."
    )

    with session_factory() as db:
        local_stats = export_demo_snapshot(
            db,
            user_id=user_id,
            snapshot_path=LOCAL_SNAPSHOT_PATH,
            media_dir=LOCAL_MEDIA_DIR,
        )
        print(
            f"Локальный кэш сохранён в {LOCAL_SNAPSHOT_PATH}: "
            f"источников={local_stats.sources}, публикаций={local_stats.feed_items}, "
            f"кластеров={local_stats.clusters}, комментариев={local_stats.comments}, "
            f"мнений={local_stats.community_opinions}, "
            f"медиафайлов={local_stats.media_files_copied}/{local_stats.images}."
        )
        if export_repo:
            repo_stats = export_demo_snapshot(
                db,
                user_id=user_id,
                snapshot_path=REPO_SNAPSHOT_PATH,
                media_dir=None,
            )
            print(
                f"Снимок репозитория обновлён ({REPO_SNAPSHOT_PATH}): "
                f"источников={repo_stats.sources}, публикаций={repo_stats.feed_items}, "
                f"кластеров={repo_stats.clusters}, комментариев={repo_stats.comments}, "
                f"мнений={repo_stats.community_opinions}."
            )
    print(f"Демо-вход: {DEMO_EMAIL} / {DEMO_PASSWORD}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)

    engine = create_engine(settings.database_url.get_secret_value())
    session_factory = sessionmaker(bind=engine)

    if args.live:
        asyncio.run(
            _run_live(
                session_factory,
                limit=args.limit,
                export_repo=args.export_repo,
                ai_limit=args.ai_limit,
            )
        )
        return 0

    if args.export_repo:
        with session_factory() as db:
            user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
            if user is None:
                print(
                    f"Ошибка: пользователь {DEMO_EMAIL} не найден в БД. "
                    "Сначала запустите восстановление или --live.",
                    file=sys.stderr,
                )
                return 1
            stats = export_demo_snapshot(
                db,
                user_id=user.id,
                snapshot_path=REPO_SNAPSHOT_PATH,
                media_dir=None,
            )
        print(
            f"Снимок репозитория сохранён в {REPO_SNAPSHOT_PATH}: "
            f"источников={stats.sources}, публикаций={stats.feed_items}, "
            f"кластеров={stats.clusters}, комментариев={stats.comments}, "
            f"мнений={stats.community_opinions}, метаданных изображений={stats.images}."
        )
        return 0

    snapshot_path, media_dir = _resolve_restore_paths(args.input)
    if not snapshot_path.is_file():
        print(f"Ошибка: файл снимка не найден: {snapshot_path}", file=sys.stderr)
        return 1

    with session_factory() as db:
        reset_database(db)
        user = ensure_demo_user(db)
        stats = import_demo_snapshot(
            db,
            user=user,
            snapshot_path=snapshot_path,
            media_dir=media_dir,
        )
        db.commit()

    extras: list[str] = []
    if stats.images_skipped_missing_media:
        extras.append(
            f"пропущено изображений без локального файла={stats.images_skipped_missing_media}"
        )
    suffix = f" ({', '.join(extras)})" if extras else ""
    print(
        f"Готово (снимок v{stats.format_version} из {snapshot_path}): "
        f"источников +{stats.sources_added}, публикаций +{stats.feed_items_added}, "
        f"кластеров +{stats.clusters_added}, комментариев +{stats.comments_added}, "
        f"мнений +{stats.community_opinions_added}, изображений +{stats.images_added}{suffix}. "
        f"Демо-вход: {DEMO_EMAIL} / {DEMO_PASSWORD}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
