from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import RawImageCandidate
from app.core.config import get_settings
from app.models.feed_item_image import FeedItemImage
from app.storage import (
    MediaStorage,
    MediaStorageError,
    MediaValidationError,
    detect_image_mime,
    get_media_storage,
    validate_image_bytes,
)

logger = logging.getLogger(__name__)

DEFAULT_DOWNLOAD_TIMEOUT = 15.0
DEFAULT_DOWNLOAD_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "image/*,*/*;q=0.8",
}


def build_media_public_url(storage_key: str) -> str:
    base = get_settings().media_public_base_url.rstrip("/")
    return f"{base}/{storage_key}"


def download_image_bytes(
    url: str,
    *,
    max_bytes: int,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_DOWNLOAD_TIMEOUT,
) -> bytes:
    """Потоково скачивает изображение с проверкой magic-байтов и лимита размера."""
    own_client = client is None
    http = client or httpx.Client(
        headers=DEFAULT_DOWNLOAD_HEADERS,
        timeout=timeout,
        follow_redirects=True,
    )
    try:
        with http.stream("GET", url) as resp:
            resp.raise_for_status()
            content_length = resp.headers.get("content-length")
            if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                raise MediaValidationError(
                    f"Заявленный размер {content_length} превышает лимит {max_bytes}"
                )
            chunks: list[bytes] = []
            total = 0
            checked_magic = False
            for chunk in resp.iter_bytes(chunk_size=16384):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise MediaValidationError(f"Превышен лимит размера изображения ({max_bytes})")
                chunks.append(chunk)
                if not checked_magic and total >= 16:
                    if detect_image_mime(b"".join(chunks)[:16]) is None:
                        raise MediaValidationError("Неподдерживаемые magic-байты изображения")
                    checked_magic = True
            return b"".join(chunks)
    finally:
        if own_client:
            http.close()


async def download_image_bytes_async(
    url: str,
    *,
    max_bytes: int,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_DOWNLOAD_TIMEOUT,
) -> bytes:
    """Асинхронная обёртка над потоковой загрузкой изображения через пул потоков."""
    return await asyncio.to_thread(
        download_image_bytes,
        url,
        max_bytes=max_bytes,
        client=client,
        timeout=timeout,
    )


def ingest_item_images(
    db: Session,
    *,
    feed_item_id: int,
    candidates: Sequence[RawImageCandidate],
    storage: MediaStorage | None = None,
    http_client: httpx.Client | None = None,
) -> list[FeedItemImage]:
    """Скачивает, валидирует и сохраняет до N уникальных изображений публикации.

    Ошибки сети, валидации и хранилища (включая OSError/ENOSPC) перехватываются
    и логируются без прерывания загрузки текста или комментариев.
    """
    if not candidates:
        return []

    settings = get_settings()
    max_bytes = settings.media_max_bytes
    max_images = settings.media_max_images_per_item
    media_storage = storage or get_media_storage()

    existing = list(
        db.scalars(
            select(FeedItemImage)
            .where(FeedItemImage.feed_item_id == feed_item_id)
            .order_by(FeedItemImage.position)
        )
    )
    if len(existing) >= max_images:
        return []

    seen_sha256: set[str] = {img.sha256 for img in existing if img.sha256}
    has_primary = any(img.is_primary for img in existing)
    next_position = max((img.position for img in existing), default=-1) + 1
    created: list[FeedItemImage] = []

    for candidate in candidates:
        if len(existing) + len(created) >= max_images:
            break

        try:
            raw_bytes: bytes | None = candidate.raw_bytes
            if raw_bytes is None:
                if not candidate.source_url:
                    continue
                raw_bytes = download_image_bytes(
                    candidate.source_url,
                    max_bytes=max_bytes,
                    client=http_client,
                )
            validated = validate_image_bytes(raw_bytes, max_bytes=max_bytes)
        except (MediaValidationError, httpx.HTTPError, OSError) as exc:
            logger.warning(
                "Пропуск изображения для feed_item_id=%s (%s): %s",
                feed_item_id,
                candidate.source_url or "bytes",
                exc,
            )
            continue

        if validated.sha256 in seen_sha256:
            continue

        try:
            storage_key = media_storage.save(validated.data, extension=validated.extension)
        except (MediaStorageError, OSError) as exc:
            logger.warning(
                "Ошибка хранилища медиа для feed_item_id=%s: %s",
                feed_item_id,
                exc,
            )
            continue

        is_primary = not has_primary
        image_row = FeedItemImage(
            feed_item_id=feed_item_id,
            storage_key=storage_key,
            mime_type=validated.mime_type,
            size_bytes=validated.size_bytes,
            width=validated.width,
            height=validated.height,
            position=next_position,
            is_primary=is_primary,
            source_url=candidate.source_url,
            sha256=validated.sha256,
        )
        db.add(image_row)
        seen_sha256.add(validated.sha256)
        has_primary = True
        next_position += 1
        created.append(image_row)

    if created:
        db.flush()
    return created
