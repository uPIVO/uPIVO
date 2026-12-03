# Data Model: Parser Images and Community Opinion Summaries

**Feature**: `001-parser-images-comments`
**Date**: 2026-12-02

All new tables belong to the **shared global content layer** (Constitution Principle I) and follow the repository's `BigInteger`, `Identity(always=True)` primary key convention. Schema changes will be delivered as a new Alembic migration (`0016_parser_images_and_comments.py`) on top of `0015_digest_settings`.

## Entity Overview

```mermaid
erDiagram
    feed_items ||--o{ feed_item_images : "has images"
    feed_items ||--o{ source_comments : "has comments"
    feed_items ||--o| community_opinion_summaries : "item opinion"
    content_clusters ||--o| community_opinion_summaries : "cluster opinion"
    content_clusters ||--o{ cluster_items : "contains"
    feed_items ||--o| cluster_items : "belongs to"
```

## 1. Existing Table Extensions: `feed_items`

Add two columns to `feed_items` (`backend/app/models/feed_item.py`) to track staged comment refreshes:

| Column | Type | Nullable | Default | Notes |
|--------|------|----------|---------|-------|
| `comment_refresh_stage` | `SmallInteger` | No | `0` | `0`=initial, `1`=1h checked, `2`=6h checked, `3`=24h/done |
| `last_comments_synced_at` | `DateTime(timezone=True)` | Yes | `NULL` | Timestamp of last comment sync attempt |

**Index**: Partial index `ix_feed_items_comment_refresh_pending` on `(comment_refresh_stage, published_at)` `WHERE comment_refresh_stage < 3` to keep the 15-minute Celery Beat sweep fast.

## 2. New Table: `feed_item_images`

Model: `FeedItemImage` (`backend/app/models/feed_item_image.py`)

| Column | Type | Nullable | Default | Constraints / Notes |
|--------|------|----------|---------|---------------------|
| `id` | `BigInteger` | No | `Identity(always=True)` | Primary key |
| `feed_item_id` | `BigInteger` | No | — | FK `feed_items.id` `ON DELETE CASCADE`, indexed |
| `storage_key` | `String(128)` | No | — | Unique (`uq_feed_item_images_storage_key`), format `<uuid4_hex>.<ext>` |
| `mime_type` | `String(32)` | No | — | One of `image/jpeg`, `image/png`, `image/webp` |
| `size_bytes` | `Integer` | No | — | `> 0` and `<= 10485760` (10 MB) |
| `width` | `Integer` | Yes | `NULL` | Optional pixel width |
| `height` | `Integer` | Yes | `NULL` | Optional pixel height |
| `position` | `Integer` | No | `0` | Display order within the item (`0`..`9`) |
| `is_primary` | `Boolean` | No | `False` | Partial unique index `uq_feed_item_images_primary` on `(feed_item_id) WHERE is_primary = true` |
| `source_url` | `Text` | Yes | `NULL` | Original external URL (for audit/dedup; never served to clients) |
| `sha256` | `String(64)` | Yes | `NULL` | Content hash; unique per item `uq_feed_item_images_item_sha256(feed_item_id, sha256)` |
| `created_at` | `DateTime(timezone=True)` | No | `func.now()` | Creation timestamp |

**Validation & Rules**:
- At most 10 images per `feed_item_id`.
- Exactly one image per item with images has `is_primary = True` (typically `position = 0`).
- For a `ContentCluster`, the primary preview image is the primary image of the cluster's primary `FeedItem` (falling back to the earliest cluster item that has an image). The expanded cluster gallery returns all images across all items in the cluster, ordered by `(is_primary_item DESC, item_published_at DESC, position ASC)`, deduplicated by `sha256`.

## 3. New Table: `source_comments`

Model: `SourceComment` (`backend/app/models/source_comment.py`)

| Column | Type | Nullable | Default | Constraints / Notes |
|--------|------|----------|---------|---------------------|
| `id` | `BigInteger` | No | `Identity(always=True)` | Primary key |
| `feed_item_id` | `BigInteger` | No | — | FK `feed_items.id` `ON DELETE CASCADE`, indexed |
| `external_id` | `String(255)` | No | — | Unique per item `uq_source_comments_item_external(feed_item_id, external_id)` |
| `parent_external_id` | `String(255)` | Yes | `NULL` | External ID of parent comment for reply hierarchy |
| `reply_depth` | `SmallInteger` | No | `0` | `0` for top-level, `1..2` for bounded replies |
| `author_label` | `String(255)` | Yes | `NULL` | Display name / username from source |
| `body_text` | `Text` | No | — | Cleaned plain-text comment body |
| `score` | `Integer` | Yes | `NULL` | Upvotes/likes, or total reaction count for Telegram (`NULL` if unavailable) |
| `selection_bucket` | `String(16)` | No | `'latest'` | `top`, `recent`, or `latest` |
| `published_at` | `DateTime(timezone=True)` | Yes | `NULL` | Original comment timestamp |
| `collected_at` | `DateTime(timezone=True)` | No | `func.now()` | Collection/upsert timestamp |

**Validation & Rules**:
- Upsert on `(feed_item_id, external_id)` updates `score`, `selection_bucket`, and `collected_at` without duplicating rows.
- Bounded collection per item: up to 50 `top` + up to 15 `recent` (for scored sources and Telegram using total reaction count as `score`). When fewer than 50 comments have `score > 0` (common in Telegram discussions), backfill the remaining slots up to 50 with `recent` comments (or up to 50 `latest` when no scores/reactions exist).

## 4. New Table: `community_opinion_summaries`

Model: `CommunityOpinionSummary` (`backend/app/models/community_opinion.py`)

| Column | Type | Nullable | Default | Constraints / Notes |
|--------|------|----------|---------|---------------------|
| `id` | `BigInteger` | No | `Identity(always=True)` | Primary key |
| `target_kind` | `String(16)` | No | — | `feed_item` or `cluster` |
| `feed_item_id` | `BigInteger` | Yes | `NULL` | FK `feed_items.id` `ON DELETE CASCADE`, unique |
| `cluster_id` | `BigInteger` | Yes | `NULL` | FK `content_clusters.id` `ON DELETE CASCADE`, unique |
| `summary_text` | `Text` | No | — | Synthesized Russian "Мнение общества" summary |
| `comment_count` | `Integer` | No | — | Number of non-trivial comments covered |
| `input_fingerprint` | `String(64)` | No | — | SHA-256 of normalized comment payload + prompt policy version |
| `model_name` | `String(128)` | Yes | `NULL` | LLM model identifier used |
| `generated_at` | `DateTime(timezone=True)` | No | `func.now()` | Initial/last generation timestamp |
| `updated_at` | `DateTime(timezone=True)` | No | `func.now()` | Last update timestamp |

**Check Constraint (`ck_community_opinion_target`)**:
- `(target_kind = 'feed_item' AND feed_item_id IS NOT NULL AND cluster_id IS NULL) OR (target_kind = 'cluster' AND cluster_id IS NOT NULL AND feed_item_id IS NULL)`

## State Transitions

### Comment Refresh Lifecycle (per `FeedItem`)
- `stage 0` (initial ingestion) -> `stage 1` (after >= 1h) -> `stage 2` (after >= 6h) -> `stage 3` (after >= 24h, terminal).
- Polling stops permanently once `comment_refresh_stage == 3`.

### Community Opinion Regeneration Gate
- **Skip**: non-trivial comments `< 3` (no row created; if an existing cluster's comments were cleared, omit).
- **Create**: no existing row and non-trivial comments `>= 3`.
- **Regenerate**: existing row present AND `input_fingerprint` changed AND (`new_count >= old_count + 5` OR `new_count >= ceil(old_count * 1.25)`).
- **No-op**: otherwise, preserve existing summary without calling LLM.
