"""Тесты безопасности эфемерного импорта подписок (013)."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.rate_limit import reset_in_memory_rate_limits
from app.core.redis import set_async_redis_client_override
from app.db.session import get_db
from app.main import create_app
from app.services.source_import.crypto import (
    HandshakeDecryptionError,
    decrypt_json,
    derive_fernet_key,
    encrypt_json,
    generate_pkce_pair,
    hash_phone,
)
from app.services.source_import.sessions import (
    TG_HANDSHAKE_PREFIX,
    consume_oauth_state,
    get_import_session,
    save_import_session,
    save_oauth_state,
    save_tg_handshake,
)


class FakeAsyncRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    async def set(
        self, key: str, value: str, ex: int | None = None, nx: bool = False
    ) -> bool:
        if nx and key in self.store:
            return False
        self.store[key] = value
        if ex is not None:
            self.ttls[key] = ex
        return True

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def delete(self, key: str) -> int:
        existed = key in self.store
        self.store.pop(key, None)
        self.ttls.pop(key, None)
        return 1 if existed else 0

    async def getdel(self, key: str) -> str | None:
        val = self.store.pop(key, None)
        self.ttls.pop(key, None)
        return val

    async def ttl(self, key: str) -> int:
        return self.ttls.get(key, -2)


@pytest.fixture
def fake_redis():
    client = FakeAsyncRedis()
    set_async_redis_client_override(client)
    reset_in_memory_rate_limits()
    yield client
    set_async_redis_client_override(None)
    reset_in_memory_rate_limits()


def _make_client(*, user_id: int = 1, is_guest: bool = False, settings: Settings | None = None):
    conf = settings or Settings(
        auth_token_secret="test-secret-013-minimum-32-characters-long",
        youtube_oauth_client_id="yt-client-id",
        youtube_oauth_client_secret="yt-client-secret",
        youtube_oauth_redirect_uri="http://localhost:5173/oauth/callback/youtube",
        reddit_oauth_client_id="rd-client-id",
        reddit_oauth_client_secret="rd-client-secret",
        reddit_oauth_redirect_uri="http://localhost:5173/oauth/callback/reddit",
        telegram_user_import_enabled=True,
        telegram_api_id="12345",
        telegram_api_hash="tg-hash",
    )
    app = create_app(conf)
    user = SimpleNamespace(id=user_id, is_guest=is_guest)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_settings] = lambda: conf
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(
        in_transaction=lambda: False,
        rollback=lambda: None,
        execute=lambda *a, **kw: SimpleNamespace(all=lambda: []),
    )
    return TestClient(app)


def test_hkdf_fernet_roundtrip_and_wrong_secret_fails():
    secret = "super-secret-013-key-material-32-bytes"
    key = derive_fernet_key(secret)
    assert len(base64.urlsafe_b64decode(key)) == 32

    payload = {"user_id": 42, "phone_hash": "abc", "attempts": 1}
    token = encrypt_json(payload, secret)
    assert "phone_hash" not in token
    assert decrypt_json(token, secret) == payload

    with pytest.raises(HandshakeDecryptionError):
        decrypt_json(token, "different-secret-013-key-material-32b")


def test_pkce_pair_matches_s256_spec():
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    assert challenge == expected


def test_hash_phone_normalizes_formatting_and_rejects_invalid():
    assert hash_phone("+7 (999) 123-45-67") == hash_phone("79991234567")
    with pytest.raises(ValueError):
        hash_phone("abc")


def test_hash_phone_uses_keyed_hmac_not_unsalted_sha256():
    unsalted = hashlib.sha256(b"+79991234567").hexdigest()
    h1 = hash_phone("+79991234567", secret="secret-one-at-least-32-characters-long")
    h2 = hash_phone("+79991234567", secret="secret-two-at-least-32-characters-long")
    assert h1 != unsalted
    assert h1 != h2
    assert h1 == hash_phone("+7 (999) 123-45-67", secret="secret-one-at-least-32-characters-long")


@pytest.mark.parametrize(
    "bad_return_to",
    [
        "https://evil.com",
        "//evil.com/sources",
        "/feed",
        "/sources?next=https://evil.com",
        "",
    ],
)
def test_oauth_start_rejects_open_redirect_return_to(fake_redis, bad_return_to):
    client = _make_client(user_id=10, is_guest=False)
    resp = client.post(
        "/api/source-import/youtube/oauth/start",
        json={"return_to": bad_return_to},
    )
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/api/source-import/youtube/oauth/start", {"return_to": "/sources"}),
        (
            "POST",
            "/api/source-import/youtube/oauth/complete",
            {"code": "abc", "state": "x" * 24},
        ),
        ("POST", "/api/source-import/telegram/start", {"phone": "+79991234567"}),
        (
            "POST",
            "/api/source-import/telegram/verify-code",
            {"handshake_id": "h" * 24, "phone": "+79991234567", "code": "12345"},
        ),
        (
            "POST",
            "/api/source-import/telegram/verify-password",
            {"handshake_id": "h" * 24, "password": "secret"},
        ),
        ("POST", "/api/source-import/telegram/cancel", {"handshake_id": "h" * 24}),
        ("GET", "/api/source-import/sessions/some-session-id", None),
        ("DELETE", "/api/source-import/sessions/some-session-id", None),
    ],
)
def test_guest_user_is_blocked_with_403_guest_not_allowed(fake_redis, method, path, body):
    client = _make_client(user_id=7, is_guest=True)
    resp = client.request(method, path, json=body)
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "GUEST_NOT_ALLOWED"


def test_capabilities_accessible_for_guest_and_anonymous(fake_redis):
    """GET /api/source-import/capabilities доступен гостям и неавторизованным пользователям."""
    guest_client = _make_client(user_id=7, is_guest=True)
    guest_resp = guest_client.get("/api/source-import/capabilities")
    assert guest_resp.status_code == 200
    assert guest_resp.json() == {
        "youtube_oauth": True,
        "reddit_oauth": True,
        "telegram_mtproto": True,
    }

    conf = Settings(
        auth_token_secret="test-secret-013-minimum-32-characters-long",
        youtube_oauth_client_id="",
        youtube_oauth_client_secret="",
        youtube_oauth_redirect_uri="",
        reddit_oauth_client_id="",
        reddit_oauth_client_secret="",
        reddit_oauth_redirect_uri="",
        telegram_user_import_enabled=False,
        telegram_api_id="12345",
        telegram_api_hash="tg-hash",
    )
    anon_app = create_app(conf)
    anon_app.dependency_overrides[get_settings] = lambda: conf
    anon_client = TestClient(anon_app)
    anon_resp = anon_client.get("/api/source-import/capabilities")
    assert anon_resp.status_code == 200
    assert anon_resp.json() == {
        "youtube_oauth": False,
        "reddit_oauth": False,
        "telegram_mtproto": False,
    }


def test_cross_user_import_session_isolation(fake_redis):
    import asyncio

    sid = asyncio.run(
        save_import_session(
            user_id=100,
            platform="youtube",
            candidates=[
                {
                    "platform": "youtube",
                    "external_id": "UC123",
                    "canonical_url": "https://www.youtube.com/channel/UC123",
                    "title": "Test Channel",
                    "candidate_token": "tok",
                }
            ],
        )
    )
    # Владелец получает 200
    owner_client = _make_client(user_id=100, is_guest=False)
    ok = owner_client.get(f"/api/source-import/sessions/{sid}")
    assert ok.status_code == 200
    assert ok.json()["platform"] == "youtube"
    assert len(ok.json()["candidates"]) == 1

    # Чужой пользователь получает 404 при GET и DELETE
    other_client = _make_client(user_id=200, is_guest=False)
    assert other_client.get(f"/api/source-import/sessions/{sid}").status_code == 404
    assert other_client.delete(f"/api/source-import/sessions/{sid}").status_code == 404

    # Сессия всё ещё жива для владельца
    assert asyncio.run(get_import_session(import_session_id=sid, user_id=100)) is not None

    # Владелец удаляет сессию
    assert owner_client.delete(f"/api/source-import/sessions/{sid}").status_code == 204
    assert owner_client.get(f"/api/source-import/sessions/{sid}").status_code == 404


def test_oauth_state_is_atomic_single_use_and_owner_bound(fake_redis):
    import asyncio

    nonce = asyncio.run(
        save_oauth_state(
            user_id=1,
            platform="youtube",
            code_verifier="verifier-xyz",
            return_to="/sources",
        )
    )
    # Неверная платформа — отклонён (и удалён, т.к. GETDEL атомарный)
    assert asyncio.run(consume_oauth_state(state_nonce=nonce, user_id=1, platform="reddit")) is None
    # Повторное использование — None
    assert (
        asyncio.run(consume_oauth_state(state_nonce=nonce, user_id=1, platform="youtube")) is None
    )

    nonce2 = asyncio.run(
        save_oauth_state(
            user_id=1,
            platform="youtube",
            code_verifier="verifier-2",
            return_to="/onboarding/sources",
        )
    )
    # Чужой user_id — отклонён
    assert (
        asyncio.run(consume_oauth_state(state_nonce=nonce2, user_id=2, platform="youtube")) is None
    )


def test_tg_handshake_is_encrypted_and_contains_no_plaintext_phone(fake_redis):
    import asyncio

    secret = "test-secret-013-minimum-32-characters-long"
    raw_phone = "+79991234567"
    raw_session = "SUPER_SECRET_STRING_SESSION"
    hid = asyncio.run(
        save_tg_handshake(
            user_id=5,
            phone_hash=hash_phone(raw_phone),
            phone_code_hash="code-hash",
            string_session=raw_session,
            secret=secret,
        )
    )
    stored_blob = fake_redis.store[f"{TG_HANDSHAKE_PREFIX}{hid}"]
    assert raw_phone not in stored_blob
    assert raw_session not in stored_blob
    with pytest.raises(json.JSONDecodeError):
        json.loads(stored_blob)


def test_oauth_start_does_not_log_secrets_or_state(fake_redis, caplog):
    caplog.set_level(logging.DEBUG)
    client = _make_client(user_id=11, is_guest=False)
    resp = client.post(
        "/api/source-import/youtube/oauth/start",
        json={"return_to": "/sources"},
    )
    assert resp.status_code == 200
    assert "yt-client-secret" not in caplog.text
    assert "accounts.google.com" in resp.json()["authorize_url"]
