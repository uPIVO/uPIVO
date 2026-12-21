"""FastAPI-роутер однократного первичного запуска контента после онбординга."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_user_id
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.onboarding import InitialRunStatusResponse
from app.services.onboarding_initial_run import (
    InitialRunRetryConflictError,
    TaskDispatcher,
    complete_onboarding,
    default_task_dispatcher,
    get_initial_run_status,
    retry_initial_run,
)

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def get_task_dispatcher() -> TaskDispatcher:
    """Возвращает функцию постановки фоновой задачи первичного запуска."""
    return default_task_dispatcher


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
    user_id: Annotated[int, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    dispatcher: Annotated[TaskDispatcher, Depends(get_task_dispatcher)],
    response: Response,
) -> InitialRunStatusResponse:
    """Выполняет ограниченный ручной повтор (202/200) или возвращает 409 при конфликте."""
    try:
        result = retry_initial_run(
            db,
            user_id,
            settings=settings,
            dispatcher=dispatcher,
        )
    except InitialRunRetryConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=exc.detail,
        ) from exc
    response.status_code = status.HTTP_202_ACCEPTED if result.enqueued else status.HTTP_200_OK
    return result.response
