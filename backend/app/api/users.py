"""Per-user sources and topics.

The path user_id is users.id and must already exist. Each route requires a
Bearer token issued for that same user. This module does not add Firebase or OAuth.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.security import require_same_user
from app.core.auth import get_current_user_id
from app.db.session import get_db
from app.schemas.catalog import (
    SourceAttachRequest,
    SourceLinkResponse,
    SourcePreviewRequest,
    SourcePreviewResponse,
    SourceUpdateRequest,
    TopicCreateRequest,
    TopicItemRequest,
    TopicResponse,
    TopicUpdateRequest,
)
from app.services.topics import (
    InvalidTopicError,
    TopicItemNotLinkedError,
    UnknownFeedItemError,
    UnknownTopicError,
    attach_feed_item,
    create_topic,
    delete_topic,
    detach_feed_item,
    list_topics,
    update_topic,
)
from app.services.user_sources import (
    DuplicateSourceLinkError,
    InvalidSourceAttachError,
    SourceCheckCooldownError,
    SourceDisabledError,
    UnknownSourceLinkError,
    attach_source,
    check_source,
    list_sources,
    preview_source,
    unlink_source,
    update_source,
)
from app.services.users import UnknownUserError

_AUTH = "Нужен Bearer-токен этого user_id. Чужой токен — 403."

source_preview_router = APIRouter(
    prefix="/sources",
    tags=["sources"],
    dependencies=[Depends(get_current_user_id)],
)
sources_router = APIRouter(
    prefix="/users/{user_id}/sources",
    tags=["sources"],
    dependencies=[Depends(require_same_user)],
)
topics_router = APIRouter(
    prefix="/users/{user_id}/topics",
    tags=["topics"],
    dependencies=[Depends(require_same_user)],
)


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, UnknownUserError):
        raise HTTPException(status_code=404, detail="Unknown user") from exc
    if isinstance(exc, UnknownSourceLinkError):
        raise HTTPException(status_code=404, detail="Unknown source") from exc
    if isinstance(exc, UnknownTopicError):
        raise HTTPException(status_code=404, detail="Unknown topic") from exc
    if isinstance(exc, UnknownFeedItemError):
        raise HTTPException(status_code=404, detail="Unknown feed item") from exc
    if isinstance(exc, TopicItemNotLinkedError):
        raise HTTPException(status_code=404, detail="Feed item is not in this topic") from exc
    if isinstance(exc, DuplicateSourceLinkError | SourceDisabledError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, InvalidSourceAttachError | InvalidTopicError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


@source_preview_router.post(
    "/preview",
    response_model=SourcePreviewResponse,
    summary="Предпросмотр и валидация ссылки источника",
    description=(
        "Локально разбирает URL без внешних HTTP-запросов, определяет платформу "
        "(telegram, habr, reddit, youtube) и ищет существующий источник в базе."
    ),
)
def post_source_preview(
    payload: SourcePreviewRequest,
    session: Annotated[Session, Depends(get_db)],
) -> SourcePreviewResponse:
    try:
        return preview_source(session, payload.url)
    except InvalidSourceAttachError as exc:
        _raise_http(exc)
        raise


@sources_router.get(
    "",
    response_model=list[SourceLinkResponse],
    summary="Список источников пользователя",
    description=f"Связи user_sources, включая выключенные. {_AUTH}",
)
def get_sources(
    user_id: Annotated[int, Path(ge=1)],
    session: Annotated[Session, Depends(get_db)],
) -> list[SourceLinkResponse]:
    try:
        return list_sources(session, user_id)
    except UnknownUserError as exc:
        _raise_http(exc)
        raise


@sources_router.post(
    "",
    response_model=SourceLinkResponse,
    status_code=201,
    summary="Подключить источник",
    description=(
        "Ищет или создаёт одну общую строку sources и включает её через user_sources. "
        "Для YouTube достаточно URL канала с id UC…. Канал при этом не скачивается. "
        f"{_AUTH}"
    ),
)
def post_source(
    user_id: Annotated[int, Path(ge=1)],
    payload: SourceAttachRequest,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> SourceLinkResponse:
    try:
        body, created = attach_source(session, user_id, payload.type, payload.url, payload.name)
    except (UnknownUserError, InvalidSourceAttachError) as exc:
        _raise_http(exc)
        raise
    if not created:
        response.status_code = 200
    return body


@sources_router.patch(
    "/{source_id}",
    response_model=SourceLinkResponse,
    summary="Обновить источник пользователя",
    description=(
        f"Меняет enabled, ссылку (url) и/или отображаемое название (name). {_AUTH}"
    ),
)
def patch_source(
    user_id: Annotated[int, Path(ge=1)],
    source_id: Annotated[int, Path(ge=1)],
    payload: SourceUpdateRequest,
    session: Annotated[Session, Depends(get_db)],
) -> SourceLinkResponse:
    try:
        return update_source(
            session,
            user_id,
            source_id,
            enabled=payload.enabled,
            url=payload.url,
            name=payload.name,
        )
    except (
        UnknownUserError,
        UnknownSourceLinkError,
        DuplicateSourceLinkError,
        InvalidSourceAttachError,
    ) as exc:
        _raise_http(exc)
        raise


@sources_router.post(
    "/{source_id}/check",
    response_model=SourceLinkResponse,
    summary="Повторная проверка источника",
    description=(
        "Запускает неблокирующую повторную проверку источника с ограничением "
        f"частоты 1 раз в 60 секунд (429 Retry-After). {_AUTH}"
    ),
)
def post_source_check(
    user_id: Annotated[int, Path(ge=1)],
    source_id: Annotated[int, Path(ge=1)],
    session: Annotated[Session, Depends(get_db)],
):
    try:
        return check_source(session, user_id, source_id)
    except SourceCheckCooldownError as exc:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(exc.retry_after_seconds)},
            content={
                "detail": str(exc),
                "retry_after_seconds": exc.retry_after_seconds,
            },
        )
    except (UnknownUserError, UnknownSourceLinkError, SourceDisabledError) as exc:
        _raise_http(exc)
        raise


@sources_router.delete(
    "/{source_id}",
    status_code=204,
    summary="Отключить источник от пользователя",
    description=f"Удаляет только user_sources; общие Source и FeedItem остаются. {_AUTH}",
)
def delete_source(
    user_id: Annotated[int, Path(ge=1)],
    source_id: Annotated[int, Path(ge=1)],
    session: Annotated[Session, Depends(get_db)],
) -> Response:
    try:
        unlink_source(session, user_id, source_id)
    except (UnknownUserError, UnknownSourceLinkError) as exc:
        _raise_http(exc)
    return Response(status_code=204)


@topics_router.get(
    "",
    response_model=list[TopicResponse],
    summary="Список тем пользователя",
    description=(
        "Папки folders классифицируют общую ленту. В ответе только id публикаций, "
        f"без копии feed_items. {_AUTH}"
    ),
)
def get_topics(
    user_id: Annotated[int, Path(ge=1)],
    session: Annotated[Session, Depends(get_db)],
) -> list[TopicResponse]:
    try:
        return list_topics(session, user_id)
    except UnknownUserError as exc:
        _raise_http(exc)
        raise


@topics_router.post(
    "",
    response_model=TopicResponse,
    status_code=201,
    summary="Создать тему",
    description=f"Создаёт папку пользователя. Это не избранное и не отдельная лента. {_AUTH}",
)
def post_topic(
    user_id: Annotated[int, Path(ge=1)],
    payload: TopicCreateRequest,
    session: Annotated[Session, Depends(get_db)],
) -> TopicResponse:
    try:
        return create_topic(session, user_id, payload.name, payload.description, payload.parent_id)
    except (UnknownUserError, UnknownTopicError, InvalidTopicError) as exc:
        _raise_http(exc)
        raise


@topics_router.patch(
    "/{topic_id}",
    response_model=TopicResponse,
    summary="Переименовать тему",
    description=f"Меняет название или описание папки. {_AUTH}",
)
def patch_topic(
    user_id: Annotated[int, Path(ge=1)],
    topic_id: Annotated[int, Path(ge=1)],
    payload: TopicUpdateRequest,
    session: Annotated[Session, Depends(get_db)],
) -> TopicResponse:
    try:
        return update_topic(
            session,
            user_id,
            topic_id,
            name=payload.name,
            description=payload.description,
            update_description="description" in payload.model_fields_set,
        )
    except (UnknownUserError, UnknownTopicError, InvalidTopicError) as exc:
        _raise_http(exc)
        raise


@topics_router.post(
    "/{topic_id}/items",
    response_model=TopicResponse,
    status_code=201,
    summary="Положить публикацию в тему",
    description=(
        "Добавляет связь feed_item_folders. Публикация остаётся в общей таблице feed_items. "
        f"{_AUTH}"
    ),
)
def post_topic_item(
    user_id: Annotated[int, Path(ge=1)],
    topic_id: Annotated[int, Path(ge=1)],
    payload: TopicItemRequest,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> TopicResponse:
    try:
        body, created = attach_feed_item(session, user_id, topic_id, payload.feed_item_id)
    except (UnknownUserError, UnknownTopicError, UnknownFeedItemError) as exc:
        _raise_http(exc)
        raise
    if not created:
        response.status_code = 200
    return body


@topics_router.delete(
    "/{topic_id}",
    status_code=204,
    summary="Удалить тему (папку)",
    description=(
        "Удаляет папку пользователя. Связанные материалы в избранном и дайджесты "
        f"сохраняются в группе «Без папки» (folder_id = null). {_AUTH}"
    ),
)
def delete_topic_route(
    user_id: Annotated[int, Path(ge=1)],
    topic_id: Annotated[int, Path(ge=1)],
    session: Annotated[Session, Depends(get_db)],
) -> Response:
    try:
        delete_topic(session, user_id, topic_id)
    except (UnknownUserError, UnknownTopicError) as exc:
        _raise_http(exc)
    return Response(status_code=204)


@topics_router.delete(
    "/{topic_id}/items/{feed_item_id}",
    status_code=204,
    summary="Убрать публикацию из темы",
    description=f"Удаляет только связь feed_item_folders. {_AUTH}",
)
def delete_topic_item(
    user_id: Annotated[int, Path(ge=1)],
    topic_id: Annotated[int, Path(ge=1)],
    feed_item_id: Annotated[int, Path(ge=1)],
    session: Annotated[Session, Depends(get_db)],
) -> Response:
    try:
        detach_feed_item(session, user_id, topic_id, feed_item_id)
    except (UnknownUserError, UnknownTopicError, TopicItemNotLinkedError) as exc:
        _raise_http(exc)
    return Response(status_code=204)
