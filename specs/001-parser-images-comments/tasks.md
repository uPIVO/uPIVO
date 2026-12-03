---

description: "Task list for Parser Images and Community Opinion Summaries"
---

# Tasks: Parser Images and Community Opinion Summaries

**Input**: Design documents from `/specs/001-parser-images-comments/`
**Prerequisites**: `plan.md` (required), `spec.md` (required for user stories), `research.md`, `data-model.md`, `contracts/api-contracts.md`, `quickstart.md`

**Tests**: Unit and integration tests are included per Constitution Principle V (`plan.md` and `quickstart.md`).

**Organization**: Tasks are grouped by user story to enable independent implementation and testing of each story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (`US1`, `US2`, `US3`)
- Include exact file paths in descriptions

## Path Conventions

- **Repository root**: `docker-compose.yml`, `.env.example`
- **Backend**: `backend/app/`, `backend/alembic/versions/`, `backend/tests/`
- **Frontend**: `frontend/` (placeholder only; backend REST API contracts only in v1)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Shared media volume and configuration plumbing

- [X] T001 Add shared `media-data` Docker volume mounted at `/var/lib/upivo/media` for `api` and `worker` services in `docker-compose.yml`
- [X] T002 [P] Add `pillow` dependency to `backend/pyproject.toml` (`uv lock`) and add `MEDIA_STORAGE_DIR`, `MEDIA_PUBLIC_BASE_URL`, `MEDIA_MAX_BYTES`, `MEDIA_MAX_IMAGES_PER_ITEM`, `COMMUNITY_OPINION_MIN_COMMENTS`, and optional `YOUTUBE_API_KEY` settings in `backend/app/core/config.py` and `.env.example`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared global content database schema, ORM models, and migration verification that MUST complete before any user story work begins

**⚠️ CRITICAL**: No user story work can begin until this phase is complete

- [X] T003 Create forward Alembic migration `0016_parser_images_and_comments.py` in `backend/alembic/versions/0016_parser_images_and_comments.py` adding `FeedItem.comment_refresh_stage`, `FeedItem.last_comments_synced_at`, partial index `ix_feed_items_comment_refresh_pending`, and tables `feed_item_images`, `source_comments`, and `community_opinion_summaries` (with all unique/check constraints and indexes) per `specs/001-parser-images-comments/data-model.md`
- [X] T004 [P] Add `FeedItem.comment_refresh_stage` and `FeedItem.last_comments_synced_at` columns and ORM relationships in `backend/app/models/feed_item.py` per `specs/001-parser-images-comments/data-model.md`
- [X] T005 [P] Create `FeedItemImage` ORM model in `backend/app/models/feed_item_image.py` defining `FeedItemImage.id`, `FeedItemImage.feed_item_id`, `FeedItemImage.storage_key`, `FeedItemImage.mime_type`, `FeedItemImage.size_bytes`, `FeedItemImage.width`, `FeedItemImage.height`, `FeedItemImage.position`, `FeedItemImage.is_primary`, `FeedItemImage.source_url`, `FeedItemImage.sha256`, and `FeedItemImage.created_at` per `specs/001-parser-images-comments/data-model.md`
- [X] T006 [P] Create `SourceComment` ORM model in `backend/app/models/source_comment.py` defining `SourceComment.id`, `SourceComment.feed_item_id`, `SourceComment.external_id`, `SourceComment.parent_external_id`, `SourceComment.reply_depth`, `SourceComment.author_label`, `SourceComment.body_text`, `SourceComment.score`, `SourceComment.selection_bucket`, `SourceComment.published_at`, and `SourceComment.collected_at` per `specs/001-parser-images-comments/data-model.md`
- [X] T007 [P] Create `CommunityOpinionSummary` ORM model in `backend/app/models/community_opinion.py` defining `CommunityOpinionSummary.id`, `CommunityOpinionSummary.target_kind`, `CommunityOpinionSummary.feed_item_id`, `CommunityOpinionSummary.cluster_id`, `CommunityOpinionSummary.summary_text`, `CommunityOpinionSummary.comment_count`, `CommunityOpinionSummary.input_fingerprint`, `CommunityOpinionSummary.model_name`, `CommunityOpinionSummary.generated_at`, `CommunityOpinionSummary.updated_at`, and `ck_community_opinion_target` per `specs/001-parser-images-comments/data-model.md`
- [X] T008 Export new ORM models in `backend/app/models/__init__.py` and verify migration with `uv run alembic upgrade head` and `uv run alembic check` from `backend/` (depends on T003–T007)

**Checkpoint**: Foundation ready — user story implementation can now begin in parallel

---

## Phase 3: User Story 1 - Preview Image in Feed and Full Image Gallery When Expanded (Priority: P1) 🎯 MVP

**Goal**: Download, validate, and store images from the 4 active connectors into managed media storage, serve them via public unguessable UUID URLs, and return 1 `preview_image` in collapsed feed cards and all `images` in expanded item/cluster views.

**Independent Test**: Ingest a news item with multiple attached images, verify `GET /api/feed` returns a single `preview_image` under `/media/<uuid>.<ext>`, verify `GET /media/<uuid>.<ext>` serves the image without auth headers, and verify `GET /api/feed/{item_id}` returns all collected images even if original external URLs are unavailable.

### Implementation for User Story 1

- [X] T009 [P] [US1] Define provider-neutral `MediaStorage` protocol and streaming magic-byte validator enforcing `FeedItemImage.mime_type` and `FeedItemImage.size_bytes` per `specs/001-parser-images-comments/data-model.md` in `backend/app/storage/base.py` and `backend/app/storage/__init__.py`
- [X] T010 [US1] Implement `LocalMediaStorage` (UUIDv4 key generation for `FeedItemImage.storage_key` per `specs/001-parser-images-comments/data-model.md`, safe path resolution, write/read) in `backend/app/storage/local.py` (depends on T009)
- [X] T011 [US1] Implement image download, SHA-256 deduplication (`FeedItemImage.sha256`), 10-image cap (`FeedItemImage.position`), primary flag assignment (`FeedItemImage.is_primary`), Pillow dimension extraction (`FeedItemImage.width`, `FeedItemImage.height`), and `FeedItemImage` persistence (`FeedItemImage.source_url` per `specs/001-parser-images-comments/data-model.md`) in `backend/app/services/media.py` (depends on T010)
- [X] T012 [P] [US1] Add `MessageMediaPhoto` extraction (single posts and `grouped_id` albums, ignoring non-image media) to Telegram connector in `backend/app/connectors/telegram/`
- [X] T013 [P] [US1] Add image URL extraction (`url`, `media_metadata`/`gallery_data`, `preview.images[0].source.url`) to Reddit connector in `backend/app/connectors/reddit/`
- [X] T014 [P] [US1] Add article image extraction (`leadData.imageUrl` and `<img src>` from `textHtml` before `clean_html`) to Habr connector in `backend/app/connectors/habr/`
- [X] T015 [P] [US1] Add `thumbnail_url` image reference extraction to YouTube connector in `backend/app/connectors/youtube/`
- [X] T016 [US1] Wire initial image ingestion and persistence into `backend/app/services/source_sync.py` (depends on T011–T015)
- [X] T017 [P] [US1] Implement public `GET /media/{storage_key}` endpoint (regex `^[0-9a-f]{32}\.(jpg|png|webp)$`, immutable `Cache-Control`, `X-Content-Type-Options: nosniff`) in `backend/app/api/media.py` and mount it in `backend/app/main.py` per `specs/001-parser-images-comments/contracts/api-contracts.md`
- [X] T018 [P] [US1] Add `FeedItemImageSchema` and extend `FeedItemListItem` (`preview_image`) and `FeedItemDetail` (`images`) in `backend/app/schemas/feed.py` per `specs/001-parser-images-comments/contracts/api-contracts.md`
- [X] T019 [US1] Hydrate `preview_image` (single primary image for item/cluster) and `images` (all item images or SHA-256-deduplicated cluster gallery ordered primary-first per `specs/001-parser-images-comments/data-model.md`) in `backend/app/services/feed.py` (depends on T017, T018)
- [X] T020 [P] [US1] Add unit tests for `LocalMediaStorage`, magic-byte validation, 10 MB cap, 10-image cap, and SHA-256 deduplication in `backend/tests/unit/test_media_storage.py`

**Checkpoint**: User Story 1 is independently functional and testable (MVP)

---

## Phase 4: User Story 2 - Read "Community Opinion" Summary Beneath the News Summary (Priority: P1)

**Goal**: Collect bounded public comments across the 4 active connectors during initial sync and staged refreshes (~1h, ~6h, ~24h), synthesize shared Russian "Мнение общества" summaries for individual items and clusters via `LLMAdapter`, and expose `community_opinion` and persisted `comments` in `GET /api/feed/{item_id}`.

**Independent Test**: Ingest a news item and a multi-item cluster with `>= 3` substantive comments, run analysis, and verify `GET /api/feed/{item_id}` returns `community_opinion` and persisted `comments` without triggering external source fetches or duplicate LLM calls on repeated reads.

### Implementation for User Story 2

- [X] T021 [P] [US2] Add `CommunityOpinionInput` and `CommunityOpinionResult` DTOs in `backend/app/ai/dto.py`
- [X] T022 [P] [US2] Add `[community_opinion]` Russian prompt policy section in `backend/app/ai/analysis_policy.toml`
- [X] T023 [US2] Extend `LLMAdapter` with `summarize_community_opinion` and `community_opinion_fingerprint_for` in `backend/app/ai/base.py` (depends on T021)
- [X] T024 [P] [US2] Implement `summarize_community_opinion` in `backend/app/ai/openrouter.py` (depends on T022, T023)
- [X] T025 [P] [US2] Implement `summarize_community_opinion` in `backend/app/ai/openai_responses.py` (depends on T022, T023)
- [X] T026 [US2] Implement bounded comment selection (up to 50 `top` with `SourceComment.reply_depth` <= 2 + up to 15 `recent`, Telegram reaction-count backfill to 50), upsert on `(SourceComment.feed_item_id, SourceComment.external_id)` updating `SourceComment.score`, `SourceComment.selection_bucket`, and `SourceComment.collected_at`, and staged refresh helpers (`FeedItem.comment_refresh_stage`, `FeedItem.last_comments_synced_at`) per `specs/001-parser-images-comments/data-model.md` in `backend/app/services/comments.py`
- [X] T027 [P] [US2] Add linked discussion comment fetching (`replies.comments`, total reaction count as `SourceComment.score`, bounded window) to Telegram connector in `backend/app/connectors/telegram/`
- [X] T028 [P] [US2] Add Arctic Shift `/api/comments/search` comment fetching to Reddit connector in `backend/app/connectors/reddit/`
- [X] T029 [P] [US2] Add Habr `kek/v2/articles/{article_id}/comments` fetching and HTML stripping to Habr connector in `backend/app/connectors/habr/`
- [X] T030 [P] [US2] Add optional YouTube Data API v3 `commentThreads.list` fetching (when `YOUTUBE_API_KEY` is configured) to YouTube connector in `backend/app/connectors/youtube/`
- [X] T031 [US2] Wire initial comment collection into `backend/app/services/source_sync.py` (depends on T026–T030)
- [X] T032 [US2] Implement `CommunityOpinionService` with input fingerprinting (`CommunityOpinionSummary.input_fingerprint`), regeneration gate (`+5` comments or `+25%` growth; delete existing row if non-trivial comments drop below 3), item & cluster aggregation (`CommunityOpinionSummary.target_kind`, `CommunityOpinionSummary.feed_item_id`, `CommunityOpinionSummary.cluster_id`, `CommunityOpinionSummary.comment_count` per `specs/001-parser-images-comments/data-model.md`), and external LLM calls outside open DB transactions in `backend/app/services/community_opinion.py` (depends on T024, T025, T026)
- [X] T033 [US2] Trigger Community Opinion generation for items and clusters in `backend/app/pipeline/analysis.py` (depends on T032)
- [X] T034 [US2] Implement `comments.refresh_staged` Celery task (~1h, ~6h, ~24h stages, stop at `FeedItem.comment_refresh_stage == 3`) in `backend/app/workers/tasks.py` and register 15-minute Beat schedule in `backend/app/workers/celery_app.py` (depends on T026, T032)
- [X] T035 [P] [US2] Add `CommunityOpinionSchema` and `SourceCommentSchema` and extend `FeedItemDetail` (`community_opinion`, `comments`) in `backend/app/schemas/feed.py` per `specs/001-parser-images-comments/contracts/api-contracts.md`
- [X] T036 [US2] Hydrate `community_opinion` (item or cluster) and ordered persisted `comments` (`selection_bucket`, `score DESC NULLS LAST`, `published_at DESC NULLS LAST`) in `backend/app/services/feed.py` without external calls (depends on T035)
- [X] T037 [P] [US2] Add unit tests for bounded comment selection, Telegram reaction backfill, and upsert deduplication in `backend/tests/unit/test_comment_selection.py`
- [X] T038 [P] [US2] Add unit tests for Community Opinion fingerprinting, cluster aggregation, and `+5`/`+25%` regeneration gate in `backend/tests/unit/test_community_opinion.py`

**Checkpoint**: User Stories 1 and 2 are both independently functional and testable

---

## Phase 5: User Story 3 - Graceful Handling of Missing Media, Missing Comments, and Low-Signal Discussions (Priority: P2)

**Goal**: Ensure missing/failed media, storage errors, disabled/empty comments, and trivial noise comments degrade cleanly with zero broken placeholders and zero fabricated Community Opinion blocks.

**Independent Test**: Ingest items with (a) no images, (b) unreachable/oversized/unsupported images or storage `OSError`, (c) zero comments, and (d) only trivial noise comments; verify ingestion succeeds and `GET /api/feed` / `GET /api/feed/{item_id}` return `preview_image: null`, `images: []`, `community_opinion: null`, and clean `comments`.

### Implementation for User Story 3

- [X] T039 [P] [US3] Harden `backend/app/services/media.py` and `backend/app/storage/local.py` to catch download failures, unsupported formats, size overflows, and storage `OSError` (`ENOSPC`/unavailable), log structured warnings, and skip image storage without failing text or comment ingestion
- [X] T040 [P] [US3] Implement trivial-noise comment filtering (stripped text < 10 chars or emoji-only) and minimum threshold enforcement (`< 3` non-trivial comments skips generation and deletes any existing stale `CommunityOpinionSummary`) in `backend/app/services/comments.py` and `backend/app/services/community_opinion.py`
- [X] T041 [US3] Verify `backend/app/services/feed.py` returns `preview_image: null`, `images: []`, `community_opinion: null`, and `comments: []` cleanly when media or meaningful comments are absent, and verify `GET /media/{storage_key}` returns `404` without leaking internal paths in `backend/app/api/media.py`
- [X] T042 [P] [US3] Add graceful-failure, storage-`OSError`, and trivial-noise test cases to `backend/tests/unit/test_media_storage.py`, `backend/tests/unit/test_comment_selection.py`, and `backend/tests/unit/test_community_opinion.py`

**Checkpoint**: All user stories are independently functional with clean fallback behavior

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: End-to-end integration verification and quality gates

- [X] T043 [P] Add integration tests covering `GET /api/feed`, `GET /api/feed/{item_id}` (single item + cluster, with/without images and comments, zero external calls on read), and `GET /media/{storage_key}` in `backend/tests/integration/test_feed_images_comments.py`
- [X] T044 Run `uv run ruff check .`, `uv run pytest`, `uv run alembic upgrade head`, and `uv run alembic check` from `backend/` per `specs/001-parser-images-comments/quickstart.md`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — can start immediately
- **Foundational (Phase 2)**: Depends on Setup completion — BLOCKS all user stories
- **User Story 1 (Phase 3)** & **User Story 2 (Phase 4)**: Both P1; can start in parallel after Foundational (Phase 2) completes (note: `source_sync.py` and `feed.py` are touched by both, so coordinate or sequence T016/T031 and T019/T036)
- **User Story 3 (Phase 5)**: Depends on US1 and US2 core services (`media.py`, `comments.py`, `community_opinion.py`, `feed.py`)
- **Polish (Phase 6)**: Depends on all user stories being complete

### User Story Dependencies

- **User Story 1 (P1)**: Independent after Phase 2 — delivers managed media storage, 4-connector image extraction, `/media/{storage_key}`, and `preview_image`/`images` API fields
- **User Story 2 (P1)**: Independent after Phase 2 — delivers 4-connector comment collection, staged refreshes, Community Opinion AI summarization, and `community_opinion`/`comments` API fields
- **User Story 3 (P2)**: Hardens US1 and US2 fallback paths and adds noise filtering + graceful degradation tests

### Parallel Opportunities

- **Phase 2**: T004, T005, T006, T007 (all ORM models) can run in parallel alongside T003
- **Phase 3 (US1)**: T012, T013, T014, T015 (4 connector image extractors) can run in parallel; T017 (`api/media.py`) and T018 (`schemas/feed.py`) can run in parallel with connector work
- **Phase 4 (US2)**: T021 + T022, then T024 + T025 (AI adapters), and T027, T028, T029, T030 (4 connector comment fetchers) can run in parallel; T037 + T038 (unit tests) can run in parallel
- **Phase 5 (US3)**: T039, T040, T042 can run in parallel

---

## Parallel Example: User Story 1

```bash
# Launch all 4 connector image extractors in parallel:
Task: "T012 [P] [US1] Add MessageMediaPhoto extraction to Telegram connector in backend/app/connectors/telegram/"
Task: "T013 [P] [US1] Add image URL extraction to Reddit connector in backend/app/connectors/reddit/"
Task: "T014 [P] [US1] Add article image extraction to Habr connector in backend/app/connectors/habr/"
Task: "T015 [P] [US1] Add thumbnail_url image reference extraction to YouTube connector in backend/app/connectors/youtube/"
```

## Parallel Example: User Story 2

```bash
# Launch all 4 connector comment fetchers in parallel:
Task: "T027 [P] [US2] Add linked discussion comment fetching to Telegram connector in backend/app/connectors/telegram/"
Task: "T028 [P] [US2] Add Arctic Shift comment fetching to Reddit connector in backend/app/connectors/reddit/"
Task: "T029 [P] [US2] Add Habr kek/v2 comment fetching to Habr connector in backend/app/connectors/habr/"
Task: "T030 [P] [US2] Add optional YouTube Data API v3 comment fetching to YouTube connector in backend/app/connectors/youtube/"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1: Setup (`T001`–`T002`)
2. Complete Phase 2: Foundational (`T003`–`T008`)
3. Complete Phase 3: User Story 1 (`T009`–`T020`)
4. **STOP and VALIDATE**: Run `test_media_storage.py` and verify `preview_image` / `images` / `/media/{storage_key}`

### Incremental Delivery

1. Setup + Foundational → Schema and ORM models ready
2. Add User Story 1 → Managed image ingestion and serving (MVP)
3. Add User Story 2 → Bounded comments, staged refreshes, and Community Opinion summaries
4. Add User Story 3 → Graceful degradation on missing/failed media and low-signal comments
5. Polish → Integration tests (`test_feed_images_comments.py`) + `ruff` / `pytest` / `alembic check`
