"""Проверка аутентификации (cookie и Bearer) и границ доступа на защищённых маршрутах."""

import base64
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.tokens import InvalidTokenError, issue_token, read_user_id
from app.core.config import get_settings
from app.db.session import get_db
from app.main import app
from tests.auth_helpers import auth_headers

USER_ROUTES = [
    ("GET", "/api/users/2/sources", None),
    ("POST", "/api/users/2/sources", {"type": "habr", "url": "https://habr.com/ru/all/"}),
    ("PATCH", "/api/users/2/sources/1", {"enabled": False}),
    ("POST", "/api/users/2/sources/1/check", None),
    ("DELETE", "/api/users/2/sources/1", None),
    ("GET", "/api/users/2/topics", None),
    ("POST", "/api/users/2/topics", {"name": "Test"}),
    ("PATCH", "/api/users/2/topics/1", {"name": "Test"}),
    ("DELETE", "/api/users/2/topics/1", None),
    ("POST", "/api/users/2/topics/1/items", {"feed_item_id": 1}),
    ("DELETE", "/api/users/2/topics/1/items/1", None),
    ("GET", "/api/users/2/interests", None),
    ("POST", "/api/users/2/interests", {"text": "Python"}),
    ("PATCH", "/api/users/2/interests/1", {"text": "Python"}),
    ("DELETE", "/api/users/2/interests/1", None),
    ("GET", "/api/users/2/feedback", None),
    ("GET", "/api/users/2/feedback/feed_item/1", None),
    ("PUT", "/api/users/2/feedback/feed_item/1", {"reaction": "interested"}),
    ("DELETE", "/api/users/2/feedback/feed_item/1", None),
    ("GET", "/api/feed?user_id=2", None),
    ("GET", "/api/feed/1?user_id=2", None),
    ("GET", "/api/digests?user_id=2", None),
    ("GET", "/api/digests/settings?user_id=2", None),
    ("PUT", "/api/digests/settings?user_id=2", {"period_hours": 24}),
    ("GET", "/api/digests/1?user_id=2", None),
    ("DELETE", "/api/digests/1?user_id=2", None),
    ("PATCH", "/api/digests/1/favorite?user_id=2", None),
    ("POST", "/api/digests/generate", {"user_id": 2}),
]
OTHER_ROUTES = [
    ("GET", "/api/auth/me", None),
    (
        "POST",
        "/api/auth/change-password",
        {"current_password": "OldPassword1", "new_password": "NewPassword2"},
    ),
    ("DELETE", "/api/auth/me", None),
    ("GET", "/api/favorites", None),
    ("POST", "/api/favorites", {"feed_item_id": 1}),
    ("PATCH", "/api/favorites/1", {"note": "test"}),
    ("DELETE", "/api/favorites/1", None),
    ("DELETE", "/api/favorites?target_type=feed_item&target_id=1", None),
    ("GET", "/api/habr/preview", None),
    ("GET", "/api/habr/saved", None),
    ("POST", "/api/habr/sync", {}),
]


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT UNIQUE, "
                "password_hash TEXT, is_guest BOOLEAN NOT NULL DEFAULT 0, "
                "last_active_at DATETIME, guest_client_key_hash VARCHAR(64) UNIQUE, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO users (id,email,password_hash) VALUES "
                "(1,'first@example.test','unused'), (2,'second@example.test','unused')"
            )
        )
    factory = sessionmaker(bind=engine)

    def session():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = session
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.mark.parametrize("method,url,payload", USER_ROUTES + OTHER_ROUTES)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-User-Id": "2"},
        {"Authorization": "Bearer 2"},
        {"Authorization": "Bearer e30.eyJzdWIiOjJ9.fake"},
    ],
)
def test_private_routes_reject_identity_shortcuts(client, method, url, payload, headers):
    response = client.request(method, url, json=payload, headers=headers)
    assert response.status_code == 401, response.text
    assert response.headers["www-authenticate"] == "Bearer"


def test_guest_source_preview_ignores_x_user_id_and_fails_closed_on_bad_bearer(
    client, monkeypatch
):
    import httpx

    from app.core.rate_limit import reset_in_memory_rate_limits
    from app.core.safe_http import SafeFetchResult

    reset_in_memory_rate_limits()
    monkeypatch.setattr("app.services.source_verification._read_cache", lambda _key: None)
    monkeypatch.setattr(
        "app.services.source_verification._write_cache", lambda _k, _v, **_kw: None
    )
    monkeypatch.setattr(
        "app.services.source_verification.safe_fetch_bounded",
        lambda url, **_kwargs: SafeFetchResult(
            status_code=200,
            final_url=url,
            headers=httpx.Headers({"content-type": "text/html; charset=utf-8"}),
            body=(
                b'<html><body><div class="tgme_page_wrap">'
                b'<div class="tgme_page_title">@habr_com</div>'
                b'<div class="tgme_page_extra">10 000 subscribers</div>'
                b"</div></body></html>"
            ),
        ),
    )
    for guest_headers in [{}, {"X-User-Id": "2"}]:
        resp = client.post(
            "/api/sources/preview",
            json={"url": "https://t.me/habr_com"},
            headers=guest_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["platform"] == "telegram"
        assert body["canonical_url"] == "https://t.me/habr_com"
        assert body["existing_source_id"] is None

    for bad_headers in [
        {"Authorization": "Bearer 2"},
        {"Authorization": "Bearer e30.eyJzdWIiOjJ9.fake"},
    ]:
        resp = client.post(
            "/api/sources/preview",
            json={"url": "https://t.me/habr_com"},
            headers=bad_headers,
        )
        assert resp.status_code == 401, resp.text
        assert resp.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("method,url,payload", USER_ROUTES)
def test_other_user_cannot_read_or_modify(client, method, url, payload):
    response = client.request(method, url, json=payload, headers=auth_headers(1))
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("case", ["expired", "wrong_secret", "deleted_user"])
def test_invalid_signed_tokens(client, case):
    secret = get_settings().auth_token_secret.get_secret_value()
    token = issue_token(
        user_id=999 if case == "deleted_user" else 1,
        secret="other-secret-with-at-least-32-bytes" if case == "wrong_secret" else secret,
        ttl_seconds=1,
        now=0 if case == "expired" else None,
    )
    assert (
        client.get("/api/favorites", headers={"Authorization": f"Bearer {token}"}).status_code
        == 401
    )


def test_cookie_auth_works_and_enforces_ownership(client):
    secret = get_settings().auth_token_secret.get_secret_value()
    token = issue_token(user_id=1, secret=secret, ttl_seconds=3600)
    cookie_name = get_settings().auth_cookie_name

    client.cookies.set(cookie_name, token)
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {
        "user_id": 1,
        "email": "first@example.test",
        "is_guest": False,
        "guest_unrestricted_mode": False,
    }

    forbidden = client.get("/api/users/2/sources")
    assert forbidden.status_code == 403


def test_cookie_takes_precedence_and_fails_closed_over_bearer(client):
    secret = get_settings().auth_token_secret.get_secret_value()
    cookie_name = get_settings().auth_cookie_name
    user1_token = issue_token(user_id=1, secret=secret, ttl_seconds=3600)
    expired_token = issue_token(user_id=1, secret=secret, ttl_seconds=1, now=0)

    # При валидной cookie и валидном Bearer побеждает cookie.
    client.cookies.set(cookie_name, user1_token)
    both_valid = client.get("/api/auth/me", headers=auth_headers(2))
    assert both_valid.status_code == 200
    assert both_valid.json()["user_id"] == 1

    # При невалидной, просроченной или пустой cookie возвращается 401 без fallback на Bearer.
    for bad_cookie in ["not-a-jwt", expired_token, ""]:
        client.cookies.set(cookie_name, bad_cookie)
        response = client.get("/api/auth/me", headers=auth_headers(1))
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


def test_alg_none_and_legacy_tokens_rejected_on_api(client):
    secret = get_settings().auth_token_secret.get_secret_value()
    cookie_name = get_settings().auth_cookie_name

    none_header = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode().rstrip("=")
    none_payload = (
        base64.urlsafe_b64encode(b'{"sub":"1","iat":100,"exp":9999999999}').decode().rstrip("=")
    )
    alg_none = f"{none_header}.{none_payload}."

    legacy_body = (
        base64.urlsafe_b64encode(json.dumps({"sub": 1, "exp": 9999999999}).encode())
        .decode()
        .rstrip("=")
    )
    legacy_sig = (
        base64.urlsafe_b64encode(
            hmac.new(secret.encode(), legacy_body.encode(), hashlib.sha256).digest()
        )
        .decode()
        .rstrip("=")
    )
    legacy_token = f"{legacy_body}.{legacy_sig}"

    for bad_token in [alg_none, legacy_token]:
        client.cookies.clear()
        assert (
            client.get("/api/auth/me", headers={"Authorization": f"Bearer {bad_token}"}).status_code
            == 401
        )
        client.cookies.set(cookie_name, bad_token)
        assert client.get("/api/auth/me").status_code == 401


def test_auth_fails_closed_without_secret(client, monkeypatch):
    headers = auth_headers(1)
    monkeypatch.setenv("AUTH_TOKEN_SECRET", "")
    get_settings.cache_clear()
    assert client.get("/api/favorites", headers=headers).status_code == 503


def test_non_ascii_token_is_rejected_without_server_error():
    with pytest.raises(InvalidTokenError):
        read_user_id("не-токен.signature", "test-secret-with-at-least-32-bytes")
