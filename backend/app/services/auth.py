"""Create a user and check email plus password. Does not guard other APIs."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.email import normalize_email
from app.auth.passwords import hash_password, verify_password
from app.auth.tokens import issue_token
from app.core.config import get_settings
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
from app.schemas.catalog import SourceAttachRequest
from app.schemas.interest import InterestCreateRequest
from app.services.source_parsing import parse_source_input
from app.services.source_verification import GuestIP, verify_and_resolve_source
from app.services.user_interests import normalize_interest_text
from app.services.user_sources import (
    _EXTERNAL_ID_TYPES,
    SourceQuotaExceededError,
    _get_or_create_source,
    _has_health_columns,
    _identity_from_resolved,
    _SourceIdentity,
)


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


class GuestPasswordChangeError(PermissionError):
    """Смена пароля недоступна для гостевого воркспейса."""


class GuestUpgradeConflictError(Exception):
    """Пользователь уже является зарегистрированным аккаунтом."""


class GuestUpgradeNotFoundError(LookupError):
    """Гостевой воркспейс не найден (например, был удалён конкурентно)."""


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


def register_user_with_onboarding(
    session: Session,
    email: str,
    password: str,
    *,
    sources: Sequence[SourceAttachRequest] | None = None,
    interests: Sequence[InterestCreateRequest] | None = None,
    client_ip: str = "unknown",
) -> User:
    """Атомарно создаёт пользователя, привязывает источники и интересы в одной транзакции БД.

    Все проверки валидации, SSRF и per-IP rate limit источников выполняются до открытия
    транзакции записи; при любой ошибке в транзакции выполняется полный rollback.
    """
    normalized = _email(email)
    if not 8 <= len(password) <= 128:
        raise InvalidRegistrationError("Password must be 8 to 128 characters")

    unique_interests = _normalize_unique_interests(interests or ())

    # Закрываем возможную read-транзакцию до внешних сетевых/SSRF-проверок.
    if session.in_transaction():
        session.rollback()

    source_identities = _verify_and_deduplicate_sources(sources or (), client_ip=client_ip)
    max_active = get_settings().max_active_sources_per_user
    if len(source_identities) > max_active:
        raise SourceQuotaExceededError(
            max_active=max_active,
            active_count=len(source_identities),
        )
    password_hash = hash_password(password)
    current_time = _now()

    # Вызываем introspection до первой записи, чтобы на SQLite StaticPool не откатить tx.
    has_health = _has_health_columns(session) if source_identities else False

    try:
        if session.scalar(select(User.id).where(User.email == normalized)) is not None:
            session.rollback()
            raise DuplicateEmailError(normalized)

        user = User(
            email=normalized,
            password_hash=password_hash,
            is_guest=False,
            created_at=current_time,
        )
        session.add(user)
        session.flush()

        for identity in source_identities:
            source = _get_or_create_source(session, identity, has_health=has_health)
            session.add(
                UserSource(
                    user_id=user.id,
                    source_id=source.id,
                    enabled=True,
                    created_at=current_time,
                )
            )

        for text in unique_interests:
            session.add(
                UserInterest(
                    user_id=user.id,
                    text=text,
                    created_at=current_time,
                )
            )

        session.commit()
    except DuplicateEmailError:
        raise
    except IntegrityError:
        session.rollback()
        if session.scalar(select(User.id).where(User.email == normalized)) is not None:
            raise DuplicateEmailError(normalized) from None
        raise
    except Exception:
        session.rollback()
        raise

    session.refresh(user)
    return user


def _verify_and_deduplicate_sources(
    sources: Sequence[SourceAttachRequest],
    *,
    client_ip: str,
) -> list[_SourceIdentity]:
    actor = GuestIP(client_ip)
    identities: list[_SourceIdentity] = []
    seen: set[tuple[str, str]] = set()
    for item in sources:
        parsed = parse_source_input(item.url, expected_platform=item.type)
        resolved = verify_and_resolve_source(parsed, actor=actor)
        identity = _identity_from_resolved(resolved, custom_name=item.name)
        dedup_key = _source_dedup_key(identity)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        identities.append(identity)
    return identities


def _source_dedup_key(identity: _SourceIdentity) -> tuple[str, str]:
    if identity.external_id is not None and identity.type in _EXTERNAL_ID_TYPES:
        return (identity.type.value, f"ext:{identity.external_id}")
    return (identity.type.value, f"url:{identity.canonical_url}")


def _normalize_unique_interests(interests: Sequence[InterestCreateRequest]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for item in interests:
        cleaned = normalize_interest_text(item.text)
        folded = cleaned.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        unique.append(cleaned)
    return unique


def upgrade_guest_account(
    session: Session,
    user_id: int,
    email: str,
    password: str,
) -> User:
    """Переводит активного живого гостя в зарегистрированный аккаунт с сохранением users.id."""
    normalized = _email(email)
    if not 8 <= len(password) <= 128:
        raise InvalidRegistrationError("Password must be 8 to 128 characters")
    password_hash = hash_password(password)

    user = session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        session.rollback()
        raise GuestUpgradeNotFoundError(str(user_id))
    if not user.is_guest:
        session.rollback()
        raise GuestUpgradeConflictError("Аккаунт уже зарегистрирован")
    if session.scalar(select(User.id).where(User.email == normalized)) is not None:
        session.rollback()
        raise DuplicateEmailError(normalized)

    user.email = normalized
    user.password_hash = password_hash
    user.is_guest = False
    user.guest_client_key_hash = None
    user.updated_at = _now()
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
    if user is None or user.is_guest or not user.password_hash:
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
    if user.is_guest or not user.password_hash:
        raise GuestPasswordChangeError(
            "Смена пароля недоступна в гостевом режиме. Сначала создайте аккаунт."
        )
    if not verify_password(current_password, user.password_hash):
        raise WrongPasswordError(user.email or str(user.id))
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


def cleanup_expired_guests(
    session: Session,
    *,
    retention_days: int | None = None,
    batch_size: int | None = None,
    now: datetime | None = None,
) -> dict[str, int | str]:
    """Удаляет истёкших невостребованных гостей ограниченным батчем без касания каталога."""
    settings = get_settings()
    days = settings.guest_retention_days if retention_days is None else retention_days
    limit = settings.guest_cleanup_batch_size if batch_size is None else batch_size
    current_time = _normalize_utc_naive(now) if now is not None else _now()
    cutoff = current_time - timedelta(days=days)

    anchor = func.coalesce(User.last_active_at, User.created_at)
    candidate_ids = list(
        session.scalars(
            select(User.id)
            .where(User.is_guest.is_(True), anchor < cutoff)
            .order_by(User.last_active_at.asc(), User.id.asc())
            .limit(limit)
        ).all()
    )
    if not candidate_ids:
        return {"status": "completed", "checked": 0, "deleted": 0}

    is_postgres = session.get_bind().dialect.name == "postgresql"
    deleted = 0
    for uid in candidate_ids:
        lock_stmt = select(User.id).where(
            User.id == uid,
            User.is_guest.is_(True),
            anchor < cutoff,
        )
        if is_postgres:
            # Не конкурируем с параллельным POST /api/auth/guest/upgrade.
            lock_stmt = lock_stmt.with_for_update(skip_locked=True)
        locked_id = session.scalar(lock_stmt)
        if locked_id is None:
            session.rollback()
            continue
        delete_user_account(session, locked_id)
        deleted += 1

    return {"status": "completed", "checked": len(candidate_ids), "deleted": deleted}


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


def _normalize_utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)
