"""FastAPI router for user news feed, SSE streams, and detailed publication view."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack, contextmanager
from typing import Annotated, Any

import fastapi.sse as fastapi_sse
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.sse import EventSourceResponse, ServerSentEvent, format_sse_event
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.api.security import require_query_user
from app.core.auth import authenticate_request, security
from app.core.redis import item_events_channel, subscribe_channels, user_events_channel
from app.db.session import get_db
from app.models.enums import SourceType
from app.schemas.feed import FeedItemDetail, PaginatedFeedResponse
from app.services.feed import FeedService, get_visible_item_event_targets
from app.services.users import UnknownUserError

router = APIRouter(prefix="/feed", tags=["News Feed"])
logger = logging.getLogger(__name__)

_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
}
_SSE_UNAVAILABLE_DETAIL = "Поток обновлений временно недоступен"
# Короткий таймаут ожидания позволяет быстро реагировать на отключение клиента,
# сохраняя отправку SSE keep-alive (: ping) строго по интервалу fastapi_sse._PING_INTERVAL.
_SSE_DISCONNECT_POLL_SECONDS = 1.0


@contextmanager
def _short_lived_db(request: Request) -> Iterator[Session]:
    """Открывает короткоживущую сессию БД (уважая overrides) и закрывает её до старта SSE."""
    provider = request.app.dependency_overrides.get(get_db, get_db)
    resource = provider()
    if isinstance(resource, Iterator):
        session = next(resource)
        try:
            yield session
        finally:
            try:
                next(resource)
            except StopIteration:
                pass
            else:
                resource.close()
    else:
        yield resource


def _format_pubsub_message(raw_data: Any) -> bytes | None:
    """Преобразует JSON-сообщение из Redis Pub/Sub в SSE-кадр; битые пакеты пропускает."""
    if isinstance(raw_data, bytes):
        try:
            text = raw_data.decode("utf-8")
        except UnicodeDecodeError:
            logger.warning("Пропущено SSE-сообщение Redis с некорректной UTF-8 кодировкой")
            return None
    elif isinstance(raw_data, str):
        text = raw_data
    else:
        logger.warning(
            "Пропущено SSE-сообщение Redis неожиданного типа: %s",
            type(raw_data).__name__,
        )
        return None

    try:
        envelope = json.loads(text)
    except (TypeError, ValueError):
        logger.warning("Пропущено невалидное JSON-сообщение Redis Pub/Sub")
        return None

    if not isinstance(envelope, dict):
        return None
    event_name = envelope.get("event")
    payload = envelope.get("data")
    if not isinstance(event_name, str) or not event_name or not isinstance(payload, dict):
        return None

    try:
        sse_event = ServerSentEvent(event=event_name, data=payload)
    except ValidationError:
        logger.warning("Пропущено SSE-событие с некорректным именем: %r", event_name)
        return None

    return format_sse_event(
        data_str=json.dumps(sse_event.data, ensure_ascii=False, separators=(",", ":")),
        event=sse_event.event,
    )


async def _open_sse_stream(request: Request, *channels: str) -> EventSourceResponse:
    """Подключается к Redis Pub/Sub до отправки 200 OK и возвращает поток EventSourceResponse."""
    exit_stack = AsyncExitStack()
    try:
        pubsub = await exit_stack.enter_async_context(subscribe_channels(*channels))
    except (RedisError, OSError, TimeoutError) as exc:
        await exit_stack.aclose()
        logger.warning("Redis Pub/Sub недоступен для SSE-каналов %s: %s", channels, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_SSE_UNAVAILABLE_DETAIL,
        ) from exc

    async def _event_stream() -> AsyncIterator[bytes]:
        last_activity = time.monotonic()
        try:
            while True:
                if await request.is_disconnected():
                    break
                ping_interval = fastapi_sse._PING_INTERVAL
                elapsed = time.monotonic() - last_activity
                wait_timeout = min(_SSE_DISCONNECT_POLL_SECONDS, max(0.01, ping_interval - elapsed))
                try:
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True,
                        timeout=wait_timeout,
                    )
                except (RedisError, OSError) as exc:
                    logger.warning("Соединение с Redis Pub/Sub прервано (%s): %s", channels, exc)
                    break

                if message is None:
                    now = time.monotonic()
                    if now - last_activity >= ping_interval:
                        last_activity = now
                        yield fastapi_sse.KEEPALIVE_COMMENT
                    continue

                if message.get("type") != "message":
                    continue

                encoded = _format_pubsub_message(message.get("data"))
                if encoded is not None:
                    last_activity = time.monotonic()
                    yield encoded
        except asyncio.CancelledError:
            raise
        finally:
            await exit_stack.aclose()

    return EventSourceResponse(_event_stream(), headers=_SSE_HEADERS)


@router.get(
    "",
    response_model=PaginatedFeedResponse,
    dependencies=[Depends(require_query_user)],
    summary="Получение персональной ленты новостей пользователя",
)
def get_user_feed(
    user_id: Annotated[int, Query(description="Идентификатор пользователя", ge=1)],
    db: Annotated[Session, Depends(get_db)],
    source_type: Annotated[
        list[SourceType] | None,
        Query(
            description=(
                "Фильтр по типу источника (повторяемый параметр: "
                "?source_type=habr&source_type=telegram)"
            )
        ),
    ] = None,
    source_id: Annotated[
        list[int] | None,
        Query(
            description="Фильтр по ID источника (можно повторять: ?source_id=1&source_id=4)"
        ),
    ] = None,
    q: Annotated[
        str | None,
        Query(
            max_length=200,
            description=(
                "Поиск подстроки без учёта регистра по заголовку, саммари, тексту, "
                "кластеру и названию источника"
            ),
        ),
    ] = None,
    topic: Annotated[
        str | None,
        Query(description="Фильтр по тематике/тегам (поиск по ключевым словам и тегам)"),
    ] = None,
    limit: Annotated[
        int,
        Query(description="Количество записей на страницу", ge=1, le=100),
    ] = 20,
    offset: Annotated[
        int,
        Query(description="Смещение пагинации", ge=0),
    ] = 0,
):
    """
    Возвращает персонализированную новостную ленту пользователя:
    - Посты из всех подключенных пользователем источников
    - Заголовок поста с исходным регистром
    - Краткое изложение (AI Summary или превью)
    - Время и дата публикации
    - Источник публикации
    - Возможность фильтрации по источнику (`source_type`) и теме (`topic`)
    """
    if source_id and any(sid < 1 for sid in source_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Идентификаторы source_id должны быть положительными числами",
        )
    feed_service = FeedService(db)
    try:
        return feed_service.get_user_feed(
            user_id=user_id,
            source_type=source_type,
            source_ids=source_id,
            q=q,
            topic=topic,
            limit=limit,
            offset=offset,
        )
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc


# ВАЖНО: статический маршрут /stream объявлен до /{item_id}, чтобы FastAPI не пытался
# распарсить "stream" как целочисленный идентификатор публикации.
@router.get(
    "/stream",
    summary="SSE-поток готовых карточек и статуса персонального запуска ленты",
    responses={
        200: {"content": {"text/event-stream": {}}},
        401: {"description": "Пользователь не аутентифицирован"},
        503: {"description": "Поток обновлений временно недоступен"},
    },
)
async def stream_user_feed(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> EventSourceResponse:
    """Транслирует события card_ready и run_status для текущего пользователя."""
    with _short_lived_db(request) as db:
        user = authenticate_request(request, credentials, db)
        user_id = user.id
    return await _open_sse_stream(request, user_events_channel(user_id))


@router.get(
    "/{item_id}/events",
    summary="SSE-поток фонового обогащения публикации",
    responses={
        200: {"content": {"text/event-stream": {}}},
        401: {"description": "Пользователь не аутентифицирован"},
        404: {"description": "Публикация не найдена"},
        503: {"description": "Поток обновлений временно недоступен"},
    },
)
async def stream_feed_item_events(
    item_id: int,
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> EventSourceResponse:
    """Транслирует события item_enriched для видимой пользователю публикации."""
    with _short_lived_db(request) as db:
        user = authenticate_request(request, credentials, db)
        targets = get_visible_item_event_targets(db, user.id, item_id)
    if targets is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Публикация с ID {item_id} не найдена",
        )
    channels = [item_events_channel(kind, unit_id) for kind, unit_id in targets]
    return await _open_sse_stream(request, *channels)


@router.get(
    "/{item_id}",
    response_model=FeedItemDetail,
    dependencies=[Depends(require_query_user)],
    summary="Получение развернутого полного поста",
)
def get_feed_item_detail(
    item_id: int,
    user_id: Annotated[int, Query(description="Идентификатор пользователя", ge=1)],
    db: Annotated[Session, Depends(get_db)],
):
    """
    Возвращает полный развернутый пост по его ID:
    - Заголовок и полный текст (`body_text`)
    - Саммари от ИИ
    - Ссылка на оригинальный пост
    - Автор, дата публикации, теги и сущности
    """
    feed_service = FeedService(db)
    try:
        item = feed_service.get_feed_item_detail(user_id, item_id)
    except UnknownUserError as exc:
        raise HTTPException(status_code=404, detail="Unknown user") from exc
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Публикация с ID {item_id} не найдена",
        )
    return item
