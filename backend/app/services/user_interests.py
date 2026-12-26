"""Интересы пользователя: хранение, нормализация и конкурентная уникальность.

Один список на пользователя, общий для всех включённых источников. Порядок
чтения — по `id`; именно он участвует в отпечатке входных данных оценки.
Конкурентные POST/PATCH и сохранение персональной оценки сериализуются
блокировкой строки `users`, поэтому предварительный SELECT не является
единственной защитой от дублей.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.repository import ContentUnitAnalysisRepository
from app.models.user import User
from app.models.user_interest import UserInterest
from app.schemas.interest import (
    InterestReplaceResponse,
    InterestResponse,
    InterestsRecalculationStatusResponse,
)
from app.services.users import require_user


class UnknownInterestError(LookupError):
    """У этого пользователя нет интереса с таким id."""


class DuplicateInterestError(ValueError):
    """Такой интерес у пользователя уже есть."""


class InvalidInterestError(ValueError):
    """Текст интереса пустой или не является строкой."""


def normalize_interest_text(text: str) -> str:
    """Убирает крайние пробелы и отвергает пустой текст."""
    if not isinstance(text, str):
        raise InvalidInterestError("Текст интереса должен быть строкой.")
    cleaned = text.strip()
    if not cleaned:
        raise InvalidInterestError("Текст интереса не должен быть пустым.")
    return cleaned


def read_interest_texts(session: Session, user_id: int) -> list[str]:
    """Детерминированный полный список интересов пользователя."""
    return list(
        session.scalars(
            select(UserInterest.text)
            .where(UserInterest.user_id == user_id)
            .order_by(UserInterest.id)
        )
    )


def list_interests(session: Session, user_id: int) -> list[InterestResponse]:
    require_user(session, user_id)
    rows = session.scalars(
        select(UserInterest).where(UserInterest.user_id == user_id).order_by(UserInterest.id)
    )
    return [_response(row) for row in rows]


def create_interest(session: Session, user_id: int, text: str) -> InterestResponse:
    """Добавляет интерес. Изменение списка инвалидирует текущие оценки.

    Вставка выполняется внутри SAVEPOINT: конфликт уникального индекса БД
    откатывает только её, а сессия остаётся рабочей и превращается в 409.
    """
    require_user(session, user_id)
    cleaned = normalize_interest_text(text)
    _lock_user(session, user_id)
    _reject_duplicate(session, user_id, cleaned)
    interest = UserInterest(user_id=user_id, text=cleaned, created_at=_now())
    try:
        with session.begin_nested():
            session.add(interest)
            session.flush()
    except IntegrityError:
        # После отката SAVEPOINT добавленный объект снова transient, поэтому
        # expunge недопустим: он дал бы InvalidRequestError вместо 409.
        raise DuplicateInterestError(cleaned) from None
    _invalidate_scores(session, user_id)
    _commit(session)
    _notify_change(user_id, has_interests=True)
    return _response(interest)


def update_interest(
    session: Session, user_id: int, interest_id: int, text: str
) -> InterestResponse:
    """Заменяет текст интереса своего пользователя.

    PATCH с тем же нормализованным текстом ничего не меняет: ни `updated_at`,
    ни персональные оценки, ни фоновый пересчёт не затрагиваются. Новый текст
    меняется внутри SAVEPOINT: безусловный preflush иначе записал бы его до
    точки сохранения, и конфликт уникального индекса нельзя было бы откатить.
    """
    require_user(session, user_id)
    cleaned = normalize_interest_text(text)
    _lock_user(session, user_id)
    interest = _require_interest(session, user_id, interest_id)
    if interest.text == cleaned:
        return _response(interest)
    _reject_duplicate(session, user_id, cleaned, exclude_id=interest_id)
    try:
        with session.begin_nested():
            interest.text = cleaned
            interest.updated_at = _now()
            session.flush()
    except IntegrityError:
        raise DuplicateInterestError(cleaned) from None
    _invalidate_scores(session, user_id)
    _commit(session)
    _notify_change(user_id, has_interests=True)
    return _response(interest)


def delete_interest(session: Session, user_id: int, interest_id: int) -> None:
    """Удаляет интерес; удаление последнего тоже инвалидирует текущие оценки."""
    require_user(session, user_id)
    _lock_user(session, user_id)
    interest = _require_interest(session, user_id, interest_id)
    session.delete(interest)
    session.flush()
    has_remaining = bool(read_interest_texts(session, user_id))
    _invalidate_scores(session, user_id)
    _commit(session)
    _notify_change(user_id, has_interests=has_remaining)


def replace_interests(
    session: Session, user_id: int, texts: Sequence[str]
) -> InterestReplaceResponse:
    """Атомарно заменяет весь список интересов пользователя и запускает один цикл пересчёта."""
    from app.services.user_relevance import (
        get_interests_recalculation_status,
        trigger_interests_recalculation,
    )

    require_user(session, user_id)
    desired: list[str] = []
    seen_folded: set[str] = set()
    for raw_text in texts:
        cleaned = normalize_interest_text(raw_text)
        folded = cleaned.casefold()
        if folded in seen_folded:
            continue
        seen_folded.add(folded)
        desired.append(cleaned)

    _lock_user(session, user_id)
    existing = list(
        session.scalars(
            select(UserInterest)
            .where(UserInterest.user_id == user_id)
            .order_by(UserInterest.id)
        )
    )
    if [row.text for row in existing] == desired:
        current = get_interests_recalculation_status(user_id)
        recalculation = (
            current
            if current.status in ("queued", "running")
            else InterestsRecalculationStatusResponse(
                status="idle",
                generation=current.generation,
                total_units=0,
                processed_units=0,
                failed_units=0,
                retry_after_seconds=None,
                message=None,
                updated_at=datetime.now(UTC),
            )
        )
        return InterestReplaceResponse(
            interests=[_response(row) for row in existing],
            recalculation=recalculation,
        )

    desired_by_folded = {item.casefold(): item for item in desired}
    existing_by_folded: dict[str, UserInterest] = {}
    now = _now()
    for row in existing:
        folded = row.text.casefold()
        if folded not in desired_by_folded:
            session.delete(row)
        else:
            existing_by_folded[folded] = row
            target_text = desired_by_folded[folded]
            if row.text != target_text:
                row.text = target_text
                row.updated_at = now

    session.flush()

    for item in desired:
        folded = item.casefold()
        if folded not in existing_by_folded:
            session.add(UserInterest(user_id=user_id, text=item, created_at=now))

    session.flush()
    _invalidate_scores(session, user_id)
    _commit(session)

    saved_rows = list(
        session.scalars(
            select(UserInterest)
            .where(UserInterest.user_id == user_id)
            .order_by(UserInterest.id)
        )
    )
    recalculation = trigger_interests_recalculation(
        user_id, has_interests=bool(saved_rows)
    )
    return InterestReplaceResponse(
        interests=[_response(row) for row in saved_rows],
        recalculation=recalculation,
    )


def _require_interest(session: Session, user_id: int, interest_id: int) -> UserInterest:
    interest = session.scalar(
        select(UserInterest).where(
            UserInterest.id == interest_id, UserInterest.user_id == user_id
        )
    )
    if interest is None:
        raise UnknownInterestError(interest_id)
    return interest


def _reject_duplicate(
    session: Session, user_id: int, text: str, *, exclude_id: int | None = None
) -> None:
    """Предварительная проверка: регистр и крайние пробелы не создают новый интерес.

    Решение о дубле принимает БД уникальным индексом по `lower(btrim(text))`;
    эта проверка нужна только для понятного 409 без нарушения ограничения.
    """
    rows = session.execute(
        select(UserInterest.id, UserInterest.text).where(UserInterest.user_id == user_id)
    ).all()
    folded = text.casefold()
    for interest_id, existing_text in rows:
        if interest_id == exclude_id:
            continue
        if existing_text.casefold() == folded:
            raise DuplicateInterestError(text)


def _lock_user(session: Session, user_id: int) -> None:
    """Сериализует изменения списка и сохранение оценок этого пользователя."""
    session.execute(select(User.id).where(User.id == user_id).with_for_update())


def _invalidate_scores(session: Session, user_id: int) -> None:
    ContentUnitAnalysisRepository().invalidate_user_relevance(session, user_id=user_id)


def _notify_change(user_id: int, *, has_interests: bool = True) -> None:
    from app.services.user_relevance import notify_interests_changed

    notify_interests_changed(user_id, has_interests=has_interests)


def _response(interest: UserInterest) -> InterestResponse:
    return InterestResponse(
        id=interest.id,
        user_id=interest.user_id,
        text=interest.text,
        created_at=interest.created_at,
        updated_at=interest.updated_at,
    )


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _commit(session: Session) -> None:
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
