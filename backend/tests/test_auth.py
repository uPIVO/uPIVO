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
                "id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE, "
                "password_hash TEXT NOT NULL, created_at DATETIME, updated_at DATETIME)"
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
    assert cookie_me.json() == {"user_id": user_id, "email": EMAIL}

    # Аутентификация по Bearer fallback без cookie.
    client.cookies.clear()
    bearer_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert bearer_me.status_code == 200
    assert bearer_me.json() == {"user_id": user_id, "email": EMAIL}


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
