"""Схемы запросов и ответов регистрации, входа и текущей сессии."""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.auth.email import normalize_email
from app.schemas.catalog import SourceAttachRequest
from app.schemas.interest import InterestCreateRequest
from app.schemas.onboarding import InitialRunStatusResponse


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    sources: list[SourceAttachRequest] | None = Field(default=None, max_length=50)
    interests: list[InterestCreateRequest] | None = Field(default=None, max_length=50)
    complete_onboarding: bool = False

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        return normalize_email(value)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        return normalize_email(value)


class RegisteredUser(BaseModel):
    id: int
    email: str
    created_at: datetime
    token: str | None = None
    token_type: str = "bearer"
    is_guest: bool = False
    initial_run: InitialRunStatusResponse | None = None


class LoginResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    user_id: int
    email: str
    is_guest: bool = False


class CurrentUserResponse(BaseModel):
    user_id: int
    email: str | None
    is_guest: bool = False
    guest_unrestricted_mode: bool = False


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)
