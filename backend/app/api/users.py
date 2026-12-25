"""Per-user sources and topics.

The path user_id is users.id and must already exist. Each route requires a
Bearer token issued for that same user. This module does not add Firebase or OAuth.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.security import require_same_user
from app.core.auth import get_auth_secret, get_optional_current_user_id
from app.core.client_ip import extract_client_ip
from app.core.config import Settings, get_settings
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
from app.schemas.source_discovery import (
    SourceBatchSyncRequest,
    SourceBatchSyncResponse,
    SourceQuotaResponse,
)
from app.services.source_discovery.tokens import InvalidCandidateTokenError
from app.services.source_parsing import SourceParsingError
from app.services.source_verification import (
    AuthUser,
    GuestIP,
    SourceRateLimitError,
    SourceVerificationNotFoundError,
    SourceVerificationUnavailableError,
    enforce_guest_preview_rate_limit,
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
    SourceQuotaExceededError,
    UnknownSourceLinkError,
    attach_source,
    batch_sync_sources,
    check_source,
    get_source_quota,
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


def _rate_limit_response(exc: SourceRateLimitError | SourceCheckCooldownError) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": str(exc.retry_after_seconds)},
        content={
            "detail": str(exc),
            "retry_after_seconds": exc.retry_after_seconds,
        },
    )


def _quota_exceeded_response(exc: SourceQuotaExceededError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "code": exc.code,
            "detail": str(exc),
            "message": str(exc),
        },
    )


def _duplicate_response(exc: DuplicateSourceLinkError) -> JSONResponse:
    content: dict[str, object] = {"detail": str(exc)}
    if exc.code is not None:
        content["code"] = exc.code
    if exc.existing_source_id is not None:
        content["existing_source_id"] = exc.existing_source_id
    if exc.existing_enabled is not None:
        content["existing_enabled"] = exc.existing_enabled
    return JSONResponse(status_code=409, content=content)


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
    if isinstance(exc, SourceDisabledError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(
        exc,
        InvalidSourceAttachError
        | InvalidTopicError
        | SourceParsingError
        | SourceVerificationNotFoundError,
    ):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, SourceVerificationUnavailableError):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    raise exc


@source_preview_router.post(
    "/preview",
    response_model=SourcePreviewResponse,
    summary="Предпросмотр и валидация ссылки источника",
    description=(
        "Валидирует и канонизирует ссылку источника (telegram, habr, reddit, youtube). "
        "Для публичных Telegram-каналов, Habr и YouTube (@handle, /c/, /user/) выполняет "
        "SSRF-защищённую проверку с кэшированием в Redis. Для чистых гостей действует IP "
        "rate limit и возвращается existing_source_id=null без SQL-запросов; битые "
        "cookie/Bearer отклоняются с 401."
    ),
)
def post_source_preview(
    request: Request,
    payload: SourcePreviewRequest,
    current_user_id: Annotated[int | None, Depends(get_optional_current_user_id)],
    session: Annotated[Session, Depends(get_db)],
):
    try:
        if current_user_id is None:
            client_ip = extract_client_ip(request, get_settings().resolved_trusted_proxy_cidrs)
            enforce_guest_preview_rate_limit(client_ip)
            return preview_source(None, payload.url, actor=GuestIP(client_ip))
        return preview_source(session, payload.url, actor=AuthUser(current_user_id))
    except SourceRateLimitError as exc:
        return _rate_limit_response(exc)
    except (
        InvalidSourceAttachError,
        SourceParsingError,
        SourceVerificationNotFoundError,
        SourceVerificationUnavailableError,
    ) as exc:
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


@sources_router.get(
    "/quota",
    response_model=SourceQuotaResponse,
    summary="Состояние глобальной квоты активных источников",
    description=f"Возвращает active_count, max_active и remaining. {_AUTH}",
)
def get_sources_quota(
    user_id: Annotated[int, Path(ge=1)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SourceQuotaResponse:
    try:
        return get_source_quota(session, user_id, settings=settings)
    except UnknownUserError as exc:
        _raise_http(exc)
        raise


@sources_router.post(
    "/batch-sync",
    response_model=SourceBatchSyncResponse,
    summary="Атомарная синхронизация источников по candidate_token",
    description=(
        "Сначала отключает detach_source_ids, затем проверяет глобальную квоту "
        f"и подключает подписанные candidate_token. {_AUTH}"
    ),
)
def post_sources_batch_sync(
    user_id: Annotated[int, Path(ge=1)],
    payload: SourceBatchSyncRequest,
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    secret = get_auth_secret()
    try:
        return batch_sync_sources(
            session,
            user_id,
            attach_tokens=payload.attach_tokens,
            detach_source_ids=payload.detach_source_ids,
            secret=secret,
            settings=settings,
        )
    except InvalidCandidateTokenError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SourceQuotaExceededError as exc:
        return _quota_exceeded_response(exc)
    except (UnknownUserError, InvalidSourceAttachError) as exc:
        _raise_http(exc)
        raise


@sources_router.post(
    "",
    response_model=SourceLinkResponse,
    status_code=201,
    summary="Подключить источник",
    description=(
        "Валидирует, проверяет и подключает общий источник через user_sources. "
        "При повторной подписке возвращает 409 Conflict со структурированными полями. "
        f"{_AUTH}"
    ),
)
def post_source(
    user_id: Annotated[int, Path(ge=1)],
    payload: SourceAttachRequest,
    session: Annotated[Session, Depends(get_db)],
):
    try:
        body, _created = attach_source(session, user_id, payload.type, payload.url, payload.name)
    except DuplicateSourceLinkError as exc:
        return _duplicate_response(exc)
    except SourceQuotaExceededError as exc:
        return _quota_exceeded_response(exc)
    except SourceRateLimitError as exc:
        return _rate_limit_response(exc)
    except (
        UnknownUserError,
        InvalidSourceAttachError,
        SourceParsingError,
        SourceVerificationNotFoundError,
        SourceVerificationUnavailableError,
    ) as exc:
        _raise_http(exc)
        raise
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
):
    try:
        return update_source(
            session,
            user_id,
            source_id,
            enabled=payload.enabled,
            url=payload.url,
            name=payload.name,
        )
    except DuplicateSourceLinkError as exc:
        return _duplicate_response(exc)
    except SourceQuotaExceededError as exc:
        return _quota_exceeded_response(exc)
    except SourceRateLimitError as exc:
        return _rate_limit_response(exc)
    except (
        UnknownUserError,
        UnknownSourceLinkError,
        InvalidSourceAttachError,
        SourceParsingError,
        SourceVerificationNotFoundError,
        SourceVerificationUnavailableError,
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
        return _rate_limit_response(exc)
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
