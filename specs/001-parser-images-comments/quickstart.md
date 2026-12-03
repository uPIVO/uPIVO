# Quickstart & Validation Guide: Parser Images and Community Opinion Summaries

**Feature**: `001-parser-images-comments`
**Date**: 2026-12-02

## Prerequisites

- Docker Compose stack running (`postgres`, `redis`) or local PostgreSQL + Redis configured in `.env`.
- `MEDIA_STORAGE_DIR` writable by both `api` and `worker` (in Docker Compose, mounted via the shared `media-data` volume at `/var/lib/upivo/media`).
- Optional: `YOUTUBE_API_KEY` in `.env` if validating YouTube comment collection (without it, YouTube thumbnail ingestion still works and comments are skipped gracefully).

## 1. Apply Database Migration

From `backend/`:

```bash
uv run alembic upgrade head
uv run alembic check
```

Expected: Migration `0016_parser_images_and_comments` applies cleanly and `alembic check` reports no pending model drift.

## 2. Run Automated Tests & Linter

From `backend/`:

```bash
uv run ruff check .
uv run pytest tests/unit/test_media_storage.py tests/unit/test_comment_selection.py tests/unit/test_community_opinion.py tests/integration/test_feed_images_comments.py
```

Expected:
- Image validation rejects unsupported MIME types, files > 10 MB, and > 10 images per item, and degrades gracefully on storage `OSError`.
- Comment selection caps at 50 top + 15 recent (scored) or 50 latest (unscored) and filters trivial noise.
- Community Opinion generation skips items with `< 3` non-trivial comments and respects the `+5` or `+25%` regeneration threshold.
- Feed API returns `preview_image` on `GET /api/feed` and `images`, `community_opinion`, and `comments` on `GET /api/feed/{item_id}`.

## 3. End-to-End Smoke Validation (Local Stack)

1. Start services from repo root:
   ```bash
   docker compose --profile workers up -d --build
   ```
2. Trigger collection + pipeline for an active source (e.g., Habr or Reddit) that has posts with images and comments.
3. Verify collapsed feed (`GET /api/feed`):
   - Items with images return a single `preview_image.url` under `/media/<uuid>.<ext>`.
   - Fetching `GET /media/<uuid>.<ext>` without an `Authorization` header returns `200 OK` with `image/*` content type.
4. Verify expanded view (`GET /api/feed/{item_id}`):
   - `images` contains all collected images for the item or cluster.
   - `community_opinion` is populated for items/clusters with `>= 3` non-trivial comments and `null` for items with `0` or trivial comments.
   - `comments` returns the persisted raw comments.
   - Re-requesting `GET /api/feed/{item_id}` triggers zero external HTTP/Telethon calls and zero LLM calls.
