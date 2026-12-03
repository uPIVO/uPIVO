from __future__ import annotations

import uuid
from pathlib import Path

from app.storage.base import STORAGE_KEY_PATTERN, MediaStorageError


class LocalMediaStorage:
    """Локальное файловое хранилище изображений на общем томе."""

    def __init__(self, root_dir: str | Path) -> None:
        self._root = Path(root_dir).resolve()

    @property
    def root_dir(self) -> Path:
        return self._root

    def _resolve_path(self, storage_key: str) -> Path | None:
        if not STORAGE_KEY_PATTERN.match(storage_key):
            return None
        candidate = (self._root / storage_key).resolve()
        if candidate.parent != self._root:
            return None
        return candidate

    def save(self, data: bytes, *, extension: str) -> str:
        storage_key = f"{uuid.uuid4().hex}.{extension}"
        target = self._resolve_path(storage_key)
        if target is None:
            raise MediaStorageError(f"Некорректный ключ хранилища: {storage_key}")
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            tmp_path = self._root / f".{storage_key}.tmp"
            tmp_path.write_bytes(data)
            tmp_path.replace(target)
        except OSError as exc:
            raise MediaStorageError(f"Ошибка записи медиафайла {storage_key}: {exc}") from exc
        return storage_key

    def read(self, storage_key: str) -> bytes | None:
        target = self._resolve_path(storage_key)
        if target is None or not target.is_file():
            return None
        try:
            return target.read_bytes()
        except OSError as exc:
            raise MediaStorageError(f"Ошибка чтения медиафайла {storage_key}: {exc}") from exc

    def exists(self, storage_key: str) -> bool:
        target = self._resolve_path(storage_key)
        return target is not None and target.is_file()
