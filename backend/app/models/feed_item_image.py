from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class FeedItemImage(Base):
    """Изображение публикации в управляемом хранилище медиа."""

    __tablename__ = "feed_item_images"
    __table_args__ = (
        Index("ix_feed_item_images_feed_item_id", "feed_item_id"),
        UniqueConstraint("storage_key", name="uq_feed_item_images_storage_key"),
        UniqueConstraint("feed_item_id", "sha256", name="uq_feed_item_images_item_sha256"),
        Index(
            "uq_feed_item_images_primary",
            "feed_item_id",
            unique=True,
            postgresql_where=text("is_primary = true"),
        ),
        CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name="ck_feed_item_images_size_bytes",
        ),
        CheckConstraint(
            "position >= 0 AND position < 10",
            name="ck_feed_item_images_position",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    feed_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("feed_items.id", ondelete="CASCADE"), nullable=False
    )
    storage_key: Mapped[str] = mapped_column(String(128), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(32), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    source_url: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64))
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    feed_item = relationship("FeedItem", back_populates="images")
