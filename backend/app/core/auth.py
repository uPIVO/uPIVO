"""Двухрежимная JWT-аутентификация: HttpOnly cookie (приоритет) и Bearer fallback."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth.tokens import InvalidTokenError, read_user_id
from app.core.config import get_settings
from app.db.session import get_db
from app.models.user import User

security = HTTPBearer(auto_error=False)


def get_auth_secret() -> str:
    """Возвращает секрет подписи JWT или завершается с 503, если секрет не настроен."""
    secret = get_settings().auth_token_secret.get_secret_value()
    if len(secret) < 32 or secret == "dev-only-change-me":
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return secret


def _resolve_user_from_token(token: str, db: Session) -> User:
    try:
        user_id = read_user_id(token, get_auth_secret())
    except InvalidTokenError as exc:
        raise _unauthorized() from exc

    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized()
    return user


def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    """Проверяет JWT из HttpOnly cookie (fail-closed) или из Authorization: Bearer."""
    settings = get_settings()
    if settings.auth_cookie_name in request.cookies:
        token = request.cookies.get(settings.auth_cookie_name, "")
    elif credentials is not None:
        token = credentials.credentials
    else:
        raise _unauthorized()

    return _resolve_user_from_token(token, db)


def get_optional_current_user_id(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    db: Annotated[Session, Depends(get_db)],
) -> int | None:
    """Возвращает user_id для валидной сессии, None для чистого гостя и 401 при битых кредах.

    Политика fail-closed: наличие cookie `upivo_session` (даже пустой/просроченной/битой)
    никогда не откатывается к Bearer или гостевому режиму; любой заголовок `Authorization`
    с неверной схемой или токеном также отклоняется с 401.
    """
    settings = get_settings()
    if settings.auth_cookie_name in request.cookies:
        token = request.cookies.get(settings.auth_cookie_name, "")
        return _resolve_user_from_token(token, db).id

    if "authorization" in request.headers:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise _unauthorized()
        return _resolve_user_from_token(credentials.credentials, db).id

    return None


def get_current_user_id(
    user: Annotated[User, Depends(get_current_user)],
) -> int:
    """Возвращает идентификатор аутентифицированного пользователя."""
    return user.id


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"}
    )
