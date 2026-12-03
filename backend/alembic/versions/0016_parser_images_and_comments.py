"""Parser images, source comments, and community opinion summaries.

Revision ID: 0016_parser_images_and_comments
Revises: 0015_digest_settings
Create Date: 2026-12-02 17:45:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0016_parser_images_and_comments"
down_revision = "0015_digest_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "feed_items",
        sa.Column(
            "comment_refresh_stage",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "feed_items",
        sa.Column(
            "last_comments_synced_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_feed_items_comment_refresh_pending",
        "feed_items",
        ["comment_refresh_stage", "published_at"],
        unique=False,
        postgresql_where=sa.text("comment_refresh_stage < 3"),
    )

    op.create_table(
        "feed_item_images",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("feed_item_id", sa.BigInteger(), nullable=False),
        sa.Column("storage_key", sa.String(length=128), nullable=False),
        sa.Column("mime_type", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column(
            "position",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "is_primary",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name="ck_feed_item_images_size_bytes",
        ),
        sa.CheckConstraint(
            "position >= 0 AND position < 10",
            name="ck_feed_item_images_position",
        ),
        sa.ForeignKeyConstraint(
            ["feed_item_id"],
            ["feed_items.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_key", name="uq_feed_item_images_storage_key"),
        sa.UniqueConstraint(
            "feed_item_id",
            "sha256",
            name="uq_feed_item_images_item_sha256",
        ),
    )
    op.create_index(
        "ix_feed_item_images_feed_item_id",
        "feed_item_images",
        ["feed_item_id"],
        unique=False,
    )
    op.create_index(
        "uq_feed_item_images_primary",
        "feed_item_images",
        ["feed_item_id"],
        unique=True,
        postgresql_where=sa.text("is_primary = true"),
    )

    op.create_table(
        "source_comments",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("feed_item_id", sa.BigInteger(), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("parent_external_id", sa.String(length=255), nullable=True),
        sa.Column(
            "reply_depth",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("author_label", sa.String(length=255), nullable=True),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column(
            "selection_bucket",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'latest'"),
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["feed_item_id"],
            ["feed_items.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "feed_item_id",
            "external_id",
            name="uq_source_comments_item_external",
        ),
    )
    op.create_index(
        "ix_source_comments_feed_item_id",
        "source_comments",
        ["feed_item_id"],
        unique=False,
    )

    op.create_table(
        "community_opinion_summaries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("target_kind", sa.String(length=16), nullable=False),
        sa.Column("feed_item_id", sa.BigInteger(), nullable=True),
        sa.Column("cluster_id", sa.BigInteger(), nullable=True),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("comment_count", sa.Integer(), nullable=False),
        sa.Column("input_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("model_name", sa.String(length=128), nullable=True),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "(target_kind = 'feed_item' AND feed_item_id IS NOT NULL AND cluster_id IS NULL) "
            "OR (target_kind = 'cluster' AND cluster_id IS NOT NULL AND feed_item_id IS NULL)",
            name="ck_community_opinion_target",
        ),
        sa.ForeignKeyConstraint(
            ["feed_item_id"],
            ["feed_items.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["cluster_id"],
            ["content_clusters.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "feed_item_id",
            name="uq_community_opinion_summaries_feed_item_id",
        ),
        sa.UniqueConstraint(
            "cluster_id",
            name="uq_community_opinion_summaries_cluster_id",
        ),
    )


def downgrade() -> None:
    op.drop_table("community_opinion_summaries")
    op.drop_index("ix_source_comments_feed_item_id", table_name="source_comments")
    op.drop_table("source_comments")
    op.drop_index("uq_feed_item_images_primary", table_name="feed_item_images")
    op.drop_index("ix_feed_item_images_feed_item_id", table_name="feed_item_images")
    op.drop_table("feed_item_images")
    op.drop_index("ix_feed_items_comment_refresh_pending", table_name="feed_items")
    op.drop_column("feed_items", "last_comments_synced_at")
    op.drop_column("feed_items", "comment_refresh_stage")
