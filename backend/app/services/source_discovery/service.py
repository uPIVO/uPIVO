"""Оркестратор discovery: каталог, поиск, импорт папок и подпись candidate_token."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.enums import SourceType
from app.models.source import Source
from app.models.user_source import UserSource
from app.schemas.source_discovery import (
    ImportCandidate,
    SourceCatalogResponse,
    SourceSearchResponse,
    TelegramFolderResponse,
)
from app.services.source_discovery.base import SourceDiscoveryProvider
from app.services.source_discovery.catalog import (
    RawCatalogEntry,
    get_catalog,
    list_catalog_entries,
)
from app.services.source_discovery.providers import (
    HabrDiscoveryProvider,
    RedditDiscoveryProvider,
    YouTubeDiscoveryProvider,
)
from app.services.source_discovery.telegram_provider import TelegramDiscoveryProvider
from app.services.source_discovery.tokens import sign_candidate_token
from app.services.source_verification import AuthUser, GuestIP


def build_default_providers(
    settings: Settings | None = None,
) -> dict[SourceType, SourceDiscoveryProvider]:
    conf = settings or get_settings()
    return {
        SourceType.HABR: HabrDiscoveryProvider(settings=conf),
        SourceType.REDDIT: RedditDiscoveryProvider(settings=conf),
        SourceType.YOUTUBE: YouTubeDiscoveryProvider(settings=conf),
        SourceType.TELEGRAM: TelegramDiscoveryProvider(settings=conf),
    }


def _load_user_active_sources_map(
    session: Session | None,
    user_id: int | None,
    platform: SourceType,
) -> tuple[dict[str, int], dict[str, int]]:
    """Возвращает (by_external_id_lower, by_canonical_url) только для авторизованного user_id."""
    if session is None or user_id is None:
        return {}, {}
    rows = session.execute(
        select(Source.id, Source.external_id, Source.canonical_url)
        .join(UserSource, UserSource.source_id == Source.id)
        .where(
            UserSource.user_id == user_id,
            UserSource.enabled.is_(True),
            Source.type == platform,
        )
    ).all()
    by_ext: dict[str, int] = {}
    by_url: dict[str, int] = {}
    for source_id, external_id, canonical_url in rows:
        if external_id:
            by_ext[external_id.strip().lower()] = source_id
        if canonical_url:
            by_url[canonical_url.strip().rstrip("/").lower()] = source_id
    return by_ext, by_url


def _to_signed_candidates(
    entries: list[RawCatalogEntry],
    *,
    session: Session | None,
    user_id: int | None,
    platform: SourceType,
    secret: str,
    scope: str,
) -> list[ImportCandidate]:
    by_ext, by_url = _load_user_active_sources_map(session, user_id, platform)
    candidates: list[ImportCandidate] = []
    for entry in entries:
        existing_id: int | None = None
        if user_id is not None:
            existing_id = by_ext.get(entry.external_id.strip().lower())
            if existing_id is None:
                existing_id = by_url.get(entry.canonical_url.strip().rstrip("/").lower())
        token = sign_candidate_token(
            platform=entry.platform,
            external_id=entry.external_id,
            canonical_url=entry.canonical_url,
            title=entry.title,
            scope=scope,
            secret=secret,
        )
        candidates.append(
            ImportCandidate(
                platform=entry.platform,
                external_id=entry.external_id,
                canonical_url=entry.canonical_url,
                title=entry.title,
                subtitle=entry.subtitle,
                avatar_url=entry.avatar_url,
                subscribers_count=entry.subscribers_count,
                category=entry.category,
                already_added=existing_id is not None,
                existing_source_id=existing_id,
                candidate_token=token,
            )
        )
    return candidates


def get_catalog_response(
    *,
    platform: SourceType,
    category: str | None,
    session: Session | None,
    user_id: int | None,
    secret: str,
) -> SourceCatalogResponse:
    """Возвращает курированный каталог с подписанными токенами."""
    catalog = get_catalog()
    entries = list_catalog_entries(platform, category=category)
    candidates = _to_signed_candidates(
        entries,
        session=session,
        user_id=user_id,
        platform=platform,
        secret=secret,
        scope="public",
    )
    return SourceCatalogResponse(
        platform=platform,
        categories=list(catalog.categories),
        items=candidates,
    )


async def search_sources_response(
    *,
    platform: SourceType,
    query: str,
    limit: int,
    session: Session | None,
    user_id: int | None,
    secret: str,
    client_ip: str = "unknown",
    settings: Settings | None = None,
    provider: SourceDiscoveryProvider | None = None,
) -> SourceSearchResponse:
    """Выполняет поиск по платформе и подписывает результаты как public-кандидаты."""
    active_provider = provider or build_default_providers(settings)[platform]
    actor = AuthUser(user_id) if user_id is not None else GuestIP(client_ip)
    result = await active_provider.search(query, limit=limit, actor=actor)
    candidates = _to_signed_candidates(
        result.items,
        session=session,
        user_id=user_id,
        platform=platform,
        secret=secret,
        scope="public",
    )
    return SourceSearchResponse(
        platform=platform,
        query=query,
        items=candidates,
        degraded=result.degraded,
        message=result.message,
    )


async def import_telegram_folder_response(
    *,
    url: str,
    user_id: int,
    session: Session,
    secret: str,
    settings: Settings | None = None,
    provider: TelegramDiscoveryProvider | None = None,
) -> TelegramFolderResponse:
    """Импортирует публичные каналы из папки Telegram и подписывает их под user_id."""
    active_provider = provider or TelegramDiscoveryProvider(settings=settings)
    result = await active_provider.import_telegram_folder(url)
    candidates = _to_signed_candidates(
        result.items,
        session=session,
        user_id=user_id,
        platform=SourceType.TELEGRAM,
        secret=secret,
        scope=str(user_id),
    )
    return TelegramFolderResponse(
        folder_title=result.folder_title,
        candidates=candidates,
        skipped_non_channel_count=result.skipped_non_channel_count,
    )
