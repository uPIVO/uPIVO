"""Attach and enable global sources for one user.

sources stays one row per channel. user_sources is the per-user link.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from sqlalchemy import case, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app.connectors.base import InvalidSourceError
from app.connectors.habr.client import HabrClient
from app.connectors.telegram.client import normalize_channel_source
from app.connectors.telegram.errors import TelegramChannelAccessError
from app.connectors.youtube.urls import RSS_CHANNEL_RE, canonical_channel_url, parse_channel_url
from app.db.introspect import has_column
from app.models.enums import SourceType
from app.models.source import Source
from app.models.user_source import UserSource
from app.schemas.catalog import SourceLinkResponse, SourcePreviewResponse
from app.services.reddit import normalize_subreddit
from app.services.users import require_user

_EXTERNAL_ID_TYPES = frozenset({SourceType.YOUTUBE, SourceType.HABR, SourceType.REDDIT})
_MANUAL_CHECK_COOLDOWN_SECONDS = 60
_SUPPORTED_PREVIEW_MESSAGE = (
    "Неподдерживаемая или некорректная ссылка. "
    "Поддерживаются только Telegram, Habr, Reddit и YouTube."
)


class InvalidSourceAttachError(ValueError):
    """The type and URL do not identify a catalog source."""


class UnknownSourceLinkError(LookupError):
    """This user has no user_sources row for the source."""


class DuplicateSourceLinkError(Exception):
    """Пользователь уже подключён к указанному источнику."""


class SourceDisabledError(Exception):
    """Источник отключён и не может быть проверен вручную."""


class SourceCheckCooldownError(Exception):
    """Превышен лимит частоты ручной проверки источника."""

    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Повторная проверка доступна через {retry_after_seconds} сек.")


def _has_health_columns(session: Session) -> bool:
    return (
        has_column(session, "sources", "sync_status")
        and has_column(session, "sources", "last_error")
        and has_column(session, "sources", "last_manual_check_at")
    )


def _has_display_name_column(session: Session) -> bool:
    return has_column(session, "user_sources", "display_name")


def _load_source(session: Session, source_id: int, *, has_health: bool) -> Source | None:
    stmt = select(Source).where(Source.id == source_id)
    if has_health:
        stmt = stmt.options(
            undefer(Source.sync_status),
            undefer(Source.last_error),
            undefer(Source.last_manual_check_at),
        )
    return session.scalar(stmt)


def list_sources(session: Session, user_id: int) -> list[SourceLinkResponse]:
    require_user(session, user_id)
    has_health = _has_health_columns(session)
    has_display_name = _has_display_name_column(session)
    stmt = (
        select(UserSource, Source)
        .join(Source, Source.id == UserSource.source_id)
        .where(UserSource.user_id == user_id)
        .order_by(UserSource.id)
    )
    if has_health:
        stmt = stmt.options(
            undefer(Source.sync_status),
            undefer(Source.last_error),
            undefer(Source.last_manual_check_at),
        )
    if has_display_name:
        stmt = stmt.options(undefer(UserSource.display_name))
    rows = session.execute(stmt).all()
    return [
        _link_response(link, source, has_health=has_health, has_display_name=has_display_name)
        for link, source in rows
    ]


def preview_source(session: Session, url: str) -> SourcePreviewResponse:
    """Локально разбирает URL источника и проверяет, есть ли он уже в общей таблице sources."""
    identity, preview_external_id = _detect_platform_and_identity(url)
    has_health = _has_health_columns(session)
    existing = _find_source(session, identity, has_health=has_health)
    if existing is not None:
        return SourcePreviewResponse(
            platform=existing.type,
            canonical_url=existing.canonical_url,
            external_id=existing.external_id or preview_external_id,
            name=existing.name,
            existing_source_id=existing.id,
        )
    return SourcePreviewResponse(
        platform=identity.type,
        canonical_url=identity.canonical_url,
        external_id=preview_external_id,
        name=identity.name,
        existing_source_id=None,
    )


def attach_source(
    session: Session,
    user_id: int,
    source_type: SourceType,
    url: str,
    name: str | None,
) -> tuple[SourceLinkResponse, bool]:
    """Link the user to a global source. Returns the link and whether it is new."""
    require_user(session, user_id)
    has_health = _has_health_columns(session)
    identity = _identity(source_type, url, name)
    source = _get_or_create_source(session, identity, has_health=has_health)
    link, created = _get_or_create_link(session, user_id, source.id)
    response = _link_response(link, source, has_health=has_health)
    activated = created and link.enabled
    source_id = source.id
    _commit(session)
    if activated:
        _notify_source_activated(user_id, source_id)
    return response, created


def set_source_enabled(
    session: Session, user_id: int, source_id: int, enabled: bool
) -> SourceLinkResponse:
    """Flip user_sources.enabled. The shared sources row stays."""
    return update_source(session, user_id, source_id, enabled=enabled)


def update_source(
    session: Session,
    user_id: int,
    source_id: int,
    *,
    enabled: bool | None = None,
    url: str | None = None,
    name: str | None = None,
) -> SourceLinkResponse:
    """Обновляет enabled, ссылку и/или персональное отображаемое название источника."""
    require_user(session, user_id)
    has_health = _has_health_columns(session)
    has_display_name = _has_display_name_column(session)
    link = _find_link(session, user_id, source_id, has_display_name=has_display_name)
    if link is None:
        raise UnknownSourceLinkError(source_id)
    source = _load_source(session, source_id, has_health=has_health)
    if source is None:
        raise UnknownSourceLinkError(source_id)

    cleaned_name: str | None = None
    if name is not None:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise InvalidSourceAttachError("Название источника не может быть пустым")
        if not has_display_name:
            raise InvalidSourceAttachError(
                "Персональное переименование источников недоступно: требуется миграция БД."
            )

    changed_to_enabled = False
    relinked = False
    if url is not None:
        # Не передаём пользовательский name в общую таблицу sources —
        # псевдоним хранится только в user_sources.display_name.
        identity, _ = _detect_platform_and_identity(url)
        existing_target = _find_source(session, identity, has_health=has_health)
        if existing_target is None:
            target_source = _create_source(
                session,
                identity,
                initial_sync_status="syncing" if has_health else None,
                has_health=has_health,
            )
        else:
            target_source = existing_target

        if target_source.id != source.id:
            if (
                _find_link(
                    session,
                    user_id,
                    target_source.id,
                    has_display_name=has_display_name,
                )
                is not None
            ):
                raise DuplicateSourceLinkError("Этот источник уже подключён")
            link.source_id = target_source.id
            if has_display_name and cleaned_name is None:
                link.display_name = None
            source = target_source
            relinked = True
            changed_to_enabled = True

    if cleaned_name is not None:
        link.display_name = cleaned_name[:255]

    if enabled is not None:
        if enabled and not link.enabled:
            changed_to_enabled = True
        link.enabled = enabled

    if relinked:
        try:
            session.flush()
        except IntegrityError as exc:
            session.rollback()
            raise DuplicateSourceLinkError("Этот источник уже подключён") from exc

    response = _link_response(
        link,
        source,
        has_health=has_health,
        has_display_name=has_display_name,
    )
    target_source_id = source.id
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if relinked:
            raise DuplicateSourceLinkError("Этот источник уже подключён") from exc
        raise
    except Exception:
        session.rollback()
        raise
    if changed_to_enabled and link.enabled:
        _notify_source_activated(user_id, target_source_id)
    return response


def check_source(
    session: Session,
    user_id: int,
    source_id: int,
) -> SourceLinkResponse:
    """Запускает неблокирующую повторную проверку источника с атомарным лимитом 1 раз в 60 сек."""
    require_user(session, user_id)
    has_health = _has_health_columns(session)
    has_display_name = _has_display_name_column(session)
    link = _find_link(session, user_id, source_id, has_display_name=has_display_name)
    if link is None:
        raise UnknownSourceLinkError(source_id)
    if not link.enabled:
        raise SourceDisabledError("Источник отключён. Включите его перед повторной проверкой.")
    source = _load_source(session, source_id, has_health=has_health)
    if source is None:
        raise UnknownSourceLinkError(source_id)

    now = _now()
    if has_health:
        cutoff = now - timedelta(seconds=_MANUAL_CHECK_COOLDOWN_SECONDS)
        stmt = (
            update(Source)
            .where(
                Source.id == source_id,
                or_(
                    Source.last_manual_check_at.is_(None),
                    Source.last_manual_check_at <= cutoff,
                ),
            )
            .values(
                last_manual_check_at=now,
                last_error=None,
                sync_status=case(
                    (Source.sync_status == "error", "syncing"),
                    else_=Source.sync_status,
                ),
            )
            .execution_options(synchronize_session=False)
        )
        result = session.execute(stmt)
        if result.rowcount != 1:
            session.rollback()
            fresh_row = session.execute(
                select(Source.id, Source.last_manual_check_at).where(Source.id == source_id)
            ).first()
            if fresh_row is None:
                raise UnknownSourceLinkError(source_id)
            fresh_last_check = fresh_row[1]
            if fresh_last_check is None:
                raise SourceCheckCooldownError(retry_after_seconds=_MANUAL_CHECK_COOLDOWN_SECONDS)
            naive_last_check = fresh_last_check.replace(tzinfo=None)
            elapsed = (now - naive_last_check).total_seconds()
            retry_after = max(1, math.ceil(_MANUAL_CHECK_COOLDOWN_SECONDS - elapsed))
            raise SourceCheckCooldownError(retry_after_seconds=retry_after)
        session.expire(source)
        reloaded = _load_source(session, source_id, has_health=True)
        if reloaded is None:
            session.rollback()
            raise UnknownSourceLinkError(source_id)
        source = reloaded

    response = _link_response(
        link,
        source,
        has_health=has_health,
        has_display_name=has_display_name,
    )
    _commit(session)
    _notify_source_activated(user_id, source.id)
    return response


def unlink_source(session: Session, user_id: int, source_id: int) -> None:
    """Remove only this user's link; shared source and publications remain."""
    require_user(session, user_id)
    link = session.scalar(
        select(UserSource).where(
            UserSource.user_id == user_id,
            UserSource.source_id == source_id,
        )
    )
    if link is None:
        raise UnknownSourceLinkError(source_id)
    session.delete(link)
    _commit(session)


def _identity(source_type: SourceType, url: str, name: str | None) -> _SourceIdentity:
    if source_type is SourceType.YOUTUBE:
        channel_id = _youtube_channel_id(url)
        return _SourceIdentity(
            type=source_type,
            name=_display_name(name, channel_id),
            canonical_url=canonical_channel_url(channel_id),
            external_id=channel_id,
        )
    if source_type is SourceType.HABR:
        canonical = _normalize_http_url(url)
        if canonical != _normalize_http_url(HabrClient.RSS_URL):
            raise InvalidSourceAttachError("Pass the shared Habr articles URL.")
        return _SourceIdentity(
            type=source_type,
            name=_display_name(name, "Habr"),
            canonical_url=HabrClient.RSS_URL,
            external_id="habr:articles",
        )
    if source_type is SourceType.REDDIT:
        try:
            reddit_input = url.strip()
            if "://" not in reddit_input:
                if re.fullmatch(r"/?(?:r/)?[A-Za-z0-9_]{1,21}/?", reddit_input):
                    subreddit = normalize_subreddit(reddit_input)
                    reddit_input = ""
                elif reddit_input.lower().startswith(
                    ("reddit.com/", "www.reddit.com/", "old.reddit.com/")
                ):
                    reddit_input = f"https://{reddit_input}"
                else:
                    raise ValueError("Pass a Reddit subreddit URL or name.")
            if reddit_input:
                parsed = urlparse(reddit_input)
                if (
                    parsed.scheme.lower() not in {"http", "https"}
                    or (parsed.hostname or "").lower()
                    not in {"reddit.com", "www.reddit.com", "old.reddit.com"}
                    or re.fullmatch(r"/r/[A-Za-z0-9_]{1,21}/?", parsed.path) is None
                    or parsed.query
                    or parsed.fragment
                ):
                    raise ValueError("Pass a Reddit subreddit URL or name.")
                subreddit = normalize_subreddit(reddit_input)
        except ValueError as exc:
            raise InvalidSourceAttachError(str(exc)) from exc
        return _SourceIdentity(
            type=source_type,
            name=_display_name(name, f"r/{subreddit}"),
            canonical_url=f"https://www.reddit.com/r/{subreddit}/",
            external_id=subreddit,
        )
    if source_type is SourceType.TELEGRAM:
        try:
            channel = normalize_channel_source(url)
        except TelegramChannelAccessError as exc:
            raise InvalidSourceAttachError(str(exc)) from exc
        canonical = str(channel) if isinstance(channel, int) else f"https://t.me/{channel.lower()}"
        return _SourceIdentity(
            type=source_type,
            name=_display_name(name, str(channel)),
            canonical_url=canonical,
            external_id=None,
        )
    canonical = _normalize_http_url(url)
    return _SourceIdentity(
        type=source_type,
        name=_display_name(name, _label_from_url(canonical)),
        canonical_url=canonical,
        external_id=None,
    )


def _youtube_channel_id(url: str) -> str:
    match = RSS_CHANNEL_RE.search(url or "")
    if match:
        return match.group(1)
    try:
        parsed = parse_channel_url(url)
    except InvalidSourceError as exc:
        raise InvalidSourceAttachError(str(exc)) from exc
    if parsed.channel_id:
        return parsed.channel_id
    raise InvalidSourceAttachError(
        "A YouTube URL must include a channel id, for example "
        "https://www.youtube.com/channel/UC.... This API does not fetch the channel."
    )


def _normalize_http_url(url: str) -> str:
    text = (url or "").strip()
    if not text:
        raise InvalidSourceAttachError("url is required")
    if "://" not in text:
        text = f"https://{text}"
    try:
        parsed = urlparse(text)
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as exc:
        raise InvalidSourceAttachError("Некорректный формат ссылки") from exc
    if scheme not in {"http", "https"} or not host:
        raise InvalidSourceAttachError("url must be an http(s) address")
    netloc = host
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        netloc = f"{host}:{port}"
    path = parsed.path or ""
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def _label_from_url(canonical: str) -> str:
    parsed = urlparse(canonical)
    parts = [part for part in parsed.path.split("/") if part]
    return parts[-1] if parts else parsed.netloc


def _display_name(name: str | None, fallback: str) -> str:
    cleaned = (name or "").strip() or fallback.strip()
    if not cleaned:
        raise InvalidSourceAttachError("name is required")
    return cleaned[:255]


def _detect_platform_and_identity(
    url: str,
    name: str | None = None,
) -> tuple[_SourceIdentity, str | None]:
    raw = (url or "").strip()
    if not raw:
        raise InvalidSourceAttachError("Укажите ссылку на источник")

    # Telegram по @username без схемы.
    if raw.startswith("@"):
        identity = _identity(SourceType.TELEGRAM, raw, name)
        channel = identity.canonical_url.removeprefix("https://t.me/")
        return identity, channel

    # Reddit в короткой форме r/subreddit.
    if re.fullmatch(r"/?r/[A-Za-z0-9_]{1,21}/?", raw):
        identity = _identity(SourceType.REDDIT, raw, name)
        return identity, identity.external_id

    candidate = raw if "://" in raw else f"https://{raw}"
    try:
        parsed = urlparse(candidate)
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        _ = parsed.port
    except ValueError as exc:
        raise InvalidSourceAttachError(_SUPPORTED_PREVIEW_MESSAGE) from exc
    if scheme not in {"http", "https"} or not host:
        raise InvalidSourceAttachError(_SUPPORTED_PREVIEW_MESSAGE)

    if host in {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}:
        try:
            channel = normalize_channel_source(candidate)
        except TelegramChannelAccessError as exc:
            raise InvalidSourceAttachError(
                "Некорректная ссылка на канал Telegram. Укажите публичный канал вида https://t.me/name."
            ) from exc
        if isinstance(channel, int):
            canonical = str(channel)
            fallback_name = str(channel)
            preview_ext_id = str(channel)
        else:
            canonical = f"https://t.me/{channel.lower()}"
            fallback_name = channel.lower()
            preview_ext_id = channel.lower()
        identity = _SourceIdentity(
            type=SourceType.TELEGRAM,
            name=_display_name(name, fallback_name),
            canonical_url=canonical,
            external_id=None,
        )
        return identity, preview_ext_id

    if host in {"habr.com", "www.habr.com"}:
        identity = _SourceIdentity(
            type=SourceType.HABR,
            name=_display_name(name, "Habr"),
            canonical_url=HabrClient.RSS_URL,
            external_id="habr:articles",
        )
        return identity, identity.external_id

    if host in {"reddit.com", "www.reddit.com", "old.reddit.com"}:
        try:
            identity = _identity(SourceType.REDDIT, candidate, name)
        except InvalidSourceAttachError as exc:
            raise InvalidSourceAttachError(
                "Некорректная ссылка на сабреддит Reddit. Используйте формат https://www.reddit.com/r/name/."
            ) from exc
        return identity, identity.external_id

    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        try:
            identity = _identity(SourceType.YOUTUBE, candidate, name)
        except InvalidSourceAttachError as exc:
            raise InvalidSourceAttachError(
                "Для YouTube укажите ссылку с ID канала (UC...), например "
                "https://www.youtube.com/channel/UC...."
            ) from exc
        return identity, identity.external_id

    raise InvalidSourceAttachError(_SUPPORTED_PREVIEW_MESSAGE)


def _get_or_create_source(
    session: Session,
    identity: _SourceIdentity,
    *,
    has_health: bool = False,
) -> Source:
    found = _find_source(session, identity, has_health=has_health)
    if found is not None:
        return found
    return _create_source(session, identity, initial_sync_status=None, has_health=has_health)


def _create_source(
    session: Session,
    identity: _SourceIdentity,
    *,
    initial_sync_status: str | None = None,
    has_health: bool = False,
) -> Source:
    source_kwargs: dict = {
        "type": identity.type,
        "name": identity.name,
        "canonical_url": identity.canonical_url,
        "external_id": identity.external_id,
        "created_at": _now(),
    }
    if has_health and initial_sync_status is not None:
        source_kwargs["sync_status"] = initial_sync_status
    source = Source(**source_kwargs)
    try:
        with session.begin_nested():
            session.add(source)
            session.flush()
    except IntegrityError:
        session.expunge(source)
        found = _find_source(session, identity, has_health=has_health)
        if found is None:
            raise
        return found
    if has_health:
        reloaded = _load_source(session, source.id, has_health=True)
        if reloaded is not None:
            return reloaded
    return source


def _find_source(
    session: Session,
    identity: _SourceIdentity,
    *,
    has_health: bool = False,
) -> Source | None:
    if identity.external_id is not None and identity.type in _EXTERNAL_ID_TYPES:
        statement = select(Source).where(
            Source.type == identity.type,
            Source.external_id == identity.external_id,
        )
    else:
        statement = select(Source).where(
            Source.type == identity.type,
            Source.canonical_url == identity.canonical_url,
        )
    if has_health:
        statement = statement.options(
            undefer(Source.sync_status),
            undefer(Source.last_error),
            undefer(Source.last_manual_check_at),
        )
    return session.scalar(statement.order_by(Source.id).limit(1))


def _get_or_create_link(session: Session, user_id: int, source_id: int) -> tuple[UserSource, bool]:
    found = _find_link(session, user_id, source_id)
    if found is not None:
        return found, False
    link = UserSource(
        user_id=user_id,
        source_id=source_id,
        enabled=True,
        created_at=_now(),
    )
    try:
        with session.begin_nested():
            session.add(link)
            session.flush()
    except IntegrityError:
        session.expunge(link)
        found = _find_link(session, user_id, source_id)
        if found is None:
            raise
        return found, False
    return link, True


def _find_link(
    session: Session,
    user_id: int,
    source_id: int,
    *,
    has_display_name: bool = False,
) -> UserSource | None:
    stmt = select(UserSource).where(
        UserSource.user_id == user_id,
        UserSource.source_id == source_id,
    )
    if has_display_name:
        stmt = stmt.options(undefer(UserSource.display_name))
    return session.scalar(stmt)


def _link_response(
    link: UserSource,
    source: Source,
    *,
    has_health: bool = False,
    has_display_name: bool = False,
) -> SourceLinkResponse:
    sync_status = (source.sync_status if has_health else None) or "active"
    status = "disabled" if not link.enabled else sync_status
    error_reason = source.last_error if has_health else None
    effective_name = (
        link.display_name if (has_display_name and link.display_name) else source.name
    )
    return SourceLinkResponse(
        id=link.id,
        user_id=link.user_id,
        source_id=source.id,
        enabled=link.enabled,
        type=source.type,
        name=effective_name,
        canonical_url=source.canonical_url,
        external_id=source.external_id,
        status=status,
        last_synced_at=source.last_synced_at,
        error_reason=error_reason,
        created_at=link.created_at,
    )


def _notify_source_activated(user_id: int, source_id: int) -> None:
    """Узкий хук: только фоновый пересчёт непросмотренного, без правок публикаций."""
    from app.services.user_relevance import notify_source_activated

    notify_source_activated(user_id, source_id)


def _commit(session: Session) -> None:
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class _SourceIdentity:
    def __init__(
        self,
        *,
        type: SourceType,
        name: str,
        canonical_url: str,
        external_id: str | None,
    ) -> None:
        self.type = type
        self.name = name
        self.canonical_url = canonical_url
        self.external_id = external_id
