"""Расширение схемы БД для фронтенд-MVP: папки дайджестов, настройки и статус источников.

Revision ID: 0018_frontend_mvp_gaps
Revises: 0017_cards_caption_folder
Create Date: 2026-12-20 15:15:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0018_frontend_mvp_gaps"
down_revision = "0017_cards_caption_folder"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("digests", sa.Column("folder_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_digests_folder_id",
        "digests",
        "folders",
        ["folder_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_digests_folder_id", "digests", ["folder_id"], unique=False)

    op.add_column(
        "user_digest_settings",
        sa.Column(
            "default_type",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'general'"),
        ),
    )
    op.add_column(
        "user_digest_settings",
        sa.Column(
            "schedule_time",
            sa.String(5),
            nullable=False,
            server_default=sa.text("'20:00'"),
        ),
    )
    op.add_column(
        "user_digest_settings",
        sa.Column("source_ids", sa.JSON(), nullable=True),
    )
    op.create_check_constraint(
        "chk_user_digest_settings_default_type",
        "user_digest_settings",
        "default_type IN ('general', 'topic')",
    )

    op.add_column(
        "sources",
        sa.Column(
            "sync_status",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
    )
    op.add_column("sources", sa.Column("last_error", sa.Text(), nullable=True))
    op.add_column(
        "sources",
        sa.Column("last_manual_check_at", sa.DateTime(timezone=False), nullable=True),
    )
    op.create_check_constraint(
        "ck_sources_sync_status",
        "sources",
        "sync_status IN ('active', 'syncing', 'error')",
    )

    op.add_column("user_sources", sa.Column("display_name", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("user_sources", "display_name")

    op.drop_constraint("ck_sources_sync_status", "sources", type_="check")
    op.drop_column("sources", "last_manual_check_at")
    op.drop_column("sources", "last_error")
    op.drop_column("sources", "sync_status")

    op.drop_constraint(
        "chk_user_digest_settings_default_type",
        "user_digest_settings",
        type_="check",
    )
    op.drop_column("user_digest_settings", "source_ids")
    op.drop_column("user_digest_settings", "schedule_time")
    op.drop_column("user_digest_settings", "default_type")

    op.drop_index("ix_digests_folder_id", table_name="digests")
    op.drop_constraint("fk_digests_folder_id", "digests", type_="foreignkey")
    op.drop_column("digests", "folder_id")
