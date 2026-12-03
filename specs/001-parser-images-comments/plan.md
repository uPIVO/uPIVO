# Implementation Plan: Parser Images and Community Opinion Summaries

**Branch**: `feat/parser-images-comments` | **Date**: 2026-12-02 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/001-parser-images-comments/spec.md`

## Summary

Add image ingestion (downloaded into managed media storage and served via public unguessable UUID URLs) and bounded public comment collection across the 4 active source connectors (`telegram`, `reddit`, `habr`, `youtube`), staged background comment refreshes (~1h, ~6h, ~24h), and a shared "Community Opinion" ("Мнение общества") AI summary generated for both individual `FeedItem`s and `ContentCluster`s. Expose 1 primary `preview_image` on collapsed feed cards (`GET /api/feed`) and full `images`, `community_opinion`, and persisted raw `comments` on expanded item/cluster views (`GET /api/feed/{item_id}`).

## Technical Context

**Language/Version**: Python 3.12 (`uv`, `>=3.12,<3.13`)
**Primary Dependencies**: FastAPI, SQLAlchemy 2, Alembic, PostgreSQL (`psycopg`), Redis, Celery / Celery Beat, Telethon, `httpx`, BeautifulSoup4, `feedparser`, Pydantic Settings, `Pillow` (added for image validation and `width`/`height` extraction)
**Storage**: PostgreSQL 16 (shared global content tables: `feed_item_images`, `source_comments`, `community_opinion_summaries` + `feed_items` refresh columns) and a shared Docker volume (`/var/lib/upivo/media`) behind a provider-neutral `MediaStorage` protocol
**Testing**: `pytest` (unit + integration) and `ruff check .` from `backend/`; `alembic upgrade head` & `alembic check` for schema verification
**Target Platform**: Linux Docker Compose stack (`postgres`, `redis`, `migrate`, `api`, `worker`, `beat`)
**Project Type**: Backend web service (`backend/`) with reserved Next.js frontend directory (`frontend/`, currently placeholder only)
**Performance Goals**: Zero external network or LLM calls on read-facing HTTP endpoints (`GET /api/feed`, `GET /api/feed/{item_id}`); immutable cache headers on `GET /media/{storage_key}`
**Constraints**:
- Images: `JPEG`/`PNG`/`WebP` only, max 10 MB per file, max 10 images per `FeedItem`, graceful degradation on download or storage failure (`ENOSPC`/unavailable)
- Comments: up to 50 top-rated (reply depth <= 2) + up to 15 newest not in top set; for Telegram, `score` is total reaction count (`message.reactions.results`), backfilling remaining slots up to 50 with `recent` comments when fewer than 50 comments have reactions (or 50 `latest` if none)
- Staged refreshes: ~1h, ~6h, ~24h after publication, then stop polling; regenerate Community Opinion only when `>= 5` new comments or `+25%` growth
- Minimum threshold: `>= 3` non-trivial comments required before generating Community Opinion
**Scale/Scope**: 4 active connectors (`telegram`, `reddit`, `habr`, `youtube`); `rss` and `web` stubs out of scope; automatic image retention/pruning deferred beyond v1

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-checked after Phase 1 design.*

- **Principle I (Shared Data Model & Layer Boundaries)**: **PASS**. `feed_item_images`, `source_comments`, and `community_opinion_summaries` live in the shared global content layer; never duplicated per user. Read endpoints (`GET /api/feed`, `GET /api/feed/{item_id}`) read strictly from PostgreSQL and never trigger external fetches. `raw_payload` remains immutable.
- **Principle II (Provider-Neutral Connectors & AI Adapters)**: **PASS**. Community Opinion summarization extends `LLMAdapter` in `backend/app/ai/base.py`, implemented in `OpenRouterAdapter` and `OpenAISummaryAdapter`, wired exclusively via `backend/app/ai/factory.py`. External LLM calls execute outside open DB transactions, and `input_fingerprint` + regeneration thresholds prevent duplicate paid calls.
- **Principle III (Security, Auth & Secret Hygiene)**: **PASS WITH DOCUMENTED EXCEPTION**. All `/api/*` routes keep existing Bearer token auth and owner checks. `GET /media/{storage_key}` is intentionally public using unguessable UUIDv4 keys (`^[0-9a-f]{32}\.(jpg|png|webp)$`) because news images are shared public content, not personal data (see Complexity Tracking below). Optional `YOUTUBE_API_KEY` stays in `.env` and is never logged or exposed.
- **Principle IV (Migration-Driven Schema Evolution)**: **PASS**. All schema changes are delivered in a new forward Alembic migration (`0016_parser_images_and_comments.py`) verified with `uv run alembic upgrade head` and `uv run alembic check`.
- **Principle V (Verifiable Quality & Honest Failures)**: **PASS**. Unit and integration tests cover media validation, graceful storage failure, comment selection/dedup, regeneration gates, and feed API contracts; verified with `uv run ruff check .` and `uv run pytest`.
- **Principle VI (Spec-First Simplicity / YAGNI)**: **PASS**. Uses a shared local volume behind `MediaStorage` instead of adding MinIO/S3 containers; adds only `Pillow` for reliable image validation and dimension extraction; does not scaffold premature frontend code.

## Project Structure

### Documentation (this feature)

```text
specs/001-parser-images-comments/
├── plan.md              # This file (/speckit-plan output)
├── research.md          # Phase 0 technical decisions
├── data-model.md        # Phase 1 schema, constraints, and state transitions
├── quickstart.md        # Phase 1 validation and smoke-test guide
├── contracts/
│   └── api-contracts.md # Phase 1 REST API and upcoming UI contracts
└── tasks.md             # Phase 2 output (/speckit-tasks - not created here)
```

### Source Code (repository root)

```text
docker-compose.yml                              # Add shared media-data volume mounted to api & worker

backend/
├── alembic/versions/
│   └── 0016_parser_images_and_comments.py      # New tables + feed_items refresh columns
├── app/
│   ├── main.py                                 # Mount public media_router (/media/{storage_key})
│   ├── core/config.py                          # MEDIA_STORAGE_DIR, MEDIA_PUBLIC_BASE_URL, limits, YOUTUBE_API_KEY
│   ├── storage/                                # NEW: provider-neutral managed media storage
│   │   ├── __init__.py
│   │   ├── base.py                             # MediaStorage protocol + magic-byte validator
│   │   └── local.py                            # LocalMediaStorage implementation
│   ├── models/
│   │   ├── feed_item.py                        # Add comment_refresh_stage, last_comments_synced_at
│   │   ├── feed_item_image.py                  # NEW: FeedItemImage ORM model
│   │   ├── source_comment.py                   # NEW: SourceComment ORM model
│   │   └── community_opinion.py                # NEW: CommunityOpinionSummary ORM model
│   ├── connectors/
│   │   ├── telegram/                           # Photo download + linked discussion replies
│   │   ├── reddit/                             # Image URL extraction + Arctic Shift comments
│   │   ├── habr/                               # Article image extraction + kek/v2 comments
│   │   └── youtube/                            # Thumbnail download + optional Data API v3 comments
│   ├── services/
│   │   ├── media.py                            # NEW: image download, dedup, storage persistence
│   │   ├── comments.py                         # NEW: bounded selection, noise filter, upsert, staged refresh
│   │   ├── community_opinion.py                # NEW: threshold/fingerprint gate + LLM orchestration
│   │   ├── source_sync.py                      # Wire initial image & comment collection into sync
│   │   └── feed.py                             # Hydrate preview_image, images, community_opinion, comments
│   ├── ai/
│   │   ├── base.py                             # Add summarize_community_opinion + fingerprint to LLMAdapter
│   │   ├── dto.py                              # Add CommunityOpinionInput, CommunityOpinionResult
│   │   ├── analysis_policy.toml                # Add [community_opinion] Russian prompt
│   │   ├── openrouter.py                       # Implement summarize_community_opinion
│   │   └── openai_responses.py                 # Implement summarize_community_opinion
│   ├── pipeline/
│   │   └── analysis.py                         # Trigger Community Opinion generation after item/cluster analysis
│   ├── workers/
│   │   ├── celery_app.py                       # Register periodic comments.refresh_staged beat task
│   │   └── tasks.py                            # Implement comments.refresh_staged task
│   ├── schemas/
│   │   └── feed.py                             # Add FeedItemImageSchema, CommunityOpinionSchema, SourceCommentSchema
│   └── api/
│       └── media.py                            # NEW: public GET /media/{storage_key} endpoint
└── tests/
    ├── unit/
    │   ├── test_media_storage.py
    │   ├── test_comment_selection.py
    │   └── test_community_opinion.py
    └── integration/
        └── test_feed_images_comments.py
```

**Structure Decision**: Keep all new code strictly within existing `backend/app/*` module boundaries plus one minimal `backend/app/storage/` package for the provider-neutral `MediaStorage` abstraction. `frontend/` remains untouched until the Next.js module is initialized.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Constitution Principle III: Public unauthenticated `GET /media/{storage_key}` endpoint | Feed cards and expanded views need direct `<img>` rendering and HTTP caching for shared public news images without breaking browser media loading | Authenticated media proxy would break standard `<img src>` tags/caching and adds auth overhead to non-personal public news images; unguessable UUIDv4 keys prevent enumeration |
