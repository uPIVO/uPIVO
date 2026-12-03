from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SourceComment(Base):
    """Публичный комментарий к публикации, собранный из внешнего источника."""

    __tablename__ = "source_comments"
    __table_args__ = (
        Index("ix_source_comments_feed_item_id", "feed_item_id"),
        UniqueConstraint(
            "feed_item_id",
            "external_id",
            name="uq_source_comments_item_external",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    feed_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("feed_items.id", ondelete="CASCADE"), nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_external_id: Mapped[str | None] = mapped_column(String(255))
    reply_depth: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0"), default=0
    )
    author_label: Mapped[str | None] = mapped_column(String(255))
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)
    selection_bucket: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'latest'"), default="latest"
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    feed_item = relationship("FeedItem", back_populates="comments")
