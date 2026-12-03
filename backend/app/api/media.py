from fastapi import APIRouter, HTTPException, Response, status

from app.storage import (
    EXTENSION_TO_MIME,
    STORAGE_KEY_PATTERN,
    MediaStorageError,
    get_media_storage,
)

router = APIRouter(tags=["media"])


@router.get("/media/{storage_key}")
def get_media_file(storage_key: str) -> Response:
    """Публичная выдача изображений по непредсказуемому UUIDv4-ключу."""
    match = STORAGE_KEY_PATTERN.match(storage_key)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Медиафайл не найден",
        )

    storage = get_media_storage()
    try:
        payload = storage.read(storage_key)
    except MediaStorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Медиафайл недоступен",
        ) from exc

    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Медиафайл не найден",
        )

    ext = match.group(1)
    media_type = EXTENSION_TO_MIME[ext]
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )
