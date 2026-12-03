from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from typing import Protocol

from PIL import Image, UnidentifiedImageError

ALLOWED_IMAGE_MIME_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}

EXTENSION_TO_MIME: dict[str, str] = {ext: mime for mime, ext in ALLOWED_IMAGE_MIME_TYPES.items()}

STORAGE_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")


class MediaValidationError(ValueError):
    """Ошибка валидации изображения (формат, размер или повреждённые байты)."""


class MediaStorageError(OSError):
    """Ошибка записи или чтения в управляемом хранилище медиа."""


@dataclass(frozen=True)
class ValidatedImage:
    data: bytes
    mime_type: str
    extension: str
    size_bytes: int
    width: int | None
    height: int | None
    sha256: str


def detect_image_mime(header: bytes) -> str | None:
    """Определяет MIME-тип изображения по magic-байтам (только JPEG/PNG/WebP)."""
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp"
    return None


def validate_image_bytes(data: bytes, *, max_bytes: int) -> ValidatedImage:
    """Проверяет размер, magic-байты и извлекает размеры изображения через Pillow."""
    size_bytes = len(data)
    if size_bytes <= 0:
        raise MediaValidationError("Пустой файл изображения")
    if size_bytes > max_bytes:
        raise MediaValidationError(
            f"Размер изображения {size_bytes} байт превышает лимит {max_bytes} байт"
        )

    mime_type = detect_image_mime(data[:16])
    if mime_type is None or mime_type not in ALLOWED_IMAGE_MIME_TYPES:
        raise MediaValidationError("Неподдерживаемый формат изображения (допустимы JPEG/PNG/WebP)")

    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.size
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise MediaValidationError(f"Повреждённое изображение: {exc}") from exc

    return ValidatedImage(
        data=data,
        mime_type=mime_type,
        extension=ALLOWED_IMAGE_MIME_TYPES[mime_type],
        size_bytes=size_bytes,
        width=width,
        height=height,
        sha256=hashlib.sha256(data).hexdigest(),
    )


class MediaStorage(Protocol):
    """Провайдеро-независимый интерфейс управляемого хранилища медиа."""

    def save(self, data: bytes, *, extension: str) -> str: ...

    def read(self, storage_key: str) -> bytes | None: ...

    def exists(self, storage_key: str) -> bool: ...
