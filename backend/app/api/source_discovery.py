"""FastAPI-роутер обнаружения источников: каталог, поиск и импорт папок Telegram."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.auth import get_auth_secret, get_optional_current_user, require_registered_user
from app.core.client_ip import extract_client_ip
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.enums import SourceType
from app.models.user import User
from app.schemas.source_discovery import (
    SourceCatalogResponse,
    SourceSearchResponse,
    TelegramFolderRequest,
    TelegramFolderResponse,
)
from app.services.source_discovery.base import (
    enforce_catalog_rate_limit,
    enforce_folder_rate_limit,
    enforce_search_rate_limit,
)
from app.services.source_discovery.service import (
    get_catalog_response,
    import_telegram_folder_response,
    search_sources_response,
)
from app.services.source_discovery.telegram_provider import (
    InvalidTelegramFolderUrlError,
    TelegramDiscoveryFloodWaitError,
    TelegramDiscoveryUnavailableError,
    TelegramFolderNotFoundError,
)
from app.services.source_verification import SourceRateLimitError

router = APIRouter(prefix="/source-discovery", tags=["source-discovery"])


def _rate_limit_response(
    exc: SourceRateLimitError | TelegramDiscoveryFloodWaitError,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(exc.retry_after_seconds)},
        content={
            "detail": str(exc),
            "retry_after_seconds": exc.retry_after_seconds,
        },
    )


@router.get(
    "/catalog",
    response_model=SourceCatalogResponse,
    summary="Курированный каталог стартовых источников",
)
def get_source_catalog(
    request: Request,
    platform: Annotated[SourceType, Query()],
    category: Annotated[str | None, Query(max_length=64)] = None,
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
    session: Annotated[Session, Depends(get_db)] = None,  # type: ignore[assignment]
    settings: Annotated[Settings, Depends(get_settings)] = None,  # type: ignore[assignment]
):
    secret = get_auth_secret()
    user_id = current_user.id if current_user is not None else None
    client_ip = extract_client_ip(request, settings.resolved_trusted_proxy_cidrs)
    try:
        enforce_catalog_rate_limit(user_id=user_id, client_ip=client_ip, settings=settings)
    except SourceRateLimitError as exc:
        return _rate_limit_response(exc)

    if user_id is None and session is not None and session.in_transaction():
        session.rollback()

    return get_catalog_response(
        platform=platform,
        category=category,
        session=session if user_id is not None else None,
        user_id=user_id,
        secret=secret,
    )


@router.get(
    "/search",
    response_model=SourceSearchResponse,
    summary="Поиск публичных источников на выбранной платформе",
)
async def search_source_discovery(
    request: Request,
    platform: Annotated[SourceType, Query()],
    q: Annotated[str, Query(max_length=120)] = "",
    limit: Annotated[int, Query(ge=1, le=25)] = 15,
    current_user: Annotated[User | None, Depends(get_optional_current_user)] = None,
    session: Annotated[Session, Depends(get_db)] = None,  # type: ignore[assignment]
    settings: Annotated[Settings, Depends(get_settings)] = None,  # type: ignore[assignment]
):
    secret = get_auth_secret()
    user_id = current_user.id if current_user is not None else None
    client_ip = extract_client_ip(request, settings.resolved_trusted_proxy_cidrs)
    try:
        await enforce_search_rate_limit(user_id=user_id, client_ip=client_ip, settings=settings)
    except SourceRateLimitError as exc:
        return _rate_limit_response(exc)

    if session is not None and session.in_transaction():
        session.rollback()

    return await search_sources_response(
        platform=platform,
        query=q,
        limit=limit,
        session=session if user_id is not None else None,
        user_id=user_id,
        secret=secret,
        client_ip=client_ip,
        settings=settings,
    )


@router.post(
    "/telegram/folder",
    response_model=TelegramFolderResponse,
    summary="Импорт публичных каналов из расшаренной папки Telegram",
)
async def post_telegram_folder_import(
    payload: TelegramFolderRequest,
    current_user: Annotated[User, Depends(require_registered_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    secret = get_auth_secret()
    try:
        await enforce_folder_rate_limit(user_id=current_user.id, settings=settings)
    except SourceRateLimitError as exc:
        return _rate_limit_response(exc)

    if session.in_transaction():
        session.rollback()

    try:
        return await import_telegram_folder_response(
            url=payload.url,
            user_id=current_user.id,
            session=session,
            secret=secret,
            settings=settings,
        )
    except InvalidTelegramFolderUrlError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except TelegramFolderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except TelegramDiscoveryFloodWaitError as exc:
        return _rate_limit_response(exc)
    except TelegramDiscoveryUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
