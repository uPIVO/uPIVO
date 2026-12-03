# Research & Technical Decisions: Parser Images and Community Opinion Summaries

**Feature**: `001-parser-images-comments`
**Date**: 2026-12-02

## 1. Managed Media Storage & Serving

- **Decision**: Use a shared local filesystem volume (`/var/lib/upivo/media`, configurable via `MEDIA_STORAGE_DIR`) mounted into both `api` and `worker` Docker Compose services, accessed behind a provider-neutral `MediaStorage` protocol (`backend/app/storage/base.py` + `LocalMediaStorage` in `backend/app/storage/local.py`). Serve images via a public FastAPI endpoint `GET /media/{storage_key}` using unguessable UUIDv4-based keys (`<uuid>.<ext>`).
- **Rationale**:
  - Avoids introducing a new infrastructure container (MinIO/S3) to `docker-compose.yml` for v1 (Constitution Principle VI: YAGNI).
  - Keeps `api` and `worker` decoupled from storage internals so migrating to S3/R2/MinIO later requires only a new `MediaStorage` implementation.
  - Serves images with `Cache-Control: public, max-age=31536000, immutable` and `X-Content-Type-Options: nosniff`, validating `storage_key` against a strict regex (`^[0-9a-f]{32}\.(jpg|png|webp)$`) to prevent path traversal.
  - Public unauthenticated access is an intentional, documented exception to Constitution Principle III because news images are shared public content rather than user-scoped personal data.
- **Alternatives considered**:
  - *MinIO / S3 container in Docker Compose*: Adds operational weight, credentials management, and extra memory footprint for a v1 study/team deployment without immediate multi-node need.
  - *Storing image blobs in PostgreSQL (`BYTEA`)*: Bloats database backups, WAL, and memory; poor fit for binary media serving.
  - *Authenticated proxy endpoint*: Breaks standard `<img src>` caching and adds unnecessary auth overhead for public news media.

## 2. Image Validation, Limits, and Graceful Degradation

- **Decision**: Validate image bytes during download by streaming with a hard 10 MB cap (`MEDIA_MAX_BYTES = 10_485_760`), sniffing magic bytes to enforce `JPEG` (`FF D8 FF`), `PNG` (`89 50 4E 47`), or `WebP` (`RIFF....WEBP`), and capping at 10 images per `FeedItem` (`MEDIA_MAX_IMAGES_PER_ITEM = 10`). Deduplicate within an item by SHA-256 content hash. On any download error, unsupported format, size overflow, or storage `OSError` (e.g. `ENOSPC`), log a structured warning and skip the image without failing text or comment ingestion.
- **Rationale**:
  - Magic-byte inspection avoids trusting external `Content-Type` headers and avoids adding Pillow as a mandatory C dependency just for format checks (`width`/`height` remain optional metadata).
  - Streaming cap prevents OOM when a remote server returns a huge file or lies about `Content-Length`.
- **Alternatives considered**:
  - *Re-encoding/resizing all images with Pillow*: Adds CPU overhead and a new native dependency; not required by v1 spec.

## 3. Per-Source Image & Comment Extraction Strategy

- **Decision**: Extend the 4 active source connectors (`telegram`, `reddit`, `habr`, `youtube`) while keeping `rss` and `web` stubs out of scope:
  1. **Telegram** (`Telethon`):
     - *Images*: Download `MessageMediaPhoto` across single posts and `grouped_id` albums via `client.download_media(msg, file=bytes)`. Ignore videos, GIFs, stickers, audio, and documents.
     - *Comments*: When `msg.replies` indicates a linked discussion group (`replies.comments is True`), fetch a bounded window (e.g., up to 150–200 latest replies) via `client.get_messages(entity, reply_to=msg.id, limit=150)`. Compute each comment's `score` as the sum of its reaction counts (`sum(r.count for r in message.reactions.results)` when present, else `0`). Select comments with `score > 0` into `selection_bucket="top"` (up to 50, ordered by `score DESC`), and fill the remaining slots up to 50 (plus up to 15 extra if `top` filled all 50) with the newest remaining replies in `selection_bucket="recent"` (or `latest` if no reactions exist at all).
  2. **Reddit** (`httpx` + Arctic Shift API):
     - *Images*: Extract direct image URLs from `raw_payload` (`url`, `media_metadata` + `gallery_data` for galleries, `preview.images[0].source.url`) and download via `httpx`.
     - *Comments*: Query Arctic Shift `/api/comments/search` by `link_id=t3_{post_id}`; select up to 50 top-rated comments (capped at reply depth <= 2, `selection_bucket="top"`) plus up to 15 newest comments not already in the top set (`selection_bucket="recent"`).
  3. **Habr** (`httpx` + `BeautifulSoup`):
     - *Images*: Extract `leadData.imageUrl` and `<img src>` from `textHtml` before `clean_html` strips tags, then download via `httpx`.
     - *Comments*: Fetch `https://habr.com/kek/v2/articles/{article_id}/comments`, strip HTML from comment bodies, and select up to 50 top-rated (reply depth <= 2, `selection_bucket="top"`) plus up to 15 newest not in top set (`selection_bucket="recent"`).
  4. **YouTube** (`httpx` + `feedparser`):
     - *Images*: Download the `thumbnail_url` already captured in `raw_payload` into managed media storage.
     - *Comments*: Use optional YouTube Data API v3 `commentThreads.list` when `YOUTUBE_API_KEY` is configured (`order=relevance` up to 50 + `order=time` up to 15, bounded replies); if unconfigured or comments are disabled, skip gracefully without scraping or bypassing bot checks.
- **Rationale**: Reuses existing client libraries (`telethon`, `httpx`, `beautifulsoup4`, `feedparser`) with zero new runtime dependencies.
- **Alternatives considered**:
  - *Headless browser scraping for YouTube comments*: Fragile, slow, violates bot/CAPTCHA rules, and adds heavy dependencies.

## 4. Staged Background Comment Refresh & Regeneration Gate

- **Decision**: Track refresh progress directly on `feed_items` via `comment_refresh_stage` (`SmallInteger`, default `0`: `0=initial`, `1=1h`, `2=6h`, `3=24h/complete`) and `last_comments_synced_at` (`DateTime(timezone=True)`). Run a Celery Beat periodic task (`comments.refresh_staged`, default every 15 minutes) that selects items where `comment_refresh_stage < 3` and elapsed time since `published_at` (fallback `collected_at`) has reached the next stage (`1h`, `6h`, `24h`). After upserting comments, regenerate the Community Opinion summary only if:
  - No summary exists yet and non-trivial comment count >= `COMMUNITY_OPINION_MIN_COMMENTS` (default `3`), OR
  - A summary exists and `current_count >= prior_count + 5` OR `current_count >= ceil(prior_count * 1.25)`.
- **Rationale**:
  - Matches FR-006 exactly without needing a separate scheduling table.
  - Prevents redundant paid LLM calls when discussion is quiet (Constitution Principle II).
- **Alternatives considered**:
  - *Per-item Celery `countdown` ETA tasks*: Lost on Redis restart and harder to inspect/rate-limit than a DB-backed Beat sweep.

## 5. Community Opinion AI Adapter & Prompt Policy

- **Decision**: Add `summarize_community_opinion(self, unit: CommunityOpinionInput) -> CommunityOpinionResult` and `community_opinion_fingerprint_for(self, unit: CommunityOpinionInput) -> str` to `LLMAdapter` in `backend/app/ai/base.py`, implemented in `OpenRouterAdapter` and `OpenAISummaryAdapter` and wired exclusively through `backend/app/ai/factory.py`. Define the Russian-language prompt under `[community_opinion]` in `backend/app/ai/analysis_policy.toml`.
- **Rationale**:
  - Strictly follows Constitution Principle II (provider-neutral AI adapters, external calls outside open DB transactions, idempotent fingerprinting).
  - Passes `selection_bucket` (`top` / `recent` / `latest`), `score`, `reply_depth`, and `published_at` so the model can distinguish top-rated consensus from recent reactions.
  - Pre-filters trivial noise comments (e.g., stripped text < 10 characters or emoji-only) before counting against the minimum threshold (`3`), ensuring 0% fabricated opinions.
- **Alternatives considered**:
  - *Reusing `summarize(ContentUnitInput)` by concatenating comments into `body_text`*: Mixes news summary and community opinion prompts/fingerprints and violates FR-008's requirement for a distinct summary artifact.

## 6. Frontend Scope & API Contract Readiness

- **Decision**: Since `frontend/` currently contains only a placeholder `README.md`, v1 implements the complete backend REST API contracts (`FeedItemListItem.preview_image`, `FeedItemDetail.images`, `FeedItemDetail.community_opinion`, `FeedItemDetail.comments`, and `GET /media/{storage_key}`) and documents the exact UI contract for the upcoming Next.js frontend.
- **Rationale**: Avoids inventing a frontend scaffold outside the team's planned Next.js module setup (Constitution Principle VI).
