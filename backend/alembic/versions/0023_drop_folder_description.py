"""Удаление колонки description из таблицы folders.

Revision ID: 0023_drop_folder_description
Revises: 0022_source_fk_cascades
Create Date: 2026-12-26 12:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0023_drop_folder_description"
down_revision = "0022_source_fk_cascades"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("folders", "description")


def downgrade() -> None:
    op.add_column("folders", sa.Column("description", sa.Text(), nullable=True))
