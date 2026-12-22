"""Расширение таблицы users для живых гостевых воркспейсов.

Revision ID: 0020_guest_workspaces
Revises: 0019_user_initial_runs
Create Date: 2026-12-21 19:20:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0020_guest_workspaces"
down_revision = "0019_user_initial_runs"
branch_labels = None
depends_on = None

_CHECK_GUEST_CREDENTIALS = (
    "(is_guest = true AND email IS NULL AND password_hash IS NULL "
    "AND last_active_at IS NOT NULL) "
    "OR "
    "(is_guest = false AND email IS NOT NULL AND password_hash IS NOT NULL "
    "AND guest_client_key_hash IS NULL)"
)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("is_guest", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "users",
        sa.Column("last_active_at", sa.DateTime(timezone=False), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("guest_client_key_hash", sa.String(64), nullable=True),
    )
    op.alter_column("users", "email", existing_type=sa.String(320), nullable=True)
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=True)

    op.create_unique_constraint(
        "uq_users_guest_client_key_hash",
        "users",
        ["guest_client_key_hash"],
    )
    op.create_check_constraint(
        "ck_users_guest_credentials",
        "users",
        _CHECK_GUEST_CREDENTIALS,
    )
    op.create_index(
        "ix_users_guest_last_active_at",
        "users",
        ["is_guest", "last_active_at"],
        unique=False,
    )


def _delete_guest_personal_data() -> None:
    """Удаляет невостребованные гостевые строки перед возвратом NOT NULL на email/password_hash.

    Общие таблицы каталога (`sources`, `feed_items`, `content_clusters`,
    `community_opinion_summaries`) не затрагиваются.
    """
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "users" not in tables:
        return

    guest_ids_sql = "SELECT id FROM users WHERE is_guest = true"

    if "digests" in tables:
        if "digest_items" in tables:
            bind.execute(
                sa.text(
                    "DELETE FROM digest_items "
                    "WHERE digest_id IN "
                    f"(SELECT id FROM digests WHERE user_id IN ({guest_ids_sql}))"
                )
            )
        bind.execute(sa.text(f"DELETE FROM digests WHERE user_id IN ({guest_ids_sql})"))

    if "user_digest_settings" in tables:
        bind.execute(
            sa.text(f"DELETE FROM user_digest_settings WHERE user_id IN ({guest_ids_sql})")
        )

    if "favorites" in tables:
        bind.execute(sa.text(f"DELETE FROM favorites WHERE user_id IN ({guest_ids_sql})"))

    if "folders" in tables:
        if "feed_item_folders" in tables:
            bind.execute(
                sa.text(
                    "DELETE FROM feed_item_folders "
                    "WHERE folder_id IN "
                    f"(SELECT id FROM folders WHERE user_id IN ({guest_ids_sql}))"
                )
            )
        bind.execute(
            sa.text(f"UPDATE folders SET parent_id = NULL WHERE user_id IN ({guest_ids_sql})")
        )
        bind.execute(sa.text(f"DELETE FROM folders WHERE user_id IN ({guest_ids_sql})"))

    for table_name in (
        "feedback",
        "user_item_scores",
        "user_interests",
        "user_sources",
        "user_initial_runs",
    ):
        if table_name in tables:
            bind.execute(sa.text(f"DELETE FROM {table_name} WHERE user_id IN ({guest_ids_sql})"))

    bind.execute(sa.text("DELETE FROM users WHERE is_guest = true"))


def downgrade() -> None:
    _delete_guest_personal_data()

    op.drop_index("ix_users_guest_last_active_at", table_name="users")
    op.drop_constraint("ck_users_guest_credentials", "users", type_="check")
    op.drop_constraint("uq_users_guest_client_key_hash", "users", type_="unique")

    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=False)
    op.alter_column("users", "email", existing_type=sa.String(320), nullable=False)

    op.drop_column("users", "guest_client_key_hash")
    op.drop_column("users", "last_active_at")
    op.drop_column("users", "is_guest")
