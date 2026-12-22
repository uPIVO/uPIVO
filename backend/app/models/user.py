from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    """Account row for registered users and temporary Live Guest workspaces."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("guest_client_key_hash", name="uq_users_guest_client_key_hash"),
        CheckConstraint(
            "(is_guest = true AND email IS NULL AND password_hash IS NULL "
            "AND last_active_at IS NOT NULL) "
            "OR "
            "(is_guest = false AND email IS NOT NULL AND password_hash IS NOT NULL "
            "AND guest_client_key_hash IS NULL)",
            name="ck_users_guest_credentials",
        ),
        Index("ix_users_guest_last_active_at", "is_guest", "last_active_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True, unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_guest: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    last_active_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
    guest_client_key_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
