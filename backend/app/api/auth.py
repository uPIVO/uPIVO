"""Маршруты регистрации, входа, проверки текущей сессии и выхода."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.core.auth import get_auth_secret, get_current_user
from app.core.config import get_settings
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
    InvalidRegistrationError,
    SamePasswordError,
    UnknownLoginError,
    WrongPasswordError,
    change_password,
    delete_user_account,
    login_user,
    register_user,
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
    return RegisteredUser(id=user.id, email=user.email, created_at=user.created_at)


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
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=result.token,
        max_age=settings.auth_token_ttl_seconds,
        path="/",
        httponly=True,
        secure=settings.effective_auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
    )
    return LoginResponse(token=result.token, user_id=result.user.id, email=result.user.email)


@router.get(
    "/me",
    response_model=CurrentUserResponse,
    summary="Текущий пользователь",
    description=(
        "Возвращает user_id и email аутентифицированного пользователя по cookie или Bearer."
    ),
)
def get_me(
    user: Annotated[User, Depends(get_current_user)],
) -> CurrentUserResponse:
    return CurrentUserResponse(user_id=user.id, email=user.email)


@router.post(
    "/logout",
    status_code=204,
    summary="Выход",
    description=(
        "Идемпотентно очищает HttpOnly session cookie без обращения к серверному хранилищу."
    ),
)
def post_logout(response: Response) -> None:
    _clear_auth_cookie(response)


@router.post(
    "/change-password",
    status_code=204,
    summary="Смена пароля",
    description=(
        "Проверяет текущий пароль и обновляет его на новый (8–128 символов). "
        "Требуется действующая сессия."
    ),
)
def post_change_password(
    payload: ChangePasswordRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> None:
    try:
        change_password(session, user, payload.current_password, payload.new_password)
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
        "Удаляет учётную запись и все личные данные пользователя, сохраняя общие источники "
        "и публикации, и очищает HttpOnly session cookie."
    ),
)
def delete_me(
    response: Response,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> None:
    delete_user_account(session, user.id)
    _clear_auth_cookie(response)


def _clear_auth_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.auth_cookie_name,
        path="/",
        httponly=True,
        secure=settings.effective_auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
    )
