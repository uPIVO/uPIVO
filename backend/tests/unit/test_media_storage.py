import io
import logging
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.media import router as media_router
from app.connectors.base import RawImageCandidate
from app.core import config as app_config
from app.core.config import (
    DOCKER_MEDIA_STORAGE_DIR,
    Settings,
    _is_dir_writable,
    default_local_media_dir,
)
from app.services import media as media_service
from app.services.media import DEFAULT_DOWNLOAD_HEADERS, download_image_bytes, ingest_item_images
from app.storage import get_media_storage
from app.storage.base import (
    MediaStorageError,
    MediaValidationError,
    detect_image_mime,
    validate_image_bytes,
)
from app.storage.local import LocalMediaStorage


def _make_image_bytes(
    fmt: str = "PNG", size: tuple[int, int] = (16, 12), color: str = "red"
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format=fmt)
    return buf.getvalue()


def test_detect_and_validate_supported_formats():
    for fmt, expected_mime, expected_ext in [
        ("JPEG", "image/jpeg", "jpg"),
        ("PNG", "image/png", "png"),
        ("WEBP", "image/webp", "webp"),
    ]:
        raw = _make_image_bytes(fmt=fmt, size=(32, 24))
        assert detect_image_mime(raw[:16]) == expected_mime
        validated = validate_image_bytes(raw, max_bytes=10 * 1024 * 1024)
        assert validated.mime_type == expected_mime
        assert validated.extension == expected_ext
        assert validated.width == 32
        assert validated.height == 24
        assert len(validated.sha256) == 64


def test_validate_rejects_unsupported_and_oversized():
    with pytest.raises(MediaValidationError):
        validate_image_bytes(b"<svg></svg>", max_bytes=1024)

    png_bytes = _make_image_bytes("PNG")
    with pytest.raises(MediaValidationError):
        validate_image_bytes(png_bytes, max_bytes=10)


def test_local_media_storage_save_read_and_traversal(tmp_path: Path):
    storage = LocalMediaStorage(tmp_path)
    data = _make_image_bytes("PNG")
    key = storage.save(data, extension="png")

    assert key.endswith(".png")
    assert storage.exists(key) is True
    assert storage.read(key) == data

    # Path traversal и невалидные ключи отклоняются
    assert storage.read("../secret.png") is None
    assert storage.read("not-a-uuid.png") is None
    assert storage.exists("../../etc/passwd") is False


def test_ingest_item_images_dedup_cap_and_storage_oserror(tmp_path: Path):
    storage = LocalMediaStorage(tmp_path)
    db = MagicMock()
    db.scalars.return_value = []

    img1 = _make_image_bytes("PNG", color="red")
    img2 = _make_image_bytes("PNG", color="blue")
    candidates = [
        RawImageCandidate(source_url="https://example.com/1.png", raw_bytes=img1),
        RawImageCandidate(source_url="https://example.com/dup.png", raw_bytes=img1),
        RawImageCandidate(source_url="https://example.com/bad.svg", raw_bytes=b"<svg/>"),
        RawImageCandidate(source_url="https://example.com/2.png", raw_bytes=img2),
    ]

    created = ingest_item_images(db, feed_item_id=42, candidates=candidates, storage=storage)
    assert len(created) == 2
    assert created[0].is_primary is True
    assert created[0].position == 0
    assert created[1].is_primary is False
    assert created[1].position == 1

    # Graceful degradation при OSError / ENOSPC
    failing_storage = MagicMock()
    failing_storage.save.side_effect = MediaStorageError("No space left on device")
    db2 = MagicMock()
    db2.scalars.return_value = []
    created_fail = ingest_item_images(
        db2,
        feed_item_id=43,
        candidates=[RawImageCandidate(raw_bytes=img1)],
        storage=failing_storage,
    )
    assert created_fail == []


def test_public_media_endpoint_serves_file_and_404s(tmp_path: Path, monkeypatch):
    from fastapi import FastAPI

    storage = LocalMediaStorage(tmp_path)
    data = _make_image_bytes("PNG")
    key = storage.save(data, extension="png")

    monkeypatch.setattr("app.api.media.get_media_storage", lambda: storage)
    app = FastAPI()
    app.include_router(media_router)
    client = TestClient(app)

    resp = client.get(f"/media/{key}")
    assert resp.status_code == 200
    assert resp.content == data
    assert resp.headers["content-type"] == "image/png"
    assert "immutable" in resp.headers["cache-control"]
    assert resp.headers["x-content-type-options"] == "nosniff"

    assert client.get("/media/invalid-key.png").status_code == 404
    assert client.get("/media/" + "0" * 32 + ".jpg").status_code == 404


def test_download_image_bytes_sends_browser_user_agent_header(monkeypatch):
    png_bytes = _make_image_bytes("PNG")
    captured: dict[str, object] = {}

    class FakeResponse:
        headers = {"content-length": str(len(png_bytes))}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            pass

        def iter_bytes(self, chunk_size: int = 16384):
            yield png_bytes

    class FakeClient:
        def __init__(self, *, headers=None, timeout=None, follow_redirects=False):
            captured["headers"] = headers
            captured["timeout"] = timeout
            captured["follow_redirects"] = follow_redirects

        def stream(self, method: str, url: str):
            captured["request"] = (method, url)
            return FakeResponse()

        def close(self):
            captured["closed"] = True

    monkeypatch.setattr(media_service.httpx, "Client", FakeClient)

    result = download_image_bytes("https://habrastorage.org/test.png", max_bytes=1024 * 1024)

    assert result == png_bytes
    assert captured["headers"] == DEFAULT_DOWNLOAD_HEADERS
    assert "Mozilla/5.0" in captured["headers"]["User-Agent"]
    assert captured["headers"]["Accept"] == "image/*,*/*;q=0.8"
    assert captured["follow_redirects"] is True
    assert captured["closed"] is True


def test_default_local_media_dir_darwin(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(app_config.os, "name", "posix")
    monkeypatch.setattr(app_config.sys, "platform", "darwin")
    monkeypatch.setattr(app_config.Path, "home", lambda: tmp_path)

    assert default_local_media_dir() == tmp_path / "Library" / "Caches" / "upivo" / "media"


def test_default_local_media_dir_linux_xdg_variants(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(app_config.os, "name", "posix")
    monkeypatch.setattr(app_config.sys, "platform", "linux")
    monkeypatch.setattr(app_config.Path, "home", lambda: tmp_path)

    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    assert default_local_media_dir() == tmp_path / ".cache" / "upivo" / "media"

    xdg_dir = tmp_path / "custom-xdg"
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg_dir))
    assert default_local_media_dir() == xdg_dir / "upivo" / "media"

    monkeypatch.setenv("XDG_CACHE_HOME", "relative/cache")
    assert default_local_media_dir() == tmp_path / ".cache" / "upivo" / "media"


def test_default_local_media_dir_windows_localappdata_variants(monkeypatch, tmp_path: Path):
    class _HostPath(type(tmp_path)):
        @classmethod
        def home(cls) -> Path:
            return tmp_path

    monkeypatch.setattr(app_config.os, "name", "nt")
    monkeypatch.setattr(app_config.sys, "platform", "win32")
    monkeypatch.setattr(app_config, "Path", _HostPath)

    local_app_data = tmp_path / "LocalAppData"
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    assert default_local_media_dir() == local_app_data / "upivo" / "Cache" / "media"

    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert default_local_media_dir() == tmp_path / "AppData" / "Local" / "upivo" / "Cache" / "media"


def test_resolved_media_storage_dir_defaults_to_os_cache_dir(monkeypatch):
    monkeypatch.delenv("MEDIA_STORAGE_DIR", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)

    settings = Settings(_env_file=None)

    assert settings.resolved_media_storage_dir == str(default_local_media_dir())


def test_resolved_media_storage_dir_preserves_explicit_custom_path(tmp_path: Path):
    custom_dir = tmp_path / "custom-media"
    settings = Settings(_env_file=None, media_storage_dir=str(custom_dir), app_env="development")

    assert settings.resolved_media_storage_dir == str(custom_dir)


def test_resolved_media_storage_dir_falls_back_in_development_when_docker_path_unwritable(
    monkeypatch, caplog
):
    monkeypatch.setattr(app_config, "_is_dir_writable", lambda _path: False)
    settings = Settings(
        _env_file=None,
        media_storage_dir=DOCKER_MEDIA_STORAGE_DIR,
        app_env="development",
    )

    with caplog.at_level(logging.WARNING, logger=app_config.__name__):
        first = settings.resolved_media_storage_dir
        second = settings.resolved_media_storage_dir

    expected = str(default_local_media_dir())
    assert first == expected
    assert second == expected
    assert len(caplog.records) == 1
    assert DOCKER_MEDIA_STORAGE_DIR in caplog.records[0].message


@pytest.mark.parametrize(
    "docker_path",
    [f"{DOCKER_MEDIA_STORAGE_DIR}/", f"{DOCKER_MEDIA_STORAGE_DIR}///"],
)
def test_resolved_media_storage_dir_falls_back_for_docker_path_with_trailing_slash(
    monkeypatch, caplog, docker_path: str
):
    monkeypatch.setattr(app_config, "_is_dir_writable", lambda _path: False)
    settings = Settings(
        _env_file=None,
        media_storage_dir=docker_path,
        app_env="development",
    )

    with caplog.at_level(logging.WARNING, logger=app_config.__name__):
        first = settings.resolved_media_storage_dir
        second = settings.resolved_media_storage_dir

    expected = str(default_local_media_dir())
    assert first == expected
    assert second == expected
    assert len(caplog.records) == 1


def test_resolved_media_storage_dir_keeps_docker_path_in_development_when_writable(
    monkeypatch, caplog
):
    monkeypatch.setattr(app_config.os, "name", "posix")
    monkeypatch.setattr(app_config, "_is_dir_writable", lambda _path: True)
    settings = Settings(
        _env_file=None,
        media_storage_dir=DOCKER_MEDIA_STORAGE_DIR,
        app_env="development",
    )

    with caplog.at_level(logging.WARNING, logger=app_config.__name__):
        resolved = settings.resolved_media_storage_dir

    assert resolved == DOCKER_MEDIA_STORAGE_DIR
    assert caplog.records == []


def test_resolved_media_storage_dir_falls_back_on_windows_for_docker_path(
    monkeypatch, caplog, tmp_path: Path
):
    monkeypatch.setattr(app_config.os, "name", "nt")
    monkeypatch.setattr(app_config.sys, "platform", "win32")
    monkeypatch.setattr(app_config.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(app_config, "_is_dir_writable", lambda _path: True)
    settings = Settings(
        _env_file=None,
        media_storage_dir=f"{DOCKER_MEDIA_STORAGE_DIR}/",
        app_env="development",
    )

    with caplog.at_level(logging.WARNING, logger=app_config.__name__):
        first = settings.resolved_media_storage_dir
        second = settings.resolved_media_storage_dir

    expected = str(tmp_path / "AppData" / "Local" / "upivo" / "Cache" / "media")
    assert first == expected
    assert second == expected
    assert len(caplog.records) == 1


def test_resolved_media_storage_dir_keeps_docker_path_in_production_when_unwritable(
    monkeypatch, caplog
):
    monkeypatch.setattr(app_config, "_is_dir_writable", lambda _path: False)
    settings = Settings(
        _env_file=None,
        media_storage_dir=DOCKER_MEDIA_STORAGE_DIR,
        app_env="production",
    )

    with caplog.at_level(logging.WARNING, logger=app_config.__name__):
        resolved = settings.resolved_media_storage_dir

    assert resolved == DOCKER_MEDIA_STORAGE_DIR
    assert caplog.records == []


def test_is_dir_writable_checks_existing_nested_unwritable_and_file(tmp_path: Path):
    writable_dir = tmp_path / "writable"
    writable_dir.mkdir()
    assert _is_dir_writable(writable_dir) is True
    assert _is_dir_writable(writable_dir / "nested" / "media") is True

    regular_file = tmp_path / "not_a_dir"
    regular_file.write_bytes(b"data")
    assert _is_dir_writable(regular_file) is False
    assert _is_dir_writable(regular_file / "child") is False

    if os.name != "nt" and getattr(os, "geteuid", lambda: 1)() != 0:
        readonly_dir = tmp_path / "readonly"
        readonly_dir.mkdir()
        no_exec_dir = tmp_path / "no_exec"
        no_exec_dir.mkdir()
        try:
            readonly_dir.chmod(0o500)
            no_exec_dir.chmod(0o600)
            assert _is_dir_writable(readonly_dir / "nested") is False
            assert _is_dir_writable(no_exec_dir) is False
            assert _is_dir_writable(no_exec_dir / "nested") is False
        finally:
            readonly_dir.chmod(0o700)
            no_exec_dir.chmod(0o700)


def test_get_media_storage_uses_resolved_media_storage_dir(monkeypatch):
    monkeypatch.setattr(app_config, "_is_dir_writable", lambda _path: False)
    settings = Settings(
        _env_file=None,
        media_storage_dir=DOCKER_MEDIA_STORAGE_DIR,
        app_env="development",
    )
    monkeypatch.setattr("app.storage.get_settings", lambda: settings)

    storage = get_media_storage()

    assert storage.root_dir == default_local_media_dir().resolve()
