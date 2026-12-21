"""Create a user and check email plus password. Does not guard other APIs."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.email import normalize_email
from app.auth.passwords import hash_password, verify_password
from app.auth.tokens import issue_token
from app.db.introspect import has_table
from app.models.digest import Digest, DigestItem
from app.models.digest_setting import UserDigestSetting
from app.models.favorite import Favorite
from app.models.feed_item_folder import FeedItemFolder
from app.models.feedback import Feedback
from app.models.folder import Folder
from app.models.user import User
from app.models.user_initial_run import UserInitialRun
from app.models.user_interest import UserInterest
from app.models.user_item_score import UserItemScore
from app.models.user_source import UserSource


class InvalidRegistrationError(ValueError):
    """Email or password cannot be stored."""


class DuplicateEmailError(Exception):
    """users.email is already taken."""


class UnknownLoginError(LookupError):
    """No users row has this email."""


class WrongPasswordError(Exception):
    """The password does not match password_hash."""


class SamePasswordError(ValueError):
    """Новый пароль совпадает с текущим."""


@dataclass(frozen=True)
class LoginResult:
    token: str
    user: User


def register_user(session: Session, email: str, password: str) -> User:
    """Insert users.email and a scrypt password_hash. The password is not stored."""
    normalized = _email(email)
    if not 8 <= len(password) <= 128:
        raise InvalidRegistrationError("Password must be 8 to 128 characters")
    if session.scalar(select(User.id).where(User.email == normalized)) is not None:
        raise DuplicateEmailError(normalized)
    user = User(email=normalized, password_hash=hash_password(password), created_at=_now())
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise DuplicateEmailError(normalized) from None
    session.refresh(user)
    return user


def login_user(
    session: Session,
    email: str,
    password: str,
    *,
    secret: str,
    ttl_seconds: int,
) -> LoginResult:
    """Check the password and return a signed token for this user."""
    normalized = _email(email)
    user = session.scalar(select(User).where(User.email == normalized))
    if user is None:
        raise UnknownLoginError(normalized)
    if not verify_password(password, user.password_hash):
        raise WrongPasswordError(normalized)
    token = issue_token(user_id=user.id, secret=secret, ttl_seconds=ttl_seconds)
    return LoginResult(token=token, user=user)


def change_password(
    session: Session,
    user: User,
    current_password: str,
    new_password: str,
) -> None:
    """Проверяет текущий пароль и сохраняет новый scrypt-хеш."""
    if not verify_password(current_password, user.password_hash):
        raise WrongPasswordError(user.email)
    if not 8 <= len(new_password) <= 128:
        raise InvalidRegistrationError("Пароль должен содержать от 8 до 128 символов")
    if new_password == current_password:
        raise SamePasswordError("Новый пароль должен отличаться от текущего")
    user.password_hash = hash_password(new_password)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise


def delete_user_account(session: Session, user_id: int) -> None:
    """Удаляет пользователя и все его личные записи, не затрагивая общий контент."""
    # Проверяем наличие таблиц до первой записи в транзакции: на SQLite со StaticPool
    # вызов inspect(engine) откатывает незафиксированные изменения на общем соединении.
    has_digests = has_table(session, "digests")
    has_digest_items = has_digests and has_table(session, "digest_items")
    has_digest_settings = has_table(session, "user_digest_settings")
    has_favorites = has_table(session, "favorites")
    has_folders = has_table(session, "folders")
    has_feed_item_folders = has_folders and has_table(session, "feed_item_folders")
    has_feedback = has_table(session, "feedback")
    has_scores = has_table(session, "user_item_scores")
    has_interests = has_table(session, "user_interests")
    has_user_sources = has_table(session, "user_sources")
    has_initial_runs = has_table(session, "user_initial_runs")

    try:
        if has_digests:
            digest_ids = select(Digest.id).where(Digest.user_id == user_id)
            if has_digest_items:
                session.execute(delete(DigestItem).where(DigestItem.digest_id.in_(digest_ids)))
            session.execute(delete(Digest).where(Digest.user_id == user_id))

        if has_digest_settings:
            session.execute(delete(UserDigestSetting).where(UserDigestSetting.user_id == user_id))

        if has_favorites:
            session.execute(delete(Favorite).where(Favorite.user_id == user_id))

        if has_folders:
            folder_ids = select(Folder.id).where(Folder.user_id == user_id)
            if has_feed_item_folders:
                session.execute(
                    delete(FeedItemFolder).where(FeedItemFolder.folder_id.in_(folder_ids))
                )
            # Сбрасываем self-FK parent_id перед удалением строк (важно для PostgreSQL).
            session.execute(
                update(Folder).where(Folder.user_id == user_id).values(parent_id=None)
            )
            session.execute(delete(Folder).where(Folder.user_id == user_id))

        if has_feedback:
            session.execute(delete(Feedback).where(Feedback.user_id == user_id))

        if has_scores:
            session.execute(delete(UserItemScore).where(UserItemScore.user_id == user_id))

        if has_interests:
            session.execute(delete(UserInterest).where(UserInterest.user_id == user_id))

        if has_user_sources:
            session.execute(delete(UserSource).where(UserSource.user_id == user_id))

        if has_initial_runs:
            session.execute(delete(UserInitialRun).where(UserInitialRun.user_id == user_id))

        session.execute(delete(User).where(User.id == user_id))
        session.commit()
    except Exception:
        session.rollback()
        raise


def _email(value: str) -> str:
    try:
        return normalize_email(value)
    except ValueError as exc:
        raise InvalidRegistrationError("Invalid email") from exc


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)
