"""Регистрация, вход, HttpOnly JWT cookie, /api/auth/me и /api/auth/logout."""

import base64
import hashlib
import hmac
import json

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.passwords import verify_password
from app.auth.tokens import InvalidTokenError, issue_token, read_user_id
from app.core.config import get_settings
from app.db.session import get_db
from app.main import app

EMAIL = "person@example.com"
PASSWORD = "correct-horse"
STRONG_SECRET = "test-jwt-secret-with-at-least-48-bytes-for-hs384-test"


@pytest.fixture
def api():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE users ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, "
                "password_hash TEXT, "
                "is_guest BOOLEAN NOT NULL DEFAULT 0, "
                "last_active_at DATETIME, "
                "guest_client_key_hash VARCHAR(64) UNIQUE, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME, "
                "CONSTRAINT ck_users_guest_credentials CHECK ("
                "(is_guest = 1 AND email IS NULL AND password_hash IS NULL "
                "AND last_active_at IS NOT NULL) OR "
                "(is_guest = 0 AND email IS NOT NULL AND password_hash IS NOT NULL "
                "AND guest_client_key_hash IS NULL)))"
            )
        )
    factory = sessionmaker(bind=engine)

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_register_stores_password_hash(api):
    client, factory = api
    response = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 201
    assert "set-cookie" not in response.headers
    body = response.json()
    assert body["email"] == EMAIL
    assert body["id"] >= 1
    assert "password" not in body
    assert "password_hash" not in body
    with factory() as session:
        stored = session.scalar(
            text("SELECT password_hash FROM users WHERE email = :email"),
            {"email": EMAIL},
        )
    assert stored != PASSWORD
    assert stored.startswith("scrypt$")
    assert verify_password(PASSWORD, stored)


def test_register_duplicate_email(api):
    client, factory = api
    first = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    again = client.post(
        "/api/auth/register",
        json={"email": "Person@Example.com", "password": "another-secret"},
    )
    assert first.status_code == 201
    assert again.status_code == 409
    assert again.json() == {"detail": "Email already registered"}
    with factory() as session:
        count = session.scalar(text("SELECT count(*) FROM users"))
    assert count == 1


def test_login_ok_issues_jwt_and_sets_httponly_cookie(api):
    client, _factory = api
    created = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    response = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == created.json()["id"]
    assert body["email"] == EMAIL
    assert body["token_type"] == "bearer"
    assert body["is_guest"] is False

    token = body["token"]
    assert len(token.split(".")) == 3
    settings = get_settings()
    secret = settings.auth_token_secret.get_secret_value()
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "HS256"
    assert header["typ"] == "JWT"
    payload = jwt.decode(token, secret, algorithms=["HS256"])
    assert payload["sub"] == str(body["user_id"])
    assert isinstance(payload["iat"], int)
    assert payload["exp"] == payload["iat"] + settings.auth_token_ttl_seconds
    assert read_user_id(token, secret) == body["user_id"]

    set_cookie = response.headers["set-cookie"]
    assert f"{settings.auth_cookie_name}={token}" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Path=/" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert f"Max-Age={settings.auth_token_ttl_seconds}" in set_cookie
    assert "Secure" not in set_cookie

    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    with pytest.raises(InvalidTokenError):
        read_user_id(tampered, secret)


def test_login_cookie_secure_flag_by_environment(api, monkeypatch):
    client, _factory = api
    client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    get_settings.cache_clear()
    prod_response = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert prod_response.status_code == 200
    assert "Secure" in prod_response.headers["set-cookie"]

    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    get_settings.cache_clear()
    override_false = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert override_false.status_code == 200
    assert "Secure" not in override_false.headers["set-cookie"]

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "true")
    get_settings.cache_clear()
    override_true = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert override_true.status_code == 200
    assert "Secure" in override_true.headers["set-cookie"]


def test_login_wrong_password(api):
    client, _factory = api
    client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    response = client.post(
        "/api/auth/login",
        json={"email": EMAIL, "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}
    assert "set-cookie" not in response.headers


def test_login_unknown_user(api):
    client, _factory = api
    response = client.post(
        "/api/auth/login",
        json={"email": "missing@example.com", "password": PASSWORD},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}
    assert "set-cookie" not in response.headers


def test_me_supports_cookie_and_bearer(api):
    client, _factory = api
    created = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    user_id = created.json()["id"]

    assert client.get("/api/auth/me").status_code == 401

    login_response = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    token = login_response.json()["token"]

    # Аутентификация по HttpOnly cookie из TestClient jar.
    cookie_me = client.get("/api/auth/me")
    assert cookie_me.status_code == 200
    assert cookie_me.json() == {
        "user_id": user_id,
        "email": EMAIL,
        "is_guest": False,
        "guest_unrestricted_mode": False,
    }

    # Аутентификация по Bearer fallback без cookie.
    client.cookies.clear()
    bearer_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert bearer_me.status_code == 200
    assert bearer_me.json() == {
        "user_id": user_id,
        "email": EMAIL,
        "is_guest": False,
        "guest_unrestricted_mode": False,
    }


def test_logout_clears_cookie_and_is_idempotent(api, monkeypatch):
    client, _factory = api
    client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})

    # Идемпотентный выход без cookie.
    anonymous_logout = client.post("/api/auth/logout")
    assert anonymous_logout.status_code == 204
    assert anonymous_logout.content == b""
    assert "upivo_session=" in anonymous_logout.headers["set-cookie"]
    assert "Max-Age=0" in anonymous_logout.headers["set-cookie"]
    assert "HttpOnly" in anonymous_logout.headers["set-cookie"]
    assert "SameSite=lax" in anonymous_logout.headers["set-cookie"]
    assert "Path=/" in anonymous_logout.headers["set-cookie"]

    # Вход -> /me 200 -> выход -> /me 401.
    login_resp = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login_resp.status_code == 200
    assert client.get("/api/auth/me").status_code == 200

    logout_response = client.post("/api/auth/logout")
    assert logout_response.status_code == 204
    assert client.get("/api/auth/me").status_code == 401

    # В production delete_cookie также выставляет Secure.
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    get_settings.cache_clear()
    prod_logout = client.post("/api/auth/logout")
    assert prod_logout.status_code == 204
    assert "Secure" in prod_logout.headers["set-cookie"]


def test_jwt_validation_rejects_alg_none_wrong_alg_malformed_sub_and_legacy():
    # alg: none
    none_header = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode().rstrip("=")
    none_payload = (
        base64.urlsafe_b64encode(b'{"sub":"1","iat":100,"exp":9999999999}').decode().rstrip("=")
    )
    alg_none_token = f"{none_header}.{none_payload}."
    with pytest.raises(InvalidTokenError):
        read_user_id(alg_none_token, STRONG_SECRET, now=100)

    # Неподдерживаемый алгоритм HS384
    hs384_token = jwt.encode(
        {"sub": "1", "iat": 100, "exp": 200}, STRONG_SECRET, algorithm="HS384"
    )
    with pytest.raises(InvalidTokenError):
        read_user_id(hs384_token, STRONG_SECRET, now=150)

    # Некорректный sub
    for bad_sub in ["abc", "0", "-1", "01", ""]:
        bad_token = jwt.encode(
            {"sub": bad_sub, "iat": 100, "exp": 200}, STRONG_SECRET, algorithm="HS256"
        )
        with pytest.raises(InvalidTokenError):
            read_user_id(bad_token, STRONG_SECRET, now=150)

    # Отсутствует iat
    missing_iat = jwt.encode({"sub": "1", "exp": 200}, STRONG_SECRET, algorithm="HS256")
    with pytest.raises(InvalidTokenError):
        read_user_id(missing_iat, STRONG_SECRET, now=150)

    # Просроченный токен
    expired = issue_token(user_id=1, secret=STRONG_SECRET, ttl_seconds=10, now=100)
    with pytest.raises(InvalidTokenError):
        read_user_id(expired, STRONG_SECRET, now=110)

    # Старый двухсегментный HMAC-токен
    legacy_body = (
        base64.urlsafe_b64encode(json.dumps({"sub": 1, "exp": 9999999999}).encode())
        .decode()
        .rstrip("=")
    )
    legacy_sig = (
        base64.urlsafe_b64encode(
            hmac.new(STRONG_SECRET.encode(), legacy_body.encode(), hashlib.sha256).digest()
        )
        .decode()
        .rstrip("=")
    )
    with pytest.raises(InvalidTokenError):
        read_user_id(f"{legacy_body}.{legacy_sig}", STRONG_SECRET, now=100)


def test_guest_credentials_check_constraint_and_multiple_null_emails(api):
    from datetime import UTC, datetime

    from sqlalchemy.exc import IntegrityError

    client, factory = api
    now = datetime.now(UTC).replace(tzinfo=None)

    # Несколько гостей с email=NULL допускаются; дубликат non-null email запрещён.
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO users (is_guest, email, password_hash, last_active_at, "
                "guest_client_key_hash) VALUES "
                "(1, NULL, NULL, :now, 'hash-a'), (1, NULL, NULL, :now, 'hash-b')"
            ),
            {"now": now},
        )
        session.commit()

    invalid_inserts = [
        # гость с non-null email
        ("INSERT INTO users (is_guest, email, password_hash, last_active_at) "
         "VALUES (1, 'g@example.com', NULL, :now)"),
        # гость с non-null password_hash
        ("INSERT INTO users (is_guest, email, password_hash, last_active_at) "
         "VALUES (1, NULL, 'hash', :now)"),
        # гость без last_active_at
        ("INSERT INTO users (is_guest, email, password_hash, last_active_at) "
         "VALUES (1, NULL, NULL, NULL)"),
        # зарегистрированный с NULL email
        ("INSERT INTO users (is_guest, email, password_hash) VALUES (0, NULL, 'hash')"),
        # зарегистрированный с NULL password_hash
        ("INSERT INTO users (is_guest, email, password_hash) VALUES (0, 'r@example.com', NULL)"),
        # зарегистрированный с guest_client_key_hash
        ("INSERT INTO users (is_guest, email, password_hash, guest_client_key_hash) "
         "VALUES (0, 'r@example.com', 'hash', 'key-hash')"),
    ]
    for sql in invalid_inserts:
        with factory() as session:
            with pytest.raises(IntegrityError):
                session.execute(text(sql), {"now": now})
                session.commit()
            session.rollback()

    # Запрет дубликата non-null email через регистрацию
    first = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert first.status_code == 201
    dup = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert dup.status_code == 409


def test_guest_cannot_login_or_change_password_and_me_clears_stale_cookie(api):
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from app.services.auth import UnknownLoginError, login_user

    client, factory = api
    now = datetime.now(UTC).replace(tzinfo=None)
    settings = get_settings()
    secret = settings.auth_token_secret.get_secret_value()

    with factory() as session:
        session.execute(
            text(
                "INSERT INTO users (id, is_guest, email, password_hash, last_active_at, "
                "guest_client_key_hash) VALUES (50, 1, NULL, NULL, :now, 'hash-50')"
            ),
            {"now": now},
        )
        session.commit()

    # Сервисный login_user обязан отвергать is_guest=True даже если email совпал бы.
    class _FakeSession:
        def scalar(self, _stmt):
            return SimpleNamespace(
                id=50, email="ghost@example.com", password_hash="scrypt$fake", is_guest=True
            )

    with pytest.raises(UnknownLoginError):
        login_user(_FakeSession(), "ghost@example.com", PASSWORD, secret=secret, ttl_seconds=60)

    # HTTP login с несуществующим email возвращает 401
    assert (
        client.post("/api/auth/login", json={"email": "ghost@example.com", "password": PASSWORD})
        .status_code
        == 401
    )

    # change-password для гостя -> 403 Forbidden
    guest_token = issue_token(user_id=50, secret=secret, ttl_seconds=3600)
    change_resp = client.post(
        "/api/auth/change-password",
        json={"current_password": PASSWORD, "new_password": "new-password-1"},
        headers={"Authorization": f"Bearer {guest_token}"},
    )
    assert change_resp.status_code == 403

    # GET /api/auth/me с невалидной cookie -> 401 + Set-Cookie очистки
    client.cookies.set(settings.auth_cookie_name, "broken-token")
    stale_resp = client.get("/api/auth/me")
    assert stale_resp.status_code == 401
    assert "Max-Age=0" in stale_resp.headers["set-cookie"]
    assert f"{settings.auth_cookie_name}=" in stale_resp.headers["set-cookie"]

    # GET /api/auth/me без cookie с битым Bearer -> 401 без Set-Cookie
    client.cookies.clear()
    bearer_fail = client.get("/api/auth/me", headers={"Authorization": "Bearer bad"})
    assert bearer_fail.status_code == 401
    assert "set-cookie" not in bearer_fail.headers

    # GET /api/auth/me с валидным JWT, но просроченным last_active_at -> 401 + очистка cookie
    with factory() as session:
        session.execute(
            text("UPDATE users SET last_active_at = :old WHERE id = 50"),
            {"old": now - timedelta(days=settings.guest_retention_days + 1)},
        )
        session.commit()
    client.cookies.set(settings.auth_cookie_name, guest_token)
    expired_guest = client.get("/api/auth/me")
    assert expired_guest.status_code == 401
    assert "Max-Age=0" in expired_guest.headers["set-cookie"]
