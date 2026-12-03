from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CommunityOpinionSummary(Base):
    """Общая AI-выжимка «Мнение общества» для публикации или кластера."""

    __tablename__ = "community_opinion_summaries"
    __table_args__ = (
        UniqueConstraint("feed_item_id", name="uq_community_opinion_summaries_feed_item_id"),
        UniqueConstraint("cluster_id", name="uq_community_opinion_summaries_cluster_id"),
        CheckConstraint(
            "(target_kind = 'feed_item' AND feed_item_id IS NOT NULL AND cluster_id IS NULL) "
            "OR (target_kind = 'cluster' AND cluster_id IS NOT NULL AND feed_item_id IS NULL)",
            name="ck_community_opinion_target",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    target_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    feed_item_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("feed_items.id", ondelete="CASCADE")
    )
    cluster_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("content_clusters.id", ondelete="CASCADE")
    )
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    comment_count: Mapped[int] = mapped_column(Integer, nullable=False)
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(128))
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    feed_item = relationship("FeedItem", back_populates="community_opinion")
    cluster = relationship("ContentCluster")
