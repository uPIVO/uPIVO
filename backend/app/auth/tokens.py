"""Выпуск и проверка стандартных JWT (RFC 7519, HS256)."""

import time

import jwt

JWT_ALGORITHM = "HS256"


class InvalidTokenError(ValueError):
    """Токен отсутствует, повреждён, подделан или просрочен."""


def issue_token(*, user_id: int, secret: str, ttl_seconds: int, now: int | None = None) -> str:
    """Выпускает подписанный HS256 JWT с claims sub, iat и exp."""
    if user_id < 1:
        raise ValueError("user_id must be positive")
    if not secret:
        raise ValueError("auth token secret is empty")
    if ttl_seconds < 1:
        raise ValueError("ttl_seconds must be positive")
    issued_at = int(time.time()) if now is None else now
    payload = {
        "sub": str(user_id),
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def read_user_id(token: str, secret: str, *, now: int | None = None) -> int:
    """Проверяет HS256 JWT и возвращает users.id из claim sub."""
    if not secret:
        raise InvalidTokenError("auth token secret is empty")
    if not token or not token.isascii() or len(token) > 4096:
        raise InvalidTokenError("malformed token")
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={
                "require": ["sub", "iat", "exp"],
                "verify_signature": True,
                "verify_exp": False,
                "verify_iat": False,
            },
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("invalid token") from exc

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.isascii() or not sub.isdigit():
        raise InvalidTokenError("malformed sub claim")
    user_id = int(sub)
    if user_id < 1 or str(user_id) != sub:
        raise InvalidTokenError("malformed sub claim")

    issued_at = payload.get("iat")
    if not isinstance(issued_at, int) or isinstance(issued_at, bool) or issued_at < 0:
        raise InvalidTokenError("malformed iat claim")

    expires_at = payload.get("exp")
    if not isinstance(expires_at, int) or isinstance(expires_at, bool):
        raise InvalidTokenError("malformed exp claim")

    current = int(time.time()) if now is None else now
    if expires_at <= current:
        raise InvalidTokenError("expired token")
    return user_id
