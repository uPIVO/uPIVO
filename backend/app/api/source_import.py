"""FastAPI-роутер эфемерного импорта подписок (013-account-subscription-import)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.auth import get_auth_secret, require_registered_user
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.source_import import (
    ImportSessionResponse,
    OAuthCompleteRequest,
    OAuthCompleteResponse,
    OAuthImportPlatform,
    OAuthStartRequest,
    OAuthStartResponse,
    SourceImportCapabilities,
    TelegramImportCancelRequest,
    TelegramImportStartRequest,
    TelegramImportStartResponse,
    TelegramImportVerifyCodeRequest,
    TelegramImportVerifyPasswordRequest,
    TelegramImportVerifyResponse,
)
from app.services.source_import.oauth_providers import (
    OAuthProviderNotConfiguredError,
    OAuthProviderRequestError,
)
from app.services.source_import.service import (
    complete_oauth_import,
    enforce_oauth_start_rate_limit,
    enforce_telegram_start_rate_limit,
    get_capabilities,
    handle_telegram_cancel,
    handle_telegram_start,
    handle_telegram_verify_code,
    handle_telegram_verify_password,
    load_import_session_response,
    remove_import_session,
    start_oauth_import,
)
from app.services.source_import.sessions import ImportSessionUnavailableError
from app.services.source_import.telegram_import import (
    TelegramImportAuthError,
    TelegramImportDisabledError,
    TelegramImportFloodWaitError,
    TelegramImportHandshakeError,
)
from app.services.source_verification import SourceRateLimitError

router = APIRouter(prefix="/source-import", tags=["source-import"])


def _rate_limit_response(
    exc: SourceRateLimitError | TelegramImportFloodWaitError,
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
    "/capabilities",
    response_model=SourceImportCapabilities,
    summary="Доступные провайдеры эфемерного импорта подписок",
)
def get_source_import_capabilities(
    _current_user: Annotated[User, Depends(require_registered_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SourceImportCapabilities:
    return get_capabilities(settings)


@router.post(
    "/{platform}/oauth/start",
    response_model=OAuthStartResponse,
    summary="Начать OAuth2-авторизацию для импорта подписок",
)
async def post_oauth_start(
    platform: OAuthImportPlatform,
    payload: OAuthStartRequest,
    current_user: Annotated[User, Depends(require_registered_user)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    try:
        enforce_oauth_start_rate_limit(user_id=current_user.id, settings=settings)
    except SourceRateLimitError as exc:
        return _rate_limit_response(exc)

    try:
        authorize_url = await start_oauth_import(
            platform=platform,
            user_id=current_user.id,
            return_to=payload.return_to,
            settings=settings,
        )
    except OAuthProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except ImportSessionUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    return OAuthStartResponse(authorize_url=authorize_url)


@router.post(
    "/{platform}/oauth/complete",
    response_model=OAuthCompleteResponse,
    summary="Завершить OAuth2-импорт подписок и сохранить кандидатов в Redis",
)
async def post_oauth_complete(
    platform: OAuthImportPlatform,
    payload: OAuthCompleteRequest,
    current_user: Annotated[User, Depends(require_registered_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    secret = get_auth_secret()
    if session.in_transaction():
        session.rollback()

    try:
        result = await complete_oauth_import(
            platform=platform,
            code=payload.code,
            state=payload.state,
            user_id=current_user.id,
            session=session,
            secret=secret,
            settings=settings,
        )
    except OAuthProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except OAuthProviderRequestError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except ImportSessionUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Сессия авторизации не найдена или истекла. Попробуйте подключить аккаунт снова."
            ),
        )
    return result


@router.post(
    "/telegram/start",
    response_model=TelegramImportStartResponse,
    summary="Начать одноразовый вход в Telegram для импорта публичных каналов",
)
async def post_telegram_start(
    payload: TelegramImportStartRequest,
    current_user: Annotated[User, Depends(require_registered_user)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    secret = get_auth_secret()
    try:
        enforce_telegram_start_rate_limit(user_id=current_user.id, settings=settings)
    except SourceRateLimitError as exc:
        return _rate_limit_response(exc)

    try:
        handshake_id = await handle_telegram_start(
            phone=payload.phone,
            user_id=current_user.id,
            secret=secret,
            settings=settings,
        )
    except TelegramImportDisabledError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except TelegramImportFloodWaitError as exc:
        return _rate_limit_response(exc)
    except (ValueError, TelegramImportAuthError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ImportSessionUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    return TelegramImportStartResponse(handshake_id=handshake_id)


@router.post(
    "/telegram/verify-code",
    response_model=TelegramImportVerifyResponse,
    summary="Подтвердить код входа Telegram",
)
async def post_telegram_verify_code(
    payload: TelegramImportVerifyCodeRequest,
    current_user: Annotated[User, Depends(require_registered_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    secret = get_auth_secret()
    if session.in_transaction():
        session.rollback()

    try:
        return await handle_telegram_verify_code(
            handshake_id=payload.handshake_id,
            phone=payload.phone,
            code=payload.code,
            user_id=current_user.id,
            session=session,
            secret=secret,
            settings=settings,
        )
    except TelegramImportDisabledError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except TelegramImportFloodWaitError as exc:
        return _rate_limit_response(exc)
    except TelegramImportHandshakeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except TelegramImportAuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ImportSessionUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.post(
    "/telegram/verify-password",
    response_model=TelegramImportVerifyResponse,
    summary="Подтвердить облачный пароль 2FA Telegram",
)
async def post_telegram_verify_password(
    payload: TelegramImportVerifyPasswordRequest,
    current_user: Annotated[User, Depends(require_registered_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    secret = get_auth_secret()
    if session.in_transaction():
        session.rollback()

    try:
        return await handle_telegram_verify_password(
            handshake_id=payload.handshake_id,
            password=payload.password,
            user_id=current_user.id,
            session=session,
            secret=secret,
            settings=settings,
        )
    except TelegramImportDisabledError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except TelegramImportFloodWaitError as exc:
        return _rate_limit_response(exc)
    except (TelegramImportHandshakeError, TelegramImportAuthError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ImportSessionUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.post(
    "/telegram/cancel",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Отменить одноразовый вход в Telegram и удалить handshake",
)
async def post_telegram_cancel(
    payload: TelegramImportCancelRequest,
    current_user: Annotated[User, Depends(require_registered_user)],
) -> Response:
    secret = get_auth_secret()
    await handle_telegram_cancel(
        handshake_id=payload.handshake_id,
        user_id=current_user.id,
        secret=secret,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/sessions/{import_session_id}",
    response_model=ImportSessionResponse,
    summary="Получить кандидатов из временной Redis-сессии импорта",
)
async def get_import_session_endpoint(
    import_session_id: str,
    current_user: Annotated[User, Depends(require_registered_user)],
) -> ImportSessionResponse:
    response = await load_import_session_response(
        import_session_id=import_session_id,
        user_id=current_user.id,
    )
    if response is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Сессия импорта не найдена или истекла.",
        )
    return response


@router.delete(
    "/sessions/{import_session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить временную Redis-сессию импорта",
)
async def delete_import_session_endpoint(
    import_session_id: str,
    current_user: Annotated[User, Depends(require_registered_user)],
) -> Response:
    deleted = await remove_import_session(
        import_session_id=import_session_id,
        user_id=current_user.id,
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Сессия импорта не найдена или истекла.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
