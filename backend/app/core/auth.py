"""Двухрежимная JWT-аутентификация: HttpOnly cookie (приоритет) и Bearer fallback."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.auth.tokens import InvalidTokenError, read_user_id
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User

security = HTTPBearer(auto_error=False)


def get_auth_secret() -> str:
    """Возвращает секрет подписи JWT или завершается с 503, если секрет не настроен."""
    secret = get_settings().auth_token_secret.get_secret_value()
    if len(secret) < 32 or secret == "dev-only-change-me":
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return secret


def set_auth_cookie(
    response: Response,
    token: str,
    *,
    ttl_seconds: int | None = None,
    settings: Settings | None = None,
) -> None:
    """Устанавливает HttpOnly session cookie с едиными настройками безопасности."""
    conf = settings if settings is not None else get_settings()
    max_age = conf.auth_token_ttl_seconds if ttl_seconds is None else ttl_seconds
    response.set_cookie(
        key=conf.auth_cookie_name,
        value=token,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=conf.effective_auth_cookie_secure,
        samesite=conf.auth_cookie_samesite,
    )


def clear_auth_cookie(
    response: Response,
    *,
    settings: Settings | None = None,
) -> None:
    """Удаляет HttpOnly session cookie с теми же параметрами path/secure/samesite."""
    conf = settings if settings is not None else get_settings()
    response.delete_cookie(
        key=conf.auth_cookie_name,
        path="/",
        httponly=True,
        secure=conf.effective_auth_cookie_secure,
        samesite=conf.auth_cookie_samesite,
    )


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _normalize_utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _touch_guest_activity(
    user: User,
    db: Session,
    *,
    now: datetime,
    interval_seconds: int,
) -> User:
    if db.new or db.dirty or db.deleted:
        return user
    last_active = _normalize_utc_naive(user.last_active_at) if user.last_active_at else None
    if last_active is not None and (now - last_active).total_seconds() < interval_seconds:
        return user

    touch_cutoff = now - timedelta(seconds=interval_seconds)
    result = db.execute(
        update(User)
        .where(
            User.id == user.id,
            User.is_guest.is_(True),
            or_(User.last_active_at.is_(None), User.last_active_at <= touch_cutoff),
        )
        .values(last_active_at=now)
    )
    if result.rowcount:
        db.commit()
    else:
        db.rollback()
    refreshed = db.get(User, user.id)
    if refreshed is None:
        raise _unauthorized()
    return refreshed


def _resolve_user_from_token(token: str, db: Session) -> User:
    try:
        user_id = read_user_id(token, get_auth_secret())
    except InvalidTokenError as exc:
        raise _unauthorized() from exc

    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized()

    if user.is_guest:
        settings = get_settings()
        now = _utc_now()
        anchor = _normalize_utc_naive(user.last_active_at or user.created_at)
        cutoff = now - timedelta(days=settings.guest_retention_days)
        # Fail-closed: неактивный гость получает 401 даже при неистёкшем exp JWT.
        if anchor < cutoff:
            raise _unauthorized()
        user = _touch_guest_activity(
            user,
            db,
            now=now,
            interval_seconds=settings.guest_activity_touch_interval_seconds,
        )

    return user


def authenticate_request(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    db: Session,
) -> User:
    """Аутентифицирует запрос по HttpOnly cookie (fail-closed) или Bearer fallback."""
    settings = get_settings()
    if settings.auth_cookie_name in request.cookies:
        token = request.cookies.get(settings.auth_cookie_name, "")
    elif credentials is not None:
        token = credentials.credentials
    else:
        raise _unauthorized()

    return _resolve_user_from_token(token, db)


def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    """Проверяет JWT из HttpOnly cookie (fail-closed) или из Authorization: Bearer."""
    return authenticate_request(request, credentials, db)


def get_optional_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    db: Annotated[Session, Depends(get_db)],
) -> User | None:
    """Возвращает User для валидной сессии, None для чистого гостя и 401 при битых кредах.

    Политика fail-closed: наличие cookie `upivo_session` (даже пустой/просроченной/битой)
    никогда не откатывается к Bearer или гостевому режиму; любой заголовок `Authorization`
    с неверной схемой или токеном также отклоняется с 401.
    """
    settings = get_settings()
    if settings.auth_cookie_name in request.cookies:
        token = request.cookies.get(settings.auth_cookie_name, "")
        return _resolve_user_from_token(token, db)

    if "authorization" in request.headers:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise _unauthorized()
        return _resolve_user_from_token(credentials.credentials, db)

    return None


def get_optional_current_user_id(
    user: Annotated[User | None, Depends(get_optional_current_user)],
) -> int | None:
    """Возвращает user_id для валидной сессии, None для чистого гостя и 401 при битых кредах."""
    return user.id if user is not None else None


def get_current_user_id(
    user: Annotated[User, Depends(get_current_user)],
) -> int:
    """Возвращает идентификатор аутентифицированного пользователя."""
    return user.id


def require_registered_user(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Требует аутентифицированного зарегистрированного (не гостевого) пользователя."""
    if user.is_guest:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "GUEST_NOT_ALLOWED",
                "message": (
                    "Чтобы загрузить подписки из вашего аккаунта, "
                    "сначала создайте аккаунт Upivo — это займёт 20 секунд."
                ),
            },
        )
    return user


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"}
    )
