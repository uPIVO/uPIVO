"""Attach and enable global sources for one user.

sources stays one row per channel. user_sources is the per-user link.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app.core.config import Settings, get_settings
from app.db.introspect import has_column
from app.models.enums import SourceType
from app.models.source import Source
from app.models.user import User
from app.models.user_source import UserSource
from app.schemas.catalog import SourceLinkResponse, SourcePreviewResponse
from app.schemas.source_discovery import SourceBatchSyncResponse, SourceQuotaResponse
from app.services.source_discovery.tokens import verify_candidate_token
from app.services.source_parsing import parse_source_input
from app.services.source_verification import (
    AuthUser,
    RateLimitActor,
    ResolvedSourceIdentity,
    verify_and_resolve_source,
)
from app.services.users import UnknownUserError, require_user

_EXTERNAL_ID_TYPES = frozenset({SourceType.YOUTUBE, SourceType.HABR, SourceType.REDDIT})
_MANUAL_CHECK_COOLDOWN_SECONDS = 60


class InvalidSourceAttachError(ValueError):
    """The type and URL do not identify a catalog source."""


class UnknownSourceLinkError(LookupError):
    """This user has no user_sources row for the source."""


class DuplicateSourceLinkError(Exception):
    """Пользователь уже подключён к указанному источнику."""

    def __init__(
        self,
        existing_source_id: int | None = None,
        existing_enabled: bool | None = None,
        message: str | None = None,
    ) -> None:
        self.existing_source_id = existing_source_id
        self.existing_enabled = existing_enabled
        if existing_enabled is True:
            self.code: str | None = "source_already_subscribed"
            default_message = "Вы уже подписаны на этот источник"
        elif existing_enabled is False:
            self.code = "source_already_exists_disabled"
            default_message = "Этот источник уже добавлен, но отключён. Включите его повторно."
        else:
            self.code = None
            default_message = "Этот источник уже подключён"
        super().__init__(message or default_message)


class SourceDisabledError(Exception):
    """Источник отключён и не может быть проверен вручную."""


class SourceCheckCooldownError(Exception):
    """Превышен лимит частоты ручной проверки источника."""

    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Повторная проверка доступна через {retry_after_seconds} сек.")


class SourceQuotaExceededError(Exception):
    """Превышена глобальная квота активных источников пользователя."""

    code = "SOURCE_QUOTA_EXCEEDED"

    def __init__(self, *, max_active: int, active_count: int) -> None:
        self.max_active = max_active
        self.active_count = active_count
        super().__init__(
            f"Превышен лимит источников: можно подключить не более {max_active} "
            "активных источников."
        )


def _lock_user_for_update(session: Session, user_id: int) -> None:
    locked_id = session.scalar(
        select(User.id).where(User.id == user_id).with_for_update()
    )
    if locked_id is None:
        raise UnknownUserError(user_id)


def _count_active_sources(session: Session, user_id: int) -> int:
    count = session.scalar(
        select(func.count(UserSource.id)).where(
            UserSource.user_id == user_id,
            UserSource.enabled.is_(True),
        )
    )
    return int(count or 0)


def get_source_quota(
    session: Session,
    user_id: int,
    *,
    settings: Settings | None = None,
) -> SourceQuotaResponse:
    """Возвращает текущее использование глобальной квоты активных источников."""
    conf = settings or get_settings()
    require_user(session, user_id)
    active_count = _count_active_sources(session, user_id)
    max_active = conf.max_active_sources_per_user
    return SourceQuotaResponse(
        active_count=active_count,
        max_active=max_active,
        remaining=max(0, max_active - active_count),
    )


def batch_sync_sources(
    session: Session,
    user_id: int,
    *,
    attach_tokens: list[str],
    detach_source_ids: list[int],
    secret: str,
    settings: Settings | None = None,
) -> SourceBatchSyncResponse:
    """Атомарно отключает указанные источники и подключает подписанных кандидатов."""
    conf = settings or get_settings()
    max_active = conf.max_active_sources_per_user

    # 1. Проверяем все candidate_token строго ДО открытия write-транзакции.
    allowed_scopes = {str(user_id), "public"}
    verified_payloads = [
        verify_candidate_token(token, secret=secret, allowed_scopes=allowed_scopes)
        for token in attach_tokens
    ]

    # Дедуплицируем входящие токены между собой по (platform, db_external_id | canonical_url).
    unique_identities: list[_SourceIdentity] = []
    seen_identities: set[tuple[SourceType, str]] = set()
    for payload in verified_payloads:
        db_external_id = None if payload.platform is SourceType.TELEGRAM else payload.external_id
        dedup_key = (
            payload.platform,
            (db_external_id or payload.canonical_url).strip().rstrip("/").lower(),
        )
        if dedup_key in seen_identities:
            continue
        seen_identities.add(dedup_key)
        unique_identities.append(
            _SourceIdentity(
                type=payload.platform,
                name=_display_name(None, payload.title),
                canonical_url=payload.canonical_url,
                external_id=db_external_id,
            )
        )

    has_health = _has_health_columns(session)
    has_display_name = _has_display_name_column(session)

    # 2. Блокируем строку пользователя (SELECT ... FOR UPDATE) от гонок квоты.
    _lock_user_for_update(session, user_id)

    # 3. Сначала отвязываем detach_source_ids, принадлежащие user_id.
    detached_ids: list[int] = []
    unique_detach_ids = list(dict.fromkeys(detach_source_ids))
    if unique_detach_ids:
        links_to_detach = session.scalars(
            select(UserSource).where(
                UserSource.user_id == user_id,
                UserSource.source_id.in_(unique_detach_ids),
            )
        ).all()
        for link in links_to_detach:
            detached_ids.append(link.source_id)
            session.delete(link)
        if detached_ids:
            session.flush()

    # 4. Считаем оставшиеся активные источники.
    remaining_active = _count_active_sources(session, user_id)

    # 5. Загружаем текущие связи пользователя (включая disabled) для дедупликации.
    existing_rows = session.execute(
        select(UserSource, Source)
        .join(Source, Source.id == UserSource.source_id)
        .where(UserSource.user_id == user_id)
    ).all()
    active_keys: set[tuple[SourceType, str]] = set()
    disabled_by_key: dict[tuple[SourceType, str], tuple[UserSource, Source]] = {}
    for link, source in existing_rows:
        ext_key = (
            source.external_id.strip().lower()
            if (source.external_id and source.type in _EXTERNAL_ID_TYPES)
            else source.canonical_url.strip().rstrip("/").lower()
        )
        key = (source.type, ext_key)
        if link.enabled:
            active_keys.add(key)
        else:
            disabled_by_key[key] = (link, source)

    skipped_existing = 0
    to_reenable: list[tuple[UserSource, Source]] = []
    to_create: list[_SourceIdentity] = []
    for identity in unique_identities:
        ext_key = (
            identity.external_id.strip().lower()
            if (identity.external_id and identity.type in _EXTERNAL_ID_TYPES)
            else identity.canonical_url.strip().rstrip("/").lower()
        )
        key = (identity.type, ext_key)
        if key in active_keys:
            skipped_existing += 1
        elif key in disabled_by_key:
            to_reenable.append(disabled_by_key[key])
        else:
            to_create.append(identity)

    net_new_count = len(to_reenable) + len(to_create)

    # 6. Проверка квоты с grandfathering: если net_new_count == 0, всегда разрешаем.
    if net_new_count > 0 and remaining_active + net_new_count > max_active:
        session.rollback()
        raise SourceQuotaExceededError(max_active=max_active, active_count=remaining_active)

    # 7. Переподключаем отключённые и апсертим новые источники.
    attached_responses: list[SourceLinkResponse] = []
    activated_source_ids: list[int] = []
    for link, source in to_reenable:
        link.enabled = True
        reloaded = _load_source(session, source.id, has_health=has_health) or source
        attached_responses.append(
            _link_response(link, reloaded, has_health=has_health, has_display_name=has_display_name)
        )
        activated_source_ids.append(reloaded.id)

    for identity in to_create:
        source = _get_or_create_source(session, identity, has_health=has_health)
        link, created = _get_or_create_link(session, user_id, source.id)
        if not created:
            if not link.enabled:
                link.enabled = True
                activated_source_ids.append(source.id)
            else:
                skipped_existing += 1
                continue
        else:
            activated_source_ids.append(source.id)
        attached_responses.append(
            _link_response(link, source, has_health=has_health, has_display_name=has_display_name)
        )

    final_active_count = remaining_active + len(activated_source_ids)
    _commit(session)
    for src_id in activated_source_ids:
        _notify_source_activated(user_id, src_id)

    return SourceBatchSyncResponse(
        attached=attached_responses,
        detached_ids=detached_ids,
        skipped_existing=skipped_existing,
        active_count=final_active_count,
        max_active=max_active,
    )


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


def _release_read_transaction(session: Session | None) -> None:
    """Закрывает открытую read-транзакцию перед внешним сетевым/кэш-вызовом."""
    if session is not None and session.in_transaction():
        session.rollback()


def preview_source(
    session: Session | None,
    url: str,
    *,
    actor: RateLimitActor,
) -> SourcePreviewResponse:
    """Разбирает, проверяет и канонизирует ссылку; для гостя (session=None) без запросов к БД."""
    parsed = parse_source_input(url)
    if parsed.verification_kind != "none":
        _release_read_transaction(session)
    resolved = verify_and_resolve_source(parsed, actor=actor)
    if session is None:
        return SourcePreviewResponse(
            platform=resolved.platform,
            canonical_url=resolved.canonical_url,
            external_id=resolved.external_id,
            name=resolved.name,
            existing_source_id=None,
        )
    identity = _identity_from_resolved(resolved)
    has_health = _has_health_columns(session)
    existing = _find_source(session, identity, has_health=has_health)
    if existing is not None:
        return SourcePreviewResponse(
            platform=existing.type,
            canonical_url=existing.canonical_url,
            external_id=existing.external_id or resolved.external_id,
            name=existing.name,
            existing_source_id=existing.id,
        )
    return SourcePreviewResponse(
        platform=resolved.platform,
        canonical_url=resolved.canonical_url,
        external_id=resolved.external_id,
        name=resolved.name,
        existing_source_id=None,
    )


def attach_source(
    session: Session,
    user_id: int,
    source_type: SourceType,
    url: str,
    name: str | None,
) -> tuple[SourceLinkResponse, bool]:
    """Подключает пользователя к общему источнику; дубликат поднимает DuplicateSourceLinkError."""
    parsed = parse_source_input(url, expected_platform=source_type)
    if parsed.verification_kind != "none":
        _release_read_transaction(session)
    resolved = verify_and_resolve_source(parsed, actor=AuthUser(user_id))
    identity = _identity_from_resolved(resolved, custom_name=name)

    _lock_user_for_update(session, user_id)
    has_health = _has_health_columns(session)
    source = _get_or_create_source(session, identity, has_health=has_health)
    source_id = source.id
    existing_link = _find_link(session, user_id, source_id)
    if existing_link is not None:
        raise DuplicateSourceLinkError(
            existing_source_id=source_id,
            existing_enabled=bool(existing_link.enabled),
        )
    max_active = get_settings().max_active_sources_per_user
    active_count = _count_active_sources(session, user_id)
    if active_count >= max_active:
        session.rollback()
        raise SourceQuotaExceededError(max_active=max_active, active_count=active_count)
    link, created = _get_or_create_link(session, user_id, source_id)
    if not created:
        raise DuplicateSourceLinkError(
            existing_source_id=source_id,
            existing_enabled=bool(link.enabled),
        )
    response = _link_response(link, source, has_health=has_health)
    activated = created and link.enabled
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
    target_source_id = source.id
    if url is not None:
        parsed = parse_source_input(url)
        if parsed.verification_kind != "none":
            _release_read_transaction(session)
        resolved = verify_and_resolve_source(parsed, actor=AuthUser(user_id))
        if parsed.verification_kind != "none":
            require_user(session, user_id)
            link = _find_link(session, user_id, source_id, has_display_name=has_display_name)
            if link is None:
                raise UnknownSourceLinkError(source_id)
            source = _load_source(session, source_id, has_health=has_health)
            if source is None:
                raise UnknownSourceLinkError(source_id)
        # Не передаём пользовательский name в общую таблицу sources —
        # псевдоним хранится только в user_sources.display_name.
        identity = _identity_from_resolved(resolved)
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

        target_source_id = target_source.id
        if target_source_id != source.id:
            existing_link = _find_link(
                session,
                user_id,
                target_source_id,
                has_display_name=has_display_name,
            )
            if existing_link is not None:
                raise DuplicateSourceLinkError(
                    existing_source_id=target_source_id,
                    existing_enabled=bool(existing_link.enabled),
                )
            link.source_id = target_source_id
            if has_display_name and cleaned_name is None:
                link.display_name = None
            source = target_source
            relinked = True
            changed_to_enabled = True

    if cleaned_name is not None:
        link.display_name = cleaned_name[:255]

    if enabled is not None:
        if enabled and not link.enabled:
            _lock_user_for_update(session, user_id)
            with session.no_autoflush:
                fresh_enabled = session.scalar(
                    select(UserSource.enabled).where(UserSource.id == link.id)
                )
            if fresh_enabled is None:
                session.rollback()
                raise UnknownSourceLinkError(source_id)
            if not fresh_enabled:
                max_active = get_settings().max_active_sources_per_user
                active_count = _count_active_sources(session, user_id)
                if active_count >= max_active:
                    session.rollback()
                    raise SourceQuotaExceededError(max_active=max_active, active_count=active_count)
                changed_to_enabled = True
        link.enabled = enabled

    if relinked:
        try:
            session.flush()
        except IntegrityError as exc:
            session.rollback()
            existing_link = _find_link(session, user_id, target_source_id)
            raise DuplicateSourceLinkError(
                existing_source_id=target_source_id,
                existing_enabled=bool(existing_link.enabled) if existing_link is not None else None,
            ) from exc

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
            existing_link = _find_link(session, user_id, target_source_id)
            raise DuplicateSourceLinkError(
                existing_source_id=target_source_id,
                existing_enabled=bool(existing_link.enabled) if existing_link is not None else None,
            ) from exc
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


def _identity_from_resolved(
    resolved: ResolvedSourceIdentity,
    *,
    custom_name: str | None = None,
) -> _SourceIdentity:
    """Конвертирует подтверждённую идентичность в модель БД (Telegram хранит external_id=None)."""
    db_external_id = None if resolved.platform is SourceType.TELEGRAM else resolved.external_id
    return _SourceIdentity(
        type=resolved.platform,
        name=_display_name(custom_name, resolved.name),
        canonical_url=resolved.canonical_url,
        external_id=db_external_id,
    )


def _display_name(name: str | None, fallback: str) -> str:
    cleaned = (name or "").strip() or fallback.strip()
    if not cleaned:
        raise InvalidSourceAttachError("name is required")
    return cleaned[:255]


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
