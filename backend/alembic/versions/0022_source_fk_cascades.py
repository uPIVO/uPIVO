"""Выравнивание ON DELETE CASCADE для 5 внешних ключей на sources.id и feed_items.id.

Revision ID: 0022_source_fk_cascades
Revises: 0021_user_manual_runs
Create Date: 2026-12-22 18:30:00.000000
"""

from alembic import op

revision = "0022_source_fk_cascades"
down_revision = "0021_user_manual_runs"
branch_labels = None
depends_on = None

_FK_SPECS: tuple[tuple[str, str, str, list[str], list[str]], ...] = (
    (
        "feed_items_source_id_fkey",
        "feed_items",
        "sources",
        ["source_id"],
        ["id"],
    ),
    (
        "user_sources_source_id_fkey",
        "user_sources",
        "sources",
        ["source_id"],
        ["id"],
    ),
    (
        "telegram_sync_state_source_id_fkey",
        "telegram_sync_state",
        "sources",
        ["source_id"],
        ["id"],
    ),
    (
        "cluster_items_feed_item_id_fkey",
        "cluster_items",
        "feed_items",
        ["feed_item_id"],
        ["id"],
    ),
    (
        "feed_item_folders_feed_item_id_fkey",
        "feed_item_folders",
        "feed_items",
        ["feed_item_id"],
        ["id"],
    ),
)


def upgrade() -> None:
    for constraint_name, source_table, referent_table, local_cols, remote_cols in _FK_SPECS:
        op.drop_constraint(constraint_name, source_table, type_="foreignkey")
        op.create_foreign_key(
            constraint_name,
            source_table,
            referent_table,
            local_cols,
            remote_cols,
            ondelete="CASCADE",
        )


def downgrade() -> None:
    for constraint_name, source_table, referent_table, local_cols, remote_cols in reversed(
        _FK_SPECS
    ):
        op.drop_constraint(constraint_name, source_table, type_="foreignkey")
        op.create_foreign_key(
            constraint_name,
            source_table,
            referent_table,
            local_cols,
            remote_cols,
        )
