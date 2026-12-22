from __future__ import annotations

import logging
import math
import time
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.base import LLMAdapter, LLMError
from app.ai.dto import CommunityOpinionCommentInput, CommunityOpinionInput
from app.ai.factory import create_summary_adapter
from app.core.config import get_settings
from app.models.community_opinion import CommunityOpinionSummary
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.feed_item import FeedItem
from app.models.source_comment import SourceComment
from app.services.comments import is_trivial_noise_comment

logger = logging.getLogger(__name__)


def should_regenerate_opinion(
    existing_count: int | None,
    existing_fingerprint: str | None,
    *,
    new_count: int,
    new_fingerprint: str,
    min_comments: int = 3,
) -> Literal["delete", "skip", "create", "regenerate", "noop"]:
    """Решает, нужно ли создать, обновить, удалить или пропустить «Мнение общества»."""
    if new_count < min_comments:
        return "delete" if existing_count is not None else "skip"
    if existing_count is None:
        return "create"
    if existing_fingerprint == new_fingerprint:
        return "noop"
    growth_abs = new_count >= existing_count + 5
    growth_rel = new_count >= math.ceil(existing_count * 1.25)
    if growth_abs or growth_rel:
        return "regenerate"
    return "noop"


class CommunityOpinionService:
    """Оркестратор генерации и обновления «Мнения общества» вне открытой транзакции БД."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        adapter: LLMAdapter | None = None,
        min_comments: int | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._adapter = adapter
        self._min_comments = (
            min_comments
            if min_comments is not None
            else get_settings().community_opinion_min_comments
        )

    def _get_adapter(self) -> LLMAdapter:
        if self._adapter is not None:
            return self._adapter
        return create_summary_adapter(get_settings())

    async def refresh_for_feed_item(self, feed_item_id: int) -> str:
        return await self._refresh_target("feed_item", feed_item_id)

    async def refresh_for_cluster(self, cluster_id: int) -> str:
        return await self._refresh_target("cluster", cluster_id)

    async def _refresh_target(
        self,
        target_kind: Literal["feed_item", "cluster"],
        target_id: int,
    ) -> str:
        t_total = time.perf_counter()
        llm_ms: float | None = None
        comments_count = 0

        def _log_opinion(status: str) -> str:
            logger.info(
                "Тайминг «Мнения общества»: kind=%s unit_id=%s status=%s "
                "comments_count=%s llm_ms=%s total_ms=%.1f",
                target_kind,
                target_id,
                status,
                comments_count,
                f"{llm_ms:.1f}" if llm_ms is not None else "-",
                (time.perf_counter() - t_total) * 1000,
            )
            return status

        # 1. Короткая read-сессия: загружаем комментарии и текущую выжимку
        with self._session_factory() as db:
            title: str | None = None
            news_summary: str | None = None
            if target_kind == "feed_item":
                item = db.get(FeedItem, target_id)
                if item is None:
                    return _log_opinion("missing")
                title = item.title
                news_summary = item.summary
                item_ids = [item.id]
                existing = db.scalar(
                    select(CommunityOpinionSummary).where(
                        CommunityOpinionSummary.target_kind == "feed_item",
                        CommunityOpinionSummary.feed_item_id == target_id,
                    )
                )
            else:
                cluster = db.get(ContentCluster, target_id)
                if cluster is None:
                    return _log_opinion("missing")
                title = cluster.title
                news_summary = cluster.summary
                item_ids = list(
                    db.scalars(
                        select(ClusterItem.feed_item_id).where(ClusterItem.cluster_id == target_id)
                    ).all()
                )
                existing = db.scalar(
                    select(CommunityOpinionSummary).where(
                        CommunityOpinionSummary.target_kind == "cluster",
                        CommunityOpinionSummary.cluster_id == target_id,
                    )
                )

            comment_rows = (
                db.scalars(
                    select(SourceComment)
                    .where(SourceComment.feed_item_id.in_(item_ids))
                    .order_by(
                        SourceComment.score.desc().nulls_last(),
                        SourceComment.published_at.desc().nulls_last(),
                        SourceComment.id.asc(),
                    )
                ).all()
                if item_ids
                else []
            )

            substantive = [
                CommunityOpinionCommentInput(
                    body_text=c.body_text,
                    score=c.score,
                    selection_bucket=c.selection_bucket,
                    reply_depth=c.reply_depth,
                    author_label=c.author_label,
                )
                for c in comment_rows
                if not is_trivial_noise_comment(c.body_text)
            ]
            comments_count = len(substantive)
            existing_id = existing.id if existing is not None else None
            existing_count = existing.comment_count if existing is not None else None
            existing_fp = existing.input_fingerprint if existing is not None else None

        # 2. Вне транзакции БД: вычисляем fingerprint и проверяем порог регенерации
        adapter = self._get_adapter()
        if len(substantive) < self._min_comments:
            action = should_regenerate_opinion(
                existing_count,
                existing_fp,
                new_count=len(substantive),
                new_fingerprint="",
                min_comments=self._min_comments,
            )
            if action == "delete" and existing_id is not None:
                with self._session_factory() as db:
                    row = db.get(CommunityOpinionSummary, existing_id)
                    if row is not None:
                        db.delete(row)
                        db.commit()
                return _log_opinion("deleted")
            return _log_opinion("skipped")

        opinion_input = CommunityOpinionInput(
            target_kind=target_kind,
            target_id=target_id,
            title=title,
            news_summary=news_summary,
            comments=substantive,
        )
        new_fingerprint = adapter.community_opinion_fingerprint_for(opinion_input)
        action = should_regenerate_opinion(
            existing_count,
            existing_fp,
            new_count=len(substantive),
            new_fingerprint=new_fingerprint,
            min_comments=self._min_comments,
        )
        if action == "noop":
            return _log_opinion("noop")

        # 3. Внешний вызов LLM строго вне открытой транзакции БД
        t_llm = time.perf_counter()
        try:
            result = await adapter.summarize_community_opinion(opinion_input)
        except LLMError as exc:
            llm_ms = (time.perf_counter() - t_llm) * 1000
            logger.warning(
                "Не удалось сгенерировать «Мнение общества» для %s=%s: %s",
                target_kind,
                target_id,
                exc,
            )
            return _log_opinion("failed")
        llm_ms = (time.perf_counter() - t_llm) * 1000

        # 4. Короткая write-сессия: сохраняем или обновляем результат
        now = datetime.now(UTC)
        with self._session_factory() as db:
            if target_kind == "feed_item":
                row = db.scalar(
                    select(CommunityOpinionSummary).where(
                        CommunityOpinionSummary.target_kind == "feed_item",
                        CommunityOpinionSummary.feed_item_id == target_id,
                    )
                )
            else:
                row = db.scalar(
                    select(CommunityOpinionSummary).where(
                        CommunityOpinionSummary.target_kind == "cluster",
                        CommunityOpinionSummary.cluster_id == target_id,
                    )
                )

            if row is None:
                row = CommunityOpinionSummary(
                    target_kind=target_kind,
                    feed_item_id=target_id if target_kind == "feed_item" else None,
                    cluster_id=target_id if target_kind == "cluster" else None,
                    summary_text=result.summary,
                    comment_count=len(substantive),
                    input_fingerprint=result.fingerprint,
                    model_name=result.model,
                    generated_at=now,
                    updated_at=now,
                )
                db.add(row)
            else:
                row.summary_text = result.summary
                row.comment_count = len(substantive)
                row.input_fingerprint = result.fingerprint
                row.model_name = result.model
                row.generated_at = now
                row.updated_at = now
            db.commit()

        return _log_opinion("created" if action == "create" else "regenerated")
