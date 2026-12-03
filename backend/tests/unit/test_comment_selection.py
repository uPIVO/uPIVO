from datetime import UTC, datetime, timedelta

from app.connectors.base import RawComment
from app.services.comments import (
    due_refresh_stage,
    is_trivial_noise_comment,
    select_bounded_comments,
)


def _comment(
    idx: int,
    *,
    score: int | None = None,
    depth: int = 0,
    minutes_ago: int = 0,
    body: str | None = None,
) -> RawComment:
    return RawComment(
        external_id=f"c_{idx}",
        body_text=body or f"Содержательный комментарий номер {idx}",
        score=score,
        reply_depth=depth,
        published_at=datetime(2026, 12, 2, 12, 0, tzinfo=UTC) - timedelta(minutes=minutes_ago),
    )


def test_select_bounded_comments_top_50_plus_recent_15_and_depth_cap():
    raw = [_comment(i, score=100 - i, minutes_ago=i) for i in range(80)]
    raw.append(_comment(999, score=500, depth=3))  # reply_depth > 2 должен быть отброшен

    selected = select_bounded_comments(raw)
    assert len(selected) == 65
    top_items = [c for c, bucket in selected if bucket == "top"]
    recent_items = [c for c, bucket in selected if bucket == "recent"]
    assert len(top_items) == 50
    assert len(recent_items) == 15
    assert all(c.external_id != "c_999" for c, _ in selected)


def test_select_bounded_comments_telegram_backfill_and_latest_fallback():
    # Только 5 комментариев с реакциями -> добор до 50 + 15 recent = 65
    raw = [_comment(i, score=(10 if i < 5 else None), minutes_ago=i) for i in range(70)]
    selected = select_bounded_comments(raw)
    top_items = [c for c, bucket in selected if bucket == "top"]
    recent_items = [c for c, bucket in selected if bucket == "recent"]
    assert len(top_items) == 5
    assert len(recent_items) == 60

    # Ни одной реакции -> 50 latest
    unscored = [_comment(i, score=None, minutes_ago=i) for i in range(60)]
    selected_latest = select_bounded_comments(unscored)
    assert len(selected_latest) == 50
    assert all(bucket == "latest" for _, bucket in selected_latest)


def test_trivial_noise_filter():
    assert is_trivial_noise_comment("") is True
    assert is_trivial_noise_comment("   +1   ") is True
    assert is_trivial_noise_comment("🔥🔥🔥👍👍👍🎉🎉🎉") is True
    assert is_trivial_noise_comment("Отличная статья, проверили на проде!") is False


def test_staged_refresh_thresholds():
    pub = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
    assert due_refresh_stage(pub, 0, pub + timedelta(minutes=30)) is None
    assert due_refresh_stage(pub, 0, pub + timedelta(hours=1, minutes=5)) == 1
    assert due_refresh_stage(pub, 1, pub + timedelta(hours=6, minutes=1)) == 2
    assert due_refresh_stage(pub, 2, pub + timedelta(hours=24, minutes=1)) == 3
    assert due_refresh_stage(pub, 3, pub + timedelta(hours=48)) is None
