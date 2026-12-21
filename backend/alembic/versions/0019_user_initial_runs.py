"""Таблица состояния однократного первичного запуска после онбординга.

Revision ID: 0019_user_initial_runs
Revises: 0018_frontend_mvp_gaps
Create Date: 2026-12-21 17:45:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0019_user_initial_runs"
down_revision = "0018_frontend_mvp_gaps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_initial_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "manual_retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("lock_retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sources_total", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sources_processed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sources_failed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_collected", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_analyzed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_reused", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("reason_code", sa.String(64), nullable=True),
        sa.Column("task_id", sa.String(128), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=False), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_user_initial_runs"),
        sa.UniqueConstraint("user_id", name="uq_user_initial_runs_user_id"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_initial_runs_user_id_users",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'completed_with_warnings', "
            "'skipped', 'failed')",
            name="ck_user_initial_runs_status",
        ),
        sa.CheckConstraint(
            "generation >= 1 AND manual_retry_count >= 0 AND lock_retry_count >= 0 "
            "AND sources_total >= 0 AND sources_processed >= 0 AND sources_failed >= 0 "
            "AND items_collected >= 0 AND items_analyzed >= 0 AND items_reused >= 0",
            name="ck_user_initial_runs_counters_non_negative",
        ),
    )
    op.create_index(
        "ix_user_initial_runs_status_updated_at",
        "user_initial_runs",
        ["status", "updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_user_initial_runs_status_updated_at", table_name="user_initial_runs")
    op.drop_table("user_initial_runs")
