"""FastAPI router for user news digests."""

import logging
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.security import check_user, require_query_user
from app.core.auth import get_current_user_id
from app.db.session import get_db
from app.models.enums import DigestType
from app.schemas.digest import (
    DigestCreateRequest,
    DigestDetailResponse,
    DigestFavoriteUpdateRequest,
    DigestListItem,
    DigestSettingsResponse,
    DigestSettingsUpdateRequest,
    DigestToggleFavoriteResponse,
)
from app.services.digest import DigestFolderNotFoundError, DigestService
from app.services.users import UnknownUserError

router = APIRouter(prefix="/digests", tags=["Digests"])
logger = logging.getLogger(__name__)


@router.post(
    "/generate",
    response_model=DigestDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Сгенерировать дайджест по запросу пользователя",
)
def generate_digest(
    request: DigestCreateRequest,
    current_user_id: Annotated[int, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
):
    """
    Генерирует дайджест за выбранный период (по умолчанию 24 часа):
    - Тип: общий (`general`) или тематический (`topic`).
    - Исключает дубли из прошлых дайджестов пользователя,
      если публикация с тех пор не обновлялась.
    - Ранжирует материалы по важности (`importance_score`).
    - Формирует кликабельную плашку с названием за дату/время и сохраняет результат в БД.
    - Автоматически подчищает старые дайджесты старше 3 дней (кроме избранных).
    """
    check_user(request.user_id, current_user_id)
    if request.type == DigestType.TOPIC and not (request.topic and request.topic.strip()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Для тематического дайджеста необходимо указать тему (topic)",
        )

    service = DigestService(db)
    try:
        return service.generate_digest(request)
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc


@router.get(
    "/settings",
    response_model=DigestSettingsResponse,
    summary="Получить настройки генерации дайджестов",
)
def get_digest_settings(
    current_user_id: Annotated[int, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[int | None, Query(description="ID пользователя", ge=1)] = None,
):
    """
    Возвращает настройки сбора дайджестов (период в часах и лимит инфоповодов).
    """
    target_user_id = user_id if user_id is not None else current_user_id
    check_user(target_user_id, current_user_id)
    service = DigestService(db)
    try:
        return service.get_settings(target_user_id)
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc


@router.put(
    "/settings",
    response_model=DigestSettingsResponse,
    summary="Обновить настройки генерации дайджестов",
)
def update_digest_settings(
    request: DigestSettingsUpdateRequest,
    current_user_id: Annotated[int, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[int | None, Query(description="ID пользователя", ge=1)] = None,
):
    """
    Сохраняет настройки сбора дайджестов пользователя (period_hours, max_items).
    """
    target_user_id = user_id if user_id is not None else current_user_id
    check_user(target_user_id, current_user_id)
    service = DigestService(db)
    try:
        return service.update_settings(target_user_id, request)
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc


@router.get(
    "",
    dependencies=[Depends(require_query_user)],
    response_model=list[DigestListItem],
    summary="Получить список плашек дайджестов пользователя",
)
def list_digests(
    user_id: Annotated[int, Query(description="ID пользователя", ge=1)],
    db: Annotated[Session, Depends(get_db)],
    type: Annotated[DigestType | None, Query(description="Фильтр: general или topic")] = None,
    only_favorites: Annotated[bool, Query(description="Только сохранённые в избранное")] = False,
):
    """
    Возвращает список кликабельных плашек дайджестов для вкладки «Дайджесты»:
    - Название и дата/время сборки (например, 'Дайджест за 18.10.2026 19:30')
    - Краткое превью
    - Количество материалов
    - Флаг избранного
    """
    service = DigestService(db)
    try:
        return service.list_user_digests(
            user_id=user_id,
            digest_type=type,
            only_favorites=only_favorites,
        )
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc


@router.get(
    "/{digest_id}",
    dependencies=[Depends(require_query_user)],
    response_model=DigestDetailResponse,
    summary="Получить развернутый дайджест при клике на плашку",
)
def get_digest_detail(
    digest_id: int,
    user_id: Annotated[int, Query(description="ID пользователя", ge=1)],
    db: Annotated[Session, Depends(get_db)],
):
    """
    Возвращает полный текст дайджеста и все публикации, вошедшие в него:
    - Заголовок и вводная сводка
    - Список публикаций с исходными названиями, ссылками на оригиналы и источниками
    """
    service = DigestService(db)
    try:
        digest = service.get_digest_detail(user_id, digest_id)
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc
    if not digest:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Дайджест с ID {digest_id} не найден",
        )
    return digest


@router.delete(
    "/{digest_id}",
    dependencies=[Depends(require_query_user)],
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить дайджест",
)
def delete_digest(
    digest_id: int,
    user_id: Annotated[int, Query(description="ID пользователя", ge=1)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Удаляет собственный дайджест пользователя."""
    service = DigestService(db)
    try:
        deleted = service.delete_digest(user_id, digest_id)
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Дайджест с ID {digest_id} не найден",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/{digest_id}/favorite",
    dependencies=[Depends(require_query_user)],
    response_model=DigestToggleFavoriteResponse,
    summary="Добавить дайджест в избранное / убрать из избранного",
)
def toggle_favorite(
    digest_id: int,
    user_id: Annotated[int, Query(description="ID пользователя", ge=1)],
    db: Annotated[Session, Depends(get_db)],
    payload: Annotated[DigestFavoriteUpdateRequest | None, Body()] = None,
):
    """
    Переключает флаг избранного или задаёт is_favorite / folder_id.
    Дайджесты в избранном НЕ удаляются по истечении 3 дней.
    """
    service = DigestService(db)
    try:
        result = service.toggle_favorite(user_id, digest_id, payload=payload)
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc
    except DigestFolderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Папка не найдена",
        ) from exc
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Дайджест с ID {digest_id} не найден",
        )
    is_fav, folder_id = result
    msg = (
        "Дайджест сохранён в избранное и не будет удален через 3 дня"
        if is_fav
        else "Дайджест удалён из избранного"
    )
    return DigestToggleFavoriteResponse(
        id=digest_id,
        is_favorite=is_fav,
        folder_id=folder_id,
        message=msg,
    )
