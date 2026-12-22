"""FastAPI-роутер ручного персонального запуска обновления ленты."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.pipeline import ManualRunErrorPayload, ManualRunStatusResponse
from app.services.manual_pipeline_run import (
    ManualRunBlockedError,
    ManualRunTaskDispatcher,
    default_manual_task_dispatcher,
    get_manual_run_status,
    trigger_manual_run,
)

router = APIRouter(prefix="/pipeline", tags=["pipeline"])


def require_registered_user_id(
    user: Annotated[User, Depends(get_current_user)],
) -> int:
    """Возвращает user_id зарегистрированного пользователя; гостям возвращает 403."""
    if user.is_guest:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Ручное обновление ленты доступно только после регистрации.",
        )
    return user.id


def get_manual_task_dispatcher() -> ManualRunTaskDispatcher:
    """Возвращает функцию постановки фоновой задачи ручного обновления ленты."""
    return default_manual_task_dispatcher


@router.get(
    "/manual-run",
    response_model=ManualRunStatusResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Доступно только после регистрации"},
    },
    summary="Получить статус и доступность ручного обновления ленты",
)
def get_manual_run_route(
    user_id: Annotated[int, Depends(require_registered_user_id)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ManualRunStatusResponse:
    """Возвращает последний ручной запуск, cooldown и дневную квоту (read-only к сбору/AI)."""
    return get_manual_run_status(db, user_id, settings=settings)


@router.post(
    "/manual-run",
    response_model=ManualRunStatusResponse,
    responses={
        status.HTTP_202_ACCEPTED: {"model": ManualRunStatusResponse},
        status.HTTP_200_OK: {"model": ManualRunStatusResponse},
        status.HTTP_403_FORBIDDEN: {"description": "Доступно только после регистрации"},
        status.HTTP_409_CONFLICT: {"model": ManualRunErrorPayload},
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ManualRunErrorPayload},
    },
    summary="Запустить ручное персональное обновление ленты",
)
def trigger_manual_run_route(
    user_id: Annotated[int, Depends(require_registered_user_id)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    dispatcher: Annotated[ManualRunTaskDispatcher, Depends(get_manual_task_dispatcher)],
    response: Response,
) -> ManualRunStatusResponse | JSONResponse:
    """Ставит персональное обновление в очередь (202/200) или возвращает 409/429."""
    try:
        result = trigger_manual_run(
            db,
            user_id,
            settings=settings,
            dispatcher=dispatcher,
        )
    except ManualRunBlockedError as exc:
        headers: dict[str, str] = {}
        if exc.retry_after_seconds is not None:
            headers["Retry-After"] = str(exc.retry_after_seconds)
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.payload.model_dump(mode="json"),
            headers=headers,
        )
    response.status_code = status.HTTP_202_ACCEPTED if result.enqueued else status.HTTP_200_OK
    return result.response
