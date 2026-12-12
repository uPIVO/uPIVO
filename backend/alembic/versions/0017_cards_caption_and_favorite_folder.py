"""Add image caption and favorite folder_id for 4-card layouts.

Revision ID: 0017_cards_caption_folder
Revises: 0016_parser_images_and_comments
Create Date: 2026-12-12 13:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0017_cards_caption_folder"
down_revision = "0016_parser_images_and_comments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("feed_item_images", sa.Column("caption", sa.Text(), nullable=True))
    op.add_column("favorites", sa.Column("folder_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_favorites_folder_id",
        "favorites",
        "folders",
        ["folder_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_favorites_folder_id", "favorites", ["folder_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_favorites_folder_id", table_name="favorites")
    op.drop_constraint("fk_favorites_folder_id", "favorites", type_="foreignkey")
    op.drop_column("favorites", "folder_id")
    op.drop_column("feed_item_images", "caption")
