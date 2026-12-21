from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    Integer,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class UserDigestSetting(Base):
    """Пользовательские настройки генерации дайджестов."""

    __tablename__ = "user_digest_settings"
    __mapper_args__ = {"eager_defaults": False}
    __table_args__ = (
        CheckConstraint(
            "period_hours >= 1 AND period_hours <= 168",
            name="chk_user_digest_settings_period_hours",
        ),
        CheckConstraint(
            "max_items >= 1 AND max_items <= 100",
            name="chk_user_digest_settings_max_items",
        ),
        CheckConstraint(
            "default_type IN ('general', 'topic')",
            name="chk_user_digest_settings_default_type",
        ),
    )

    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    period_hours: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("24"),
    )
    max_items: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("15"),
    )
    default_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=text("'general'"),
        deferred=True,
    )
    schedule_time: Mapped[str] = mapped_column(
        String(5),
        nullable=False,
        server_default=text("'20:00'"),
        deferred=True,
    )
    source_ids: Mapped[list[int] | None] = mapped_column(
        JSON,
        nullable=True,
        server_default=FetchedValue(),
        deferred=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False),
        nullable=True,
        onupdate=datetime.utcnow,
    )

    user = relationship("User", backref="digest_settings")
