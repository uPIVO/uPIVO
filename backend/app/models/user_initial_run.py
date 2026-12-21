"""ORM-модель состояния однократного первичного запуска после онбординга."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

INITIAL_RUN_STATUSES = (
    "queued",
    "running",
    "completed",
    "completed_with_warnings",
    "skipped",
    "failed",
)

INITIAL_RUN_STATUS_CHECK_SQL = (
    "status IN ('queued', 'running', 'completed', 'completed_with_warnings', 'skipped', 'failed')"
)

INITIAL_RUN_COUNTERS_CHECK_SQL = (
    "generation >= 1 AND manual_retry_count >= 0 AND lock_retry_count >= 0 "
    "AND sources_total >= 0 AND sources_processed >= 0 AND sources_failed >= 0 "
    "AND items_collected >= 0 AND items_analyzed >= 0 AND items_reused >= 0"
)


class UserInitialRun(Base):
    """Авторитетное состояние однократного первичного сбора и анализа для аккаунта."""

    __tablename__ = "user_initial_runs"
    __mapper_args__ = {"eager_defaults": False}
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_user_initial_runs"),
        UniqueConstraint("user_id", name="uq_user_initial_runs_user_id"),
        CheckConstraint(INITIAL_RUN_STATUS_CHECK_SQL, name="ck_user_initial_runs_status"),
        CheckConstraint(
            INITIAL_RUN_COUNTERS_CHECK_SQL,
            name="ck_user_initial_runs_counters_non_negative",
        ),
        Index("ix_user_initial_runs_status_updated_at", "status", "updated_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", name="fk_user_initial_runs_user_id_users", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    generation: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    manual_retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    lock_retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    sources_total: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    sources_processed: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    sources_failed: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    items_collected: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    items_analyzed: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    items_reused: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
