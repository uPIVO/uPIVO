from app.core.config import get_settings
from app.storage.base import (
    ALLOWED_IMAGE_MIME_TYPES,
    EXTENSION_TO_MIME,
    STORAGE_KEY_PATTERN,
    MediaStorage,
    MediaStorageError,
    MediaValidationError,
    ValidatedImage,
    detect_image_mime,
    validate_image_bytes,
)
from app.storage.local import LocalMediaStorage


def get_media_storage() -> LocalMediaStorage:
    return LocalMediaStorage(get_settings().resolved_media_storage_dir)


__all__ = [
    "ALLOWED_IMAGE_MIME_TYPES",
    "EXTENSION_TO_MIME",
    "LocalMediaStorage",
    "MediaStorage",
    "MediaStorageError",
    "MediaValidationError",
    "STORAGE_KEY_PATTERN",
    "ValidatedImage",
    "detect_image_mime",
    "get_media_storage",
    "validate_image_bytes",
]
