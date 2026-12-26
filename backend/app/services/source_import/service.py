"""Оркестратор эфемерного импорта подписок из внешних аккаунтов (013)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import check_rate_limit_async
from app.models.enums import SourceType
from app.schemas.source_discovery import ImportCandidate
from app.schemas.source_import import (
    AllowedReturnTo,
    ImportSessionResponse,
    OAuthCompleteResponse,
    OAuthImportPlatform,
    SourceImportCapabilities,
    TelegramImportVerifyResponse,
)
from app.services.source_discovery.catalog import RawCatalogEntry
from app.services.source_discovery.service import _to_signed_candidates
from app.services.source_import.crypto import generate_pkce_pair
from app.services.source_import.oauth_providers import (
    OAuthProviderNotConfiguredError,
    build_reddit_authorize_url,
    build_youtube_authorize_url,
    fetch_reddit_subscriptions,
    fetch_youtube_subscriptions,
    is_reddit_oauth_configured,
    is_youtube_oauth_configured,
)
from app.services.source_import.sessions import (
    consume_oauth_state,
    delete_import_session,
    get_import_session,
    save_import_session,
    save_oauth_state,
)
from app.services.source_import.telegram_import import (
    cancel_telegram_import,
    is_telegram_user_import_configured,
    start_telegram_import,
    verify_telegram_code,
    verify_telegram_password,
)
from app.services.source_verification import SourceRateLimitError

_ALLOWED_RETURN_TO = frozenset({"/onboarding/sources", "/sources"})


def get_capabilities(settings: Settings | None = None) -> SourceImportCapabilities:
    """Возвращает флаги доступности каждого провайдера эфемерного импорта."""
    conf = settings or get_settings()
    return SourceImportCapabilities(
        youtube_oauth=is_youtube_oauth_configured(conf),
        reddit_oauth=is_reddit_oauth_configured(conf),
        telegram_mtproto=is_telegram_user_import_configured(conf),
    )


async def enforce_oauth_start_rate_limit(*, user_id: int, settings: Settings | None = None) -> None:
    """Проверяет лимит OAuth start (по умолчанию 10/час на пользователя)."""
    conf = settings or get_settings()
    result = await check_rate_limit_async(
        f"rl:source_import:oauth:user:{user_id}",
        limit=conf.source_import_oauth_rate_limit_per_hour,
        window_seconds=3600,
    )
    if not result.allowed:
        raise SourceRateLimitError(retry_after_seconds=result.retry_after_seconds)


async def enforce_telegram_start_rate_limit(
    *, user_id: int, settings: Settings | None = None
) -> None:
    """Проверяет лимит Telegram start (по умолчанию 3/час на пользователя)."""
    conf = settings or get_settings()
    result = await check_rate_limit_async(
        f"rl:source_import:telegram:user:{user_id}",
        limit=conf.source_import_telegram_rate_limit_per_hour,
        window_seconds=3600,
    )
    if not result.allowed:
        raise SourceRateLimitError(retry_after_seconds=result.retry_after_seconds)


def _sign_and_serialize(
    entries: list[RawCatalogEntry],
    *,
    session: Session,
    user_id: int,
    platform: SourceType,
    secret: str,
) -> list[dict[str, Any]]:
    signed = _to_signed_candidates(
        entries,
        session=session,
        user_id=user_id,
        platform=platform,
        secret=secret,
        scope=str(user_id),
    )
    return [candidate.model_dump(mode="json") for candidate in signed]


async def start_oauth_import(
    *,
    platform: OAuthImportPlatform,
    user_id: int,
    return_to: AllowedReturnTo,
    settings: Settings | None = None,
) -> str:
    """Генерирует state/PKCE, сохраняет oauth_state в Redis и возвращает authorize_url."""
    conf = settings or get_settings()
    if platform == "youtube":
        if not is_youtube_oauth_configured(conf):
            raise OAuthProviderNotConfiguredError("Импорт подписок YouTube временно не настроен.")
        code_verifier, code_challenge = generate_pkce_pair()
        state = await save_oauth_state(
            user_id=user_id,
            platform=platform,
            code_verifier=code_verifier,
            return_to=return_to,
        )
        return build_youtube_authorize_url(
            state=state,
            code_challenge=code_challenge,
            settings=conf,
        )

    if not is_reddit_oauth_configured(conf):
        raise OAuthProviderNotConfiguredError("Импорт подписок Reddit временно не настроен.")
    state = await save_oauth_state(
        user_id=user_id,
        platform=platform,
        code_verifier="",
        return_to=return_to,
    )
    return build_reddit_authorize_url(state=state, settings=conf)


async def complete_oauth_import(
    *,
    platform: OAuthImportPlatform,
    code: str,
    state: str,
    user_id: int,
    session: Session,
    secret: str,
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> OAuthCompleteResponse | None:
    """Завершает OAuth-обмен, сохраняет кандидатов в Redis и отзывает токен провайдера.

    Возвращает None, если state не найден, уже использован, истёк или принадлежит другому user_id.
    """
    conf = settings or get_settings()
    state_payload = await consume_oauth_state(
        state_nonce=state,
        user_id=user_id,
        platform=platform,
    )
    if state_payload is None:
        return None

    raw_return_to = str(state_payload.get("return_to") or "")
    return_to: AllowedReturnTo = (
        raw_return_to if raw_return_to in _ALLOWED_RETURN_TO else "/sources"  # type: ignore[assignment]
    )

    if platform == "youtube":
        fetch_result = await fetch_youtube_subscriptions(
            code=code,
            code_verifier=str(state_payload.get("code_verifier") or ""),
            settings=conf,
            http_client=http_client,
        )
        source_type = SourceType.YOUTUBE
    else:
        fetch_result = await fetch_reddit_subscriptions(
            code=code,
            settings=conf,
            http_client=http_client,
        )
        source_type = SourceType.REDDIT

    candidates_payload = _sign_and_serialize(
        fetch_result.items,
        session=session,
        user_id=user_id,
        platform=source_type,
        secret=secret,
    )
    import_session_id = await save_import_session(
        user_id=user_id,
        platform=source_type.value,
        candidates=candidates_payload,
        skipped_count=fetch_result.skipped_count,
        truncated=fetch_result.truncated,
    )
    return OAuthCompleteResponse(import_session_id=import_session_id, return_to=return_to)


async def handle_telegram_start(
    *,
    phone: str,
    user_id: int,
    secret: str,
    settings: Settings | None = None,
    client_factory: Callable[[int, str, str], Any] | None = None,
) -> str:
    return await start_telegram_import(
        phone=phone,
        user_id=user_id,
        secret=secret,
        settings=settings,
        client_factory=client_factory,
    )


async def handle_telegram_verify_code(
    *,
    handshake_id: str,
    phone: str,
    code: str,
    user_id: int,
    session: Session,
    secret: str,
    settings: Settings | None = None,
    client_factory: Callable[[int, str, str], Any] | None = None,
) -> TelegramImportVerifyResponse:
    result = await verify_telegram_code(
        handshake_id=handshake_id,
        phone=phone,
        code=code,
        user_id=user_id,
        secret=secret,
        settings=settings,
        client_factory=client_factory,
    )
    if result.status == "password_required":
        return TelegramImportVerifyResponse(
            status="password_required",
            password_hint=result.password_hint,
            session_logged_out=None,
        )

    entries = result.items or []
    candidates_payload = _sign_and_serialize(
        entries,
        session=session,
        user_id=user_id,
        platform=SourceType.TELEGRAM,
        secret=secret,
    )
    import_session_id = await save_import_session(
        user_id=user_id,
        platform=SourceType.TELEGRAM.value,
        candidates=candidates_payload,
        skipped_count=result.skipped_non_channel_count,
        truncated=result.truncated,
    )
    return TelegramImportVerifyResponse(
        status="completed",
        import_session_id=import_session_id,
        channels_count=len(entries),
        skipped_non_channel_count=result.skipped_non_channel_count,
        session_logged_out=result.session_logged_out,
    )


async def handle_telegram_verify_password(
    *,
    handshake_id: str,
    password: str,
    user_id: int,
    session: Session,
    secret: str,
    settings: Settings | None = None,
    client_factory: Callable[[int, str, str], Any] | None = None,
) -> TelegramImportVerifyResponse:
    result = await verify_telegram_password(
        handshake_id=handshake_id,
        password=password,
        user_id=user_id,
        secret=secret,
        settings=settings,
        client_factory=client_factory,
    )
    entries = result.items or []
    candidates_payload = _sign_and_serialize(
        entries,
        session=session,
        user_id=user_id,
        platform=SourceType.TELEGRAM,
        secret=secret,
    )
    import_session_id = await save_import_session(
        user_id=user_id,
        platform=SourceType.TELEGRAM.value,
        candidates=candidates_payload,
        skipped_count=result.skipped_non_channel_count,
        truncated=result.truncated,
    )
    return TelegramImportVerifyResponse(
        status="completed",
        import_session_id=import_session_id,
        channels_count=len(entries),
        skipped_non_channel_count=result.skipped_non_channel_count,
        session_logged_out=result.session_logged_out,
    )


async def handle_telegram_cancel(*, handshake_id: str, user_id: int, secret: str) -> None:
    await cancel_telegram_import(handshake_id=handshake_id, user_id=user_id, secret=secret)


async def load_import_session_response(
    *,
    import_session_id: str,
    user_id: int,
) -> ImportSessionResponse | None:
    stored = await get_import_session(import_session_id=import_session_id, user_id=user_id)
    if stored is None:
        return None
    return ImportSessionResponse(
        platform=SourceType(stored.platform),
        candidates=[ImportCandidate.model_validate(item) for item in stored.candidates],
        skipped_count=stored.skipped_count,
        expires_in_seconds=stored.expires_in_seconds,
        truncated=stored.truncated,
    )


async def remove_import_session(*, import_session_id: str, user_id: int) -> bool:
    return await delete_import_session(import_session_id=import_session_id, user_id=user_id)
