from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import RawComment
from app.models.feed_item import FeedItem
from app.models.source_comment import SourceComment

MAX_TOP_COMMENTS = 50
MAX_RECENT_COMMENTS = 15
MAX_REPLY_DEPTH = 2
MIN_SUBSTANTIVE_LENGTH = 10

STAGE_THRESHOLDS: tuple[tuple[int, timedelta], ...] = (
    (1, timedelta(hours=1)),
    (2, timedelta(hours=6)),
    (3, timedelta(hours=24)),
)


def is_trivial_noise_comment(body_text: str | None) -> bool:
    """Возвращает True для бессодержательного шума (< 10 символов или только эмодзи/знаки)."""
    if not body_text:
        return True
    cleaned = " ".join(body_text.split()).strip()
    if len(cleaned) < MIN_SUBSTANTIVE_LENGTH:
        return True
    return not any(ch.isalnum() for ch in cleaned)


def _sort_timestamp(comment: RawComment) -> datetime:
    if comment.published_at is None:
        return datetime.min.replace(tzinfo=UTC)
    if comment.published_at.tzinfo is None:
        return comment.published_at.replace(tzinfo=UTC)
    return comment.published_at.astimezone(UTC)


def select_bounded_comments(
    raw_comments: Sequence[RawComment],
    *,
    max_top: int = MAX_TOP_COMMENTS,
    max_recent: int = MAX_RECENT_COMMENTS,
    max_reply_depth: int = MAX_REPLY_DEPTH,
) -> list[tuple[RawComment, str]]:
    """Ограниченный отбор комментариев: до 50 top (с добором) + до 15 recent, или 50 latest."""
    deduped: dict[str, RawComment] = {}
    for comment in raw_comments:
        if not comment.external_id or not comment.body_text or not comment.body_text.strip():
            continue
        if comment.reply_depth > max_reply_depth:
            continue
        deduped[comment.external_id] = comment

    candidates = list(deduped.values())
    if not candidates:
        return []

    scored = [c for c in candidates if c.score is not None and c.score > 0]
    if not scored:
        latest = sorted(
            candidates,
            key=lambda c: (_sort_timestamp(c), c.external_id),
            reverse=True,
        )[:max_top]
        return [(c, "latest") for c in latest]

    top_sorted = sorted(
        scored,
        key=lambda c: (c.score or 0, _sort_timestamp(c), c.external_id),
        reverse=True,
    )[:max_top]
    selected: list[tuple[RawComment, str]] = [(c, "top") for c in top_sorted]
    selected_ids = {c.external_id for c in top_sorted}

    remaining = sorted(
        (c for c in candidates if c.external_id not in selected_ids),
        key=lambda c: (_sort_timestamp(c), c.external_id),
        reverse=True,
    )

    # Добор до max_top (например, в Telegram когда реакций меньше 50) + max_recent
    backfill_needed = max(0, max_top - len(top_sorted))
    recent_limit = backfill_needed + max_recent
    for comment in remaining[:recent_limit]:
        selected.append((comment, "recent"))

    return selected


def upsert_item_comments(
    db: Session,
    *,
    feed_item_id: int,
    raw_comments: Sequence[RawComment],
    now: datetime | None = None,
) -> int:
    """Сохраняет или обновляет отобранные комментарии публикации без дублирования."""
    selected = select_bounded_comments(raw_comments)
    if not selected:
        return 0

    ts = now or datetime.now(UTC)
    existing_rows = db.scalars(
        select(SourceComment).where(SourceComment.feed_item_id == feed_item_id)
    ).all()
    existing_by_ext = {row.external_id: row for row in existing_rows}

    touched = 0
    for comment, bucket in selected:
        existing = existing_by_ext.get(comment.external_id)
        if existing is not None:
            existing.score = comment.score
            existing.selection_bucket = bucket
            existing.body_text = comment.body_text.strip()
            existing.collected_at = ts
            if comment.author_label is not None:
                existing.author_label = comment.author_label
            if comment.published_at is not None:
                existing.published_at = comment.published_at
        else:
            row = SourceComment(
                feed_item_id=feed_item_id,
                external_id=comment.external_id,
                parent_external_id=comment.parent_external_id,
                reply_depth=comment.reply_depth,
                author_label=comment.author_label,
                body_text=comment.body_text.strip(),
                score=comment.score,
                selection_bucket=bucket,
                published_at=comment.published_at,
                collected_at=ts,
            )
            db.add(row)
            existing_by_ext[comment.external_id] = row
        touched += 1

    db.flush()
    return touched


def due_refresh_stage(
    published_at: datetime | None,
    current_stage: int,
    now: datetime | None = None,
) -> int | None:
    """Определяет следующую стадию обновления комментариев (~1ч, ~6ч, ~24ч) или None."""
    if current_stage >= 3 or published_at is None:
        return None
    current_time = now or datetime.now(UTC)
    pub = (
        published_at.replace(tzinfo=UTC)
        if published_at.tzinfo is None
        else published_at.astimezone(UTC)
    )
    age = current_time - pub
    target_stage: int | None = None
    for stage, threshold in STAGE_THRESHOLDS:
        if stage > current_stage and age >= threshold:
            target_stage = stage
    return target_stage


def find_items_due_for_comment_refresh(
    db: Session,
    *,
    now: datetime | None = None,
    limit: int = 50,
) -> list[tuple[FeedItem, int]]:
    """Находит публикации с comment_refresh_stage < 3, для которых наступила следующая стадия."""
    current_time = now or datetime.now(UTC)
    candidates = db.scalars(
        select(FeedItem)
        .where(
            FeedItem.comment_refresh_stage < 3,
            FeedItem.published_at.is_not(None),
        )
        .order_by(FeedItem.published_at.asc())
        .limit(limit * 2)
    ).all()

    due: list[tuple[FeedItem, int]] = []
    for item in candidates:
        next_stage = due_refresh_stage(item.published_at, item.comment_refresh_stage, current_time)
        if next_stage is not None:
            due.append((item, next_stage))
            if len(due) >= limit:
                break
    return due
