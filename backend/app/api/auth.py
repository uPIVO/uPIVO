"""Маршруты регистрации, входа, апгрейда гостя, проверки текущей сессии и выхода."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.auth.tokens import issue_token
from app.core.auth import (
    authenticate_request,
    clear_auth_cookie,
    get_auth_secret,
    get_current_user,
    security,
    set_auth_cookie,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    CurrentUserResponse,
    LoginRequest,
    LoginResponse,
    RegisteredUser,
    RegisterRequest,
)
from app.services.auth import (
    DuplicateEmailError,
    GuestPasswordChangeError,
    GuestUpgradeConflictError,
    GuestUpgradeNotFoundError,
    InvalidRegistrationError,
    SamePasswordError,
    UnknownLoginError,
    WrongPasswordError,
    change_password,
    delete_user_account,
    login_user,
    register_user,
    upgrade_guest_account,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, DuplicateEmailError):
        raise HTTPException(status_code=409, detail="Email already registered") from exc
    if isinstance(exc, InvalidRegistrationError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, (UnknownLoginError, WrongPasswordError)):
        raise HTTPException(status_code=401, detail="Invalid email or password") from exc
    raise exc


@router.post(
    "/register",
    response_model=RegisteredUser,
    status_code=201,
    summary="Регистрация",
    description=(
        "Создаёт users по email и паролю. В базе хранится только password_hash. "
        "Повторный email — 409."
    ),
)
def post_register(
    payload: RegisterRequest,
    session: Annotated[Session, Depends(get_db)],
) -> RegisteredUser:
    try:
        user = register_user(session, payload.email, payload.password)
    except (DuplicateEmailError, InvalidRegistrationError) as exc:
        _raise_http(exc)
        raise
    assert user.email is not None
    return RegisteredUser(id=user.id, email=user.email, created_at=user.created_at)


@router.post(
    "/guest/upgrade",
    response_model=LoginResponse,
    summary="Преобразование гостевого воркспейса в аккаунт",
    description=(
        "Атомарно обновляет активного живого гостя на месте (с сохранением users.id, "
        "подписок, интересов, оценок, закладок, папок, дайджестов и статуса первичного запуска), "
        "устанавливает новый HttpOnly JWT cookie и возвращает LoginResponse."
    ),
)
def post_guest_upgrade(
    payload: RegisterRequest,
    response: Response,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> LoginResponse:
    settings = get_settings()
    try:
        upgraded = upgrade_guest_account(session, user.id, payload.email, payload.password)
    except GuestUpgradeNotFoundError as exc:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except GuestUpgradeConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (DuplicateEmailError, InvalidRegistrationError) as exc:
        _raise_http(exc)
        raise

    token = issue_token(
        user_id=upgraded.id,
        secret=get_auth_secret(),
        ttl_seconds=settings.auth_token_ttl_seconds,
    )
    set_auth_cookie(response, token, ttl_seconds=settings.auth_token_ttl_seconds, settings=settings)
    assert upgraded.email is not None
    return LoginResponse(
        token=token,
        user_id=upgraded.id,
        email=upgraded.email,
        is_guest=False,
    )


@router.post(
    "/login",
    response_model=LoginResponse,
    summary="Вход",
    description=(
        "Проверяет email и пароль, устанавливает HttpOnly JWT cookie и возвращает токен в теле "
        "ответа для совместимости с API-клиентами. Неизвестный email или неверный пароль — 401."
    ),
)
def post_login(
    payload: LoginRequest,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> LoginResponse:
    settings = get_settings()
    try:
        result = login_user(
            session,
            payload.email,
            payload.password,
            secret=get_auth_secret(),
            ttl_seconds=settings.auth_token_ttl_seconds,
        )
    except (UnknownLoginError, WrongPasswordError, InvalidRegistrationError) as exc:
        _raise_http(exc)
        raise
    set_auth_cookie(
        response,
        result.token,
        ttl_seconds=settings.auth_token_ttl_seconds,
        settings=settings,
    )
    assert result.user.email is not None
    return LoginResponse(
        token=result.token,
        user_id=result.user.id,
        email=result.user.email,
        is_guest=False,
    )


@router.get(
    "/me",
    response_model=CurrentUserResponse,
    summary="Текущий пользователь",
    description=(
        "Возвращает user_id, email и is_guest аутентифицированного пользователя "
        "по cookie или Bearer. При 401 очищает протухший cookie, если он был передан."
    ),
)
def get_me(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CurrentUserResponse | JSONResponse:
    try:
        user = authenticate_request(request, credentials, session)
    except HTTPException as exc:
        if exc.status_code == 401 and settings.auth_cookie_name in request.cookies:
            error_response = JSONResponse(
                status_code=401,
                content={"detail": exc.detail},
                headers=exc.headers,
            )
            clear_auth_cookie(error_response, settings=settings)
            return error_response
        raise
    return CurrentUserResponse(
        user_id=user.id,
        email=user.email,
        is_guest=user.is_guest,
        guest_unrestricted_mode=settings.guest_unrestricted_mode,
    )


@router.post(
    "/logout",
    status_code=204,
    summary="Выход",
    description=(
        "Идемпотентно очищает HttpOnly session cookie без обращения к серверному хранилищу."
    ),
)
def post_logout(response: Response) -> None:
    clear_auth_cookie(response)


@router.post(
    "/change-password",
    status_code=204,
    summary="Смена пароля",
    description=(
        "Проверяет текущий пароль и обновляет его на новый (8–128 символов). "
        "Требуется действующая сессия зарегистрированного пользователя."
    ),
)
def post_change_password(
    payload: ChangePasswordRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> None:
    try:
        change_password(session, user, payload.current_password, payload.new_password)
    except GuestPasswordChangeError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except WrongPasswordError as exc:
        raise HTTPException(status_code=400, detail="Текущий пароль указан неверно") from exc
    except SamePasswordError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except InvalidRegistrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete(
    "/me",
    status_code=204,
    summary="Удаление аккаунта",
    description=(
        "Удаляет учётную запись и все личные данные пользователя (включая живого гостя), "
        "сохраняя общие источники и публикации, и очищает HttpOnly session cookie."
    ),
)
def delete_me(
    response: Response,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> None:
    delete_user_account(session, user.id)
    clear_auth_cookie(response)
