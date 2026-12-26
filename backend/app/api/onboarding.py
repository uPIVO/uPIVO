"""FastAPI-роутер однократного первичного запуска контента и гостевого онбординга."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth.tokens import issue_token
from app.core.auth import (
    get_auth_secret,
    get_current_user,
    get_current_user_id,
    get_optional_current_user,
    set_auth_cookie,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.onboarding import (
    GuestOnboardingCompleteRequest,
    GuestOnboardingCompleteResponse,
    InitialRunStatusResponse,
)
from app.services.guest_policy import (
    GuestLiveRunRateLimitError,
    GuestLiveRunsPausedError,
    check_guest_live_run_rate_limit,
    enforce_guest_live_run_policy,
    ensure_guest_live_runs_enabled,
)
from app.services.onboarding_initial_run import (
    GuestOnboardingConflictError,
    InitialRunRetryConflictError,
    TaskDispatcher,
    complete_guest_onboarding,
    complete_onboarding,
    default_task_dispatcher,
    get_initial_run_status,
    retry_initial_run,
)
from app.services.source_parsing import SourceParsingError
from app.services.source_verification import (
    SourceRateLimitError,
    SourceVerificationNotFoundError,
    SourceVerificationUnavailableError,
)
from app.services.user_interests import InvalidInterestError
from app.services.user_sources import InvalidSourceAttachError, SourceQuotaExceededError

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def _guest_paused_response(exc: GuestLiveRunsPausedError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": exc.detail, "code": exc.code},
    )


def _guest_rate_limit_response(exc: GuestLiveRunRateLimitError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(exc.retry_after_seconds)},
        content={
            "detail": exc.detail,
            "code": exc.code,
            "retry_after_seconds": exc.retry_after_seconds,
        },
    )


def _source_rate_limit_response(exc: SourceRateLimitError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(exc.retry_after_seconds)},
        content={
            "detail": str(exc),
            "retry_after_seconds": exc.retry_after_seconds,
        },
    )


def get_task_dispatcher() -> TaskDispatcher:
    """Возвращает функцию постановки фоновой задачи первичного запуска."""
    return default_task_dispatcher


@router.post(
    "/guest-complete",
    response_model=GuestOnboardingCompleteResponse,
    summary="Атомарно завершить гостевой онбординг и запустить первичный прогон",
)
def complete_guest_onboarding_route(
    payload: GuestOnboardingCompleteRequest,
    request: Request,
    response: Response,
    current_user: Annotated[User | None, Depends(get_optional_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    dispatcher: Annotated[TaskDispatcher, Depends(get_task_dispatcher)],
) -> GuestOnboardingCompleteResponse | JSONResponse:
    """Создаёт изолированный гостевой воркспейс (или возвращает replay/активного гостя)."""
    secret = get_auth_secret()
    try:
        result = complete_guest_onboarding(
            db,
            client_key=payload.client_key,
            sources=payload.sources,
            interests=payload.interests,
            current_user=current_user,
            policy_check=lambda: enforce_guest_live_run_policy(request, settings),
            settings=settings,
            dispatcher=dispatcher,
        )
    except SourceQuotaExceededError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "code": exc.code,
                "detail": str(exc),
                "message": str(exc),
            },
        )
    except GuestOnboardingConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=exc.detail,
        ) from exc
    except GuestLiveRunsPausedError as exc:
        return _guest_paused_response(exc)
    except GuestLiveRunRateLimitError as exc:
        return _guest_rate_limit_response(exc)
    except SourceRateLimitError as exc:
        return _source_rate_limit_response(exc)
    except (
        InvalidSourceAttachError,
        InvalidInterestError,
        SourceParsingError,
        SourceVerificationNotFoundError,
    ) as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc
    except SourceVerificationUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    guest_ttl_seconds = settings.guest_retention_days * 86400
    token = issue_token(
        user_id=result.user_id,
        secret=secret,
        ttl_seconds=guest_ttl_seconds,
    )
    if result.issue_cookie:
        set_auth_cookie(
            response,
            token,
            ttl_seconds=guest_ttl_seconds,
            settings=settings,
        )
    response.status_code = status.HTTP_202_ACCEPTED if result.enqueued else status.HTTP_200_OK
    return GuestOnboardingCompleteResponse(
        user_id=result.user_id,
        is_guest=result.is_guest,
        guest_unrestricted_mode=settings.guest_unrestricted_mode,
        token=token,
        token_type="bearer",
        initial_run=result.response,
    )


@router.post(
    "/complete",
    response_model=InitialRunStatusResponse,
    summary="Завершить онбординг и поставить однократный первичный запуск",
)
def complete_onboarding_route(
    user_id: Annotated[int, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    dispatcher: Annotated[TaskDispatcher, Depends(get_task_dispatcher)],
    response: Response,
) -> InitialRunStatusResponse:
    """Фиксирует завершение онбординга и возвращает 202 при новой задаче или 200 иначе."""
    result = complete_onboarding(
        db,
        user_id,
        settings=settings,
        dispatcher=dispatcher,
    )
    response.status_code = status.HTTP_202_ACCEPTED if result.enqueued else status.HTTP_200_OK
    return result.response


@router.get(
    "/initial-run",
    response_model=InitialRunStatusResponse,
    summary="Получить статус первичного запуска текущего пользователя",
)
def get_initial_run_route(
    user_id: Annotated[int, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> InitialRunStatusResponse:
    """Читает сохранённый статус (или not_started без записи в БД)."""
    return get_initial_run_status(db, user_id, settings=settings)


@router.post(
    "/initial-run/retry",
    response_model=InitialRunStatusResponse,
    summary="Повторить завершившийся с ошибкой первичный запуск",
)
def retry_initial_run_route(
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    dispatcher: Annotated[TaskDispatcher, Depends(get_task_dispatcher)],
    response: Response,
) -> InitialRunStatusResponse | JSONResponse:
    """Выполняет ограниченный ручной повтор (202/200) или возвращает 409/429/503."""
    before_mutate = None
    if user.is_guest:
        try:
            ensure_guest_live_runs_enabled(settings)
        except GuestLiveRunsPausedError as exc:
            return _guest_paused_response(exc)
        def _check_guest_quota() -> None:
            check_guest_live_run_rate_limit(request, settings)

        before_mutate = _check_guest_quota

    try:
        result = retry_initial_run(
            db,
            user.id,
            settings=settings,
            dispatcher=dispatcher,
            before_mutate=before_mutate,
        )
    except GuestLiveRunRateLimitError as exc:
        return _guest_rate_limit_response(exc)
    except InitialRunRetryConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=exc.detail,
        ) from exc
    response.status_code = status.HTTP_202_ACCEPTED if result.enqueued else status.HTTP_200_OK
    return result.response
