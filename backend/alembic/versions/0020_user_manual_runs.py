"""Таблица состояния ручных персональных запусков обновления ленты.

Revision ID: 0020_user_manual_runs
Revises: 0019_user_initial_runs
Create Date: 2026-12-21 19:30:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0020_user_manual_runs"
down_revision = "0019_user_initial_runs"
branch_labels = None
depends_on = None

_ACTIVE_RUN_WHERE_SQL = "status IN ('queued', 'running')"


def upgrade() -> None:
    op.create_table(
        "user_manual_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("lock_retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sources_total", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sources_processed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sources_failed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_collected", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_analyzed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_reused", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("scores_updated", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("reason_code", sa.String(64), nullable=True),
        sa.Column("task_id", sa.String(128), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=False), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=False), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=False),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=False),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_manual_runs"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_manual_runs_user_id_users",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'completed_with_warnings', 'failed')",
            name="ck_user_manual_runs_status",
        ),
        sa.CheckConstraint(
            "lock_retry_count >= 0 AND sources_total >= 0 AND sources_processed >= 0 "
            "AND sources_failed >= 0 AND items_collected >= 0 AND items_analyzed >= 0 "
            "AND items_reused >= 0 AND scores_updated >= 0",
            name="ck_user_manual_runs_counters_non_negative",
        ),
    )
    op.create_index(
        "uq_user_manual_runs_one_active_per_user",
        "user_manual_runs",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text(_ACTIVE_RUN_WHERE_SQL),
        sqlite_where=sa.text(_ACTIVE_RUN_WHERE_SQL),
    )
    op.create_index(
        "ix_user_manual_runs_user_created_at",
        "user_manual_runs",
        ["user_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_user_manual_runs_status_updated_at",
        "user_manual_runs",
        ["status", "updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_user_manual_runs_status_updated_at", table_name="user_manual_runs")
    op.drop_index("ix_user_manual_runs_user_created_at", table_name="user_manual_runs")
    op.drop_index("uq_user_manual_runs_one_active_per_user", table_name="user_manual_runs")
    op.drop_table("user_manual_runs")
