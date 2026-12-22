"""ORM-модель состояния ручного персонального обновления ленты."""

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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

MANUAL_RUN_STATUSES = (
    "queued",
    "running",
    "completed",
    "completed_with_warnings",
    "failed",
)

MANUAL_RUN_STATUS_CHECK_SQL = (
    "status IN ('queued', 'running', 'completed', 'completed_with_warnings', 'failed')"
)

MANUAL_RUN_COUNTERS_CHECK_SQL = (
    "lock_retry_count >= 0 AND sources_total >= 0 AND sources_processed >= 0 "
    "AND sources_failed >= 0 AND items_collected >= 0 AND items_analyzed >= 0 "
    "AND items_reused >= 0 AND scores_updated >= 0"
)

_ACTIVE_RUN_WHERE_SQL = "status IN ('queued', 'running')"


class UserManualRun(Base):
    """Запись попытки ручного персонального запуска конвейера для аккаунта."""

    __tablename__ = "user_manual_runs"
    __mapper_args__ = {"eager_defaults": False}
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_user_manual_runs"),
        CheckConstraint(MANUAL_RUN_STATUS_CHECK_SQL, name="ck_user_manual_runs_status"),
        CheckConstraint(
            MANUAL_RUN_COUNTERS_CHECK_SQL,
            name="ck_user_manual_runs_counters_non_negative",
        ),
        Index(
            "uq_user_manual_runs_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text(_ACTIVE_RUN_WHERE_SQL),
            sqlite_where=text(_ACTIVE_RUN_WHERE_SQL),
        ),
        Index("ix_user_manual_runs_user_created_at", "user_id", "created_at", "id"),
        Index("ix_user_manual_runs_status_updated_at", "status", "updated_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", name="fk_user_manual_runs_user_id_users", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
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
    scores_updated: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
