from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    FetchedValue,
    Identity,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import SourceType, source_type_enum


class Source(Base):
    __tablename__ = "sources"
    __mapper_args__ = {"eager_defaults": False}
    __table_args__ = (
        CheckConstraint(
            "type NOT IN ('youtube', 'habr') OR external_id IS NOT NULL",
            name="ck_sources_youtube_habr_external_id_required",
        ),
        CheckConstraint(
            "sync_status IN ('active', 'syncing', 'error')",
            name="ck_sources_sync_status",
        ),
        Index("idx_sources_type_external_id", "type", "external_id"),
        Index(
            "uq_sources_telegram_external_id",
            "type",
            "external_id",
            unique=True,
            postgresql_where=text("type = 'telegram'"),
        ),
        Index(
            "uq_sources_reddit_external_id",
            "external_id",
            unique=True,
            postgresql_where=text("type = 'reddit'"),
        ),
        Index(
            "uq_sources_youtube_external_id",
            "external_id",
            unique=True,
            postgresql_where=text("type = 'youtube'"),
        ),
        Index(
            "uq_sources_habr_external_id",
            "external_id",
            unique=True,
            postgresql_where=text("type = 'habr'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    type: Mapped[SourceType] = mapped_column(source_type_enum, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(512))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    sync_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=text("'active'"),
        deferred=True,
    )
    last_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        server_default=FetchedValue(),
        deferred=True,
    )
    last_manual_check_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False),
        nullable=True,
        server_default=FetchedValue(),
        deferred=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
