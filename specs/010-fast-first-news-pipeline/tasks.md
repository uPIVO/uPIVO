---

description: "Dependency-ordered implementation tasks for feature 010-fast-first-news-pipeline"
---

# Tasks: Fast First Processed News Card (< 10 Seconds)

**Input**: Design documents from `/specs/010-fast-first-news-pipeline/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/sse-events.md](./contracts/sse-events.md), [contracts/api-extensions.md](./contracts/api-extensions.md), [quickstart.md](./quickstart.md)

**Tests**: Explicitly included — unit, contract, integration, and negative invariant tests for concurrency, auth, late-attach clustering, quota allocation, summary guardrails, background enrichment isolation, and `006`/`008`/`009` regressions.

**Organization**: Tasks are grouped by user story (`US1`–`US4`) with explicit non-overlapping file boundaries for parallelizable `[P]` batches. Zero database migrations are required.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`, `[US2]`, `[US3]`, `[US4]`) — omitted in Setup, Foundational, and Polish phases
- All file paths are repository-relative under `/Users/denis/workspace/uPIVO/.worktrees/010-fast-first-news-pipeline`

---

## Phase 1: Setup & Configuration

**Purpose**: Shared configuration, DB pool sizing, SSE proxy flushing, and additive API schema types (zero new dependencies, zero DB migrations).

- [ ] T001 [P] Add fast-pipeline settings (`llm_reasoning_enabled=False`, `summary_feed_lead_max_chars=350`, `personal_relevance_timeout_seconds=10.0`, `enrichment_status_ttl_seconds=600`, `db_pool_size=10`, `db_max_overflow=20`) in `backend/app/core/config.py` per `contracts/api-extensions.md` §2
- [ ] T002 [P] Wire configurable `pool_size` and `max_overflow` from `Settings` into `get_engine()` in `backend/app/db/session.py`
- [ ] T003 [P] Configure `flush_interval -1` for SSE routes (`/api/feed/stream`, `/api/feed/*/events`) in `deploy/Caddyfile` per `contracts/sse-events.md` §1
- [ ] T004 [P] Add `FeedItemEnrichmentStatus` schema (`media`, `opinion` per `data-model.md` §2.1 `EnrichmentStatus.media` and `EnrichmentStatus.opinion`) and optional `enrichment` field defaulting to `idle` on `FeedItemDetail` in `backend/app/schemas/feed.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core async Redis Pub/Sub & ephemeral enrichment state, persistent Jev HTTP clients, and late-attach clustering preservation.

**⚠️ CRITICAL**: Must complete before streaming pipeline (`US1`), SSE delivery (`US2`), and background enrichment (`US3`) begin. All 4 tasks touch disjoint files and can execute in parallel.

- [ ] T005 [P] Add `redis.asyncio` client factory, Pub/Sub publish/subscribe helpers for `upivo:events:user:{user_id}` and `upivo:events:item:{kind}:{unit_id}` (`data-model.md` §2.2), and `upivo:enrichment:{kind}:{unit_id}` TTL (`600 s`) read/write helpers with safe `idle` fallback on Redis error (`data-model.md` §2.1 `EnrichmentStatus.media`, `EnrichmentStatus.opinion`) in `backend/app/core/redis.py`
- [ ] T006 [P] Add context-managed persistent `httpx.AsyncClient` lifecycle (`__aenter__`/`__aexit__`/shared client pool) to `JevImportanceAdapter` and `JevRelevanceAdapter` in `backend/app/ai/jev.py`
- [ ] T007 [P] Implement late-attach clustering preservation in `backend/app/clustering/persist.py`: when attaching a late `FeedItem` to an existing `ContentCluster` with non-null `ContentCluster.summary` (`data-model.md` §1.2), insert `ClusterItem` with `ClusterItem.is_primary=False` without calling `invalidate_target` or changing `title`/`summary`/`importance_score`; when merging a late `FeedItem` with an already-`PROCESSED` standalone `FeedItem`, promote the standalone item as `ClusterItem.is_primary=True`, copy `title`/`summary`/`importance_score`/`ai_metadata` to `ContentCluster`, atomically migrate `UserItemScore.feed_item_id` → `UserItemScore.cluster_id` (`data-model.md` §1.2), and mark the late item `PROCESSED` without redundant AI
- [ ] T008 [P] Write unit and DB integration negative tests for late-attach clustering preservation (existing summarized cluster preserves summary/scores; already-`PROCESSED` standalone item promoted to cluster preserves summary and migrates `UserItemScore` with zero AI invalidation; unprocessed pair still creates normal un-summarized cluster) in `backend/tests/test_clustering_late_attach.py`

**Checkpoint**: Foundation ready — `US1`, `US4` (AI adapter/prompt), and frontend `US2` prep can proceed in parallel.

---

## Phase 3: User Story 1 - Fast First Processed News Card (< 10 Seconds) (Priority: P1) 🎯 MVP

**Goal**: Deliver the first fully processed card (title, `feed_lead`, full breakdown, general importance, and personal relevance when interests exist) in `< 10 s` across `006`, `008`, and `009` personal runs via parallel text-only source fetch, fair per-source quota allocation, and per-item streaming AI execution.

**Independent Test**: Run a personal pipeline with fast + slow/failing sources and verify the first fully processed card commits and emits `card_ready` without waiting for slow sources, media, comments, or remaining items, with `first_card_ready_ms` logged and zero raw cards leaking mid-run.

### Tests for User Story 1 ⚠️

> **NOTE**: Write these tests FIRST and verify they FAIL before implementation.

- [ ] T009 [P] [US1] Write unit tests for `SourceQuotaAllocator` (`data-model.md` §3.1 `SourceQuotaAllocator.base_quota`, `SourceQuotaAllocator.shared_overflow_pool`) covering `floor(ai_limit / N)` reservation, unused-slot redistribution on empty or failed sources, and hard `ai_limit` cap enforcement in `backend/tests/test_source_quota_allocator.py`
- [ ] T010 [P] [US1] Write integration and negative tests for the streaming personal pipeline in `backend/tests/test_streaming_personal_run.py`: parallel text-only fetch with slow/failing source non-blocking fast source; sync connectors offloaded so `run_with_lock_watchdog` stays responsive; `FeedItem.processing_status = PROCESSING` (`data-model.md` §1.1) prevents raw/un-scored cards from appearing in `GET /api/feed` mid-run; parallel `importance` + `personal_relevance` with `personal_relevance_timeout_seconds` graceful degradation (`completed_with_warnings`, card still published); `PostgresAdvisoryLock` contention & `generation`/status stale-run guards; and `first_card_ready_ms` timing log emission

### Implementation for User Story 1

- [ ] T011 [P] [US1] Add modular `include_media_and_comments: bool = True` parameter to `sync_source`, offload synchronous `YouTubeConnector.fetch` and `sync_reddit` via `asyncio.to_thread`, and add `sync_sources_parallel_text_only` yielding per-source completion results (each using its own short-lived DB session) in `backend/app/services/source_sync.py` (keep diff localized for clean merge with sibling branch `6e513bd`)
- [ ] T012 [P] [US1] Add incremental `normalize_and_cluster_source_batch` helper in `backend/app/pipeline/run.py` scoped to newly collected items for a single source, transitioning quota-selected units to `FeedItem.processing_status = PROCESSING` (`data-model.md` §1.1) while leaving overflow items `PENDING`
- [ ] T013 [US1] Add `analyze_single_unit_streaming` in `backend/app/pipeline/analysis.py` reusing shared persistent AI adapters, executing `summary` outside DB transactions, then executing `importance` and optional `personal_relevance` (bounded by `personal_relevance_timeout_seconds` with graceful degradation) in parallel via `asyncio.gather`, and committing `summary`, `importance_score`, `ai_metadata`, `FeedItem.processing_status = PROCESSED` (`data-model.md` §1.1), and `UserItemScore` in a single short transaction
- [ ] T014 [US1] Implement `SourceQuotaAllocator` (`data-model.md` §3.1) and refactor `run_personal_pipeline` in `backend/app/pipeline/personal_run.py` into the per-item streaming orchestrator (parallel text-only fetch → serialized per-run `normalize_cluster_lock` → quota-gated `asyncio.Queue` → `enrichment_concurrency` async workers → immediate `PROCESSED` commit + incremental `UserInitialRun`/`UserManualRun` heartbeat preserving `UserInitialRun.generation` and `UserManualRun.status` guards per `data-model.md` §1.3 + Redis `card_ready`/`run_status` publish + `first_card_ready_ms` log extending `629e681` format, detaching synchronous Community Opinion wait from run finalization)

**Checkpoint**: User Story 1 streaming backend pipeline works end-to-end and passes `test_source_quota_allocator.py` and `test_streaming_personal_run.py`.

---

## Phase 4: User Story 2 - Incremental Feed Updates and Live Progress Visibility (Priority: P1)

**Goal**: Stream ready cards and run progress incrementally to `/feed` via FastAPI native SSE + Redis Pub/Sub (with automatic polling fallback), auto-inserting when empty or at top (`scrollY <= 120`) and queuing behind `«Показать новые (N)»` when scrolled down without jumping scroll position or breaking search/filters.

**Independent Test**: Open `/feed` during an active run, verify SSE delivers `card_ready` and `run_status` with fail-closed auth, verify top auto-insert vs scrolled `«Показать новые (N)»` buffering, verify search/filter preservation, and verify automatic polling fallback when SSE disconnects.

### Tests for User Story 2 ⚠️

- [ ] T015 [P] [US2] Write backend SSE contract and negative tests in `backend/tests/test_feed_sse.py`: fail-closed `401` on missing/invalid/expired `upivo_session` cookie (no fallback to `Authorization: Bearer` when cookie is present), `404` on unsubscribed/invisible item in `GET /api/feed/{item_id}/events`, `503` on Redis Pub/Sub outage, `card_ready`/`run_status`/`item_enriched` JSON payload schemas (`contracts/sse-events.md`), `Cache-Control`/`X-Accel-Buffering` headers, and clean Redis unsubscribe on client disconnect
- [ ] T022 [P] [US2] Write frontend Vitest tests in `frontend/src/pages/FeedPage/__tests__/FeedPage.streaming.test.tsx`: SSE `card_ready` replaces `<FeedSkeleton />` and auto-inserts at `scrollY <= 120`; queues behind `«Показать новые (N)»` without scroll jump at `scrollY > 120` and merges on tap; preserves active search query and filters; falls back to visibility-aware polling on `EventSource` error; closes stream and stops tracking on terminal `run_status`

### Backend SSE Implementation for User Story 2

- [ ] T016 [US2] Add `serialize_feed_card_for_user` helper (for `card_ready` SSE payloads) and hydrate `FeedItemDetail.enrichment` from Redis (`data-model.md` §2.1, defaulting to `idle` on missing key/Redis error) in `backend/app/services/feed.py`
- [ ] T017 [US2] Implement `GET /api/feed/stream` and `GET /api/feed/{item_id}/events` using FastAPI `0.142.2` native `EventSourceResponse` + `redis.asyncio` Pub/Sub in `backend/app/api/feed.py` per `contracts/sse-events.md` (fail-closed `get_current_user`, `feed_item_visible(user.id)` check on item stream, `: ping` every `15 s`, `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`, `503` on Redis outage, `finally:` unsubscribe cleanup)

### Frontend Incremental Feed Implementation for User Story 2 *(parallelizable with Backend SSE)*

- [ ] T018 [P] [US2] Add `FeedItemEnrichmentStatus` on `FeedItemDetail` in `frontend/src/types/api.ts` and add `subscribeFeedStream` / `subscribeItemEnrichment` `EventSource(url, { withCredentials: true })` helpers with typed event payloads in `frontend/src/api/feedApi.ts` per `contracts/sse-events.md`
- [ ] T019 [P] [US2] Raise `MAX_SUMMARY_LENGTH` safety fallback from `250` to `360` in `frontend/src/components/FeedCard/FeedCard.tsx` so valid `260–350`-character `feed_lead`s (`data-model.md` §4) are not truncated mid-sentence
- [ ] T020 [US2] Add `FeedState.pendingNewItems`, `FeedState.streamStatus`, and `FeedState.enrichmentByItemId` (`data-model.md` §3.2) plus reducers (`mergeCardReady`, `queuePendingCard`, `flushPendingNewItems`, `setStreamStatus`, `setItemEnrichmentStatus`) in `frontend/src/store/feedSlice.ts`
- [ ] T021 [US2] Integrate SSE subscription (`subscribeFeedStream`) during active `initialRun`/`manualRun` in `frontend/src/pages/FeedPage/FeedPage.tsx`: auto-insert `card_ready` at top/empty (`scrollY <= 120`), buffer behind accessible `«Показать новые (N)»` button (`≥ 44×44px`, `prefers-reduced-motion` aware, zero horizontal overflow at `320px`) when scrolled down, trigger debounced silent refresh when search/filters are active, fall back to visibility-aware `3000 ms` polling on SSE error with bounded reconnect backoff, and close stream cleanly on terminal `run_status`

**Checkpoint**: User Stories 1 and 2 deliver end-to-end `< 10 s` streaming cards into `/feed` with incremental UI updates and polling fallback.

---

## Phase 5: User Story 3 - Background Enrichment of Images, Comments, and Community Opinion (Priority: P2)

**Goal**: Execute image downloads, comment collection, and Community Opinion (`«Мнение общества»`) strictly off the critical path in Celery, surfacing subtle pending indicators and automatic hydration on opened `BreakdownPage` (`/item/:id`) with complete failure isolation.

**Independent Test**: Open a newly published card at `0` images / pending Community Opinion, confirm clean rendering + subtle loading indicator, wait for background enrichment to finish and confirm automatic image + Community Opinion hydration without manual refresh, and inject an enrichment failure to confirm graceful indicator cleanup without reverting the completed feed run.

### Tests for User Story 3 ⚠️

- [ ] T023 [P] [US3] Write backend integration and negative tests for `enrichment.enrich_content_unit` in `backend/tests/test_background_enrichment.py`: downloads images, fetches comments, updates `FeedItem.last_comments_synced_at` (`data-model.md` §1.1), generates Community Opinion, updates Redis `EnrichmentStatus.media`/`EnrichmentStatus.opinion` (`data-model.md` §2.1) and publishes `item_enriched`; `< 3` meaningful comments sets `opinion="not_applicable"`; external failure sets `"failed"`, logs diagnostics, publishes `item_enriched`, and NEVER mutates `FeedItem.processing_status` or reverts `UserInitialRun`/`UserManualRun`
- [ ] T028 [P] [US3] Write frontend Vitest tests in `frontend/src/pages/BreakdownPage/__tests__/BreakdownPage.enrichment.test.tsx`: renders cleanly at 0 images with subtle pending indicator when `enrichment.media === 'pending'` or `opinion === 'pending'`; automatically hydrates images and Community Opinion on `item_enriched` without `<DetailSkeleton />` flash; falls back to bounded `2500 ms` (`60 s` max) polling on SSE error; clears indicator gracefully on `failed` / `not_applicable`

### Backend Background Enrichment Implementation for User Story 3

- [ ] T024 [P] [US3] Offload synchronous `download_image_bytes` off the event loop (via `asyncio.to_thread` or async helper) in `backend/app/services/media.py`
- [ ] T025 [US3] Add `enrich_feed_item_media_and_comments` helper in `backend/app/services/source_sync.py` reusing existing media ingestion and bounded comment fetching (offloading sync YouTube/Reddit comment fetches via `asyncio.to_thread` and updating `FeedItem.last_comments_synced_at` per `data-model.md` §1.1)
- [ ] T026 [US3] Add `enrichment.enrich_content_unit` Celery task (max 2 retries, media → comments → Community Opinion, Redis `EnrichmentStatus` updates + `item_enriched` Pub/Sub publish, full failure isolation per `contracts/api-extensions.md` §3) in `backend/app/workers/tasks.py` and dispatch it per ready card (setting Redis `pending` before dispatch and logging `background_enrichment_dispatched`) in `backend/app/pipeline/personal_run.py`

### Frontend Breakdown Auto-Hydration Implementation for User Story 3

- [ ] T027 [US3] Update `frontend/src/pages/BreakdownPage/BreakdownPage.tsx` to render a subtle pending/loading indicator while `enrichment.media === 'pending'` or `enrichment.opinion === 'pending'` (preserving 0-image clean layout and existing `«Мнение сообщества»` heading), subscribe to `GET /api/feed/{item_id}/events` with bounded `2500 ms` (`60 s` max) polling fallback, silently re-fetch `GET /api/feed/{item_id}` on `item_enriched` completion without skeleton flash or scroll reset, and gracefully clear the indicator on `failed` / `not_applicable`

**Checkpoint**: Background enrichment operates completely off the critical path and auto-hydrates opened breakdown views.

---

## Phase 6: User Story 4 - Summary Quality Guardrails & `006`/`008`/`009` Regression Preservation (Priority: P2)

**Goal**: Disable hidden reasoning on the existing OpenRouter DeepSeek preset via configuration while tightening summary prompt quality (zero promo-code leaks, concise `feed_lead` with bounded overflow guard) and verifying zero regressions across `006`, `008`, and `009`.

**Independent Test**: Verify `OpenRouterAdapter` sends `reasoning: {"enabled": false}`, reuses persistent `httpx.AsyncClient`, enforces the `350`-char `feed_lead` ceiling with at most 1 cache-preserving follow-up turn, blocks promo-code leaks under `content-summary-v6`, and passes all `006`/`008`/`009` invariant tests.

### Tests for User Story 4 ⚠️

- [ ] T029 [P] [US4] Write unit and negative tests for `OpenRouterAdapter` in `backend/tests/test_openrouter_fast_summary.py`: includes `"reasoning": {"enabled": false}` when `llm_reasoning_enabled=False` and omits when `True`; reuses shared `httpx.AsyncClient` across calls; validates all 3 required fields (`title`, `feed_lead`, `deep_breakdown`); triggers at most 1 cache-preserving follow-up shortening turn (identical `[system, user]` prefix) ONLY when `len(feed_lead) > 350` (`data-model.md` §4); handles DeepSeek space-only invalid JSON gotcha and gracefully accepts best valid JSON if follow-up fails without mid-sentence hard truncation
- [ ] T030 [P] [US4] Write regression test suite in `backend/tests/test_personal_run_regressions.py` verifying all `006`/`008`/`009` invariants under the streaming pipeline: one-time onboarding guard, guest workspace isolation & Demo Mode (`0` backend calls), 15-min manual cooldown & 10/day UTC quota, shared catalog reuse with `0` redundant paid AI calls, strictly read-only `GET /api/feed*`, disabled-by-default `SCHEDULED_PIPELINE_ENABLED`, and partial/all-source failure Russian states

### Implementation for User Story 4

- [ ] T031 [P] [US4] Update `[summary]` in `backend/app/ai/analysis_policy.toml` to `prompt_version = "content-summary-v6"`: tighten instructions against promo codes/sponsor inserts, preserve secondary storylines and clean `**bold**`/`code` formatting, and target `1–2` sentences (`220–260` chars, `350`-char ceiling per `data-model.md` §4)
- [ ] T032 [US4] Update `backend/app/ai/openrouter.py` and `backend/app/ai/factory.py` to wire `llm_reasoning_enabled`, `summary_feed_lead_max_chars` (`data-model.md` §4), context-managed persistent `httpx.AsyncClient` reuse, and bounded max-1 cache-preserving follow-up shortening turn per `contracts/api-extensions.md` §2

**Checkpoint**: Fast non-reasoning single-call summarization and all `006`/`008`/`009` quality and security guardrails are verified.

---

## Phase 7: Polish, Verification & End-to-End Timing Validation

**Purpose**: Full automated verification gates, schema-clean check, and live `< 10 s` first-card SLA benchmark.

- [ ] T033 [P] Run backend verification gates: `cd backend && uv run alembic check && uv run ruff check . && uv run pytest`
- [ ] T034 [P] Run frontend verification gates: `cd frontend && npm run lint && npm run typecheck && npm run test`
- [ ] T035 Execute end-to-end validation per `specs/010-fast-first-news-pipeline/quickstart.md` (Scenarios A–C) reusing `629e681` stage timing logs + `first_card_ready_ms` to verify `< 10 s` first fully processed card, `0 ms` critical-path media/comments, automatic `/item/:id` background enrichment hydration, and zero promo-code leaks / valid `feed_lead` lengths

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup — `T001`–`T004`)**: No dependencies — all 4 tasks run in parallel.
- **Phase 2 (Foundational — `T005`–`T008`)**: Depends on `T001` (`config.py`) — all 4 tasks run in parallel.
- **Phase 6 AI Adapter/Prompt (`T029`, `T031`, `T032`)**: Depends only on `T001` (`config.py`) — can execute in parallel with Phase 2/3 so `US1` immediately benefits from fast non-reasoning summaries!
- **Phase 3 (`US1` — `T009`–`T014`)**: Depends on Phase 2 (`T005`–`T007`). `T009`, `T010`, `T011`, `T012` run in parallel → `T013` → `T014`.
- **Phase 4 (`US2` — `T015`–`T022`)**:
  - Backend SSE (`T015`–`T017`) depends on `T004`, `T005`.
  - Frontend `/feed` (`T018`–`T022`) depends only on frozen `contracts/sse-events.md` — **100% parallelizable with Backend `US1`/`US2`**.
- **Phase 5 (`US3` — `T023`–`T028`)**:
  - Backend enrichment (`T023`–`T026`) depends on `T005`, `T011`, `T014`.
  - Frontend `BreakdownPage` (`T027`–`T028`) depends on `T018`, `T020` — **parallelizable with Backend `US3`**.
- **Phase 6 Regressions (`T030`)**: Depends on `T014`, `T017`, `T026`, `T032`.
- **Phase 7 (Polish & Benchmark — `T033`–`T035`)**: Depends on all prior phases; `T033` and `T034` run in parallel before `T035`.

### Suggested Execution Batches (Non-Overlapping File Boundaries)

| Batch | Tasks | Scope & File Boundaries | Parallelism | Primary Check |
|---|---|---|---|---|
| **B1** | `T001`–`T008` | Config, DB pool, Caddyfile, Feed schema, Redis Pub/Sub, Jev client reuse, Late-attach clustering + tests | Parallel (`[P]`) | `uv run ruff check . && uv run pytest tests/test_clustering_late_attach.py` |
| **B2** | `T029`, `T031`, `T032` | `analysis_policy.toml` (`v6`), `openrouter.py`, `factory.py` + fast-summary unit tests | Parallel with B3 | `uv run pytest tests/test_openrouter_fast_summary.py` |
| **B3** | `T009`–`T014` | `source_sync.py` (text-only parallel), `pipeline/run.py`, `analysis.py`, `personal_run.py` + quota/streaming tests | After B1 (parallel with B2 & B4-FE) | `uv run pytest tests/test_source_quota_allocator.py tests/test_streaming_personal_run.py` |
| **B4-BE** | `T015`–`T017` | `services/feed.py`, `api/feed.py` (SSE endpoints) + SSE auth/contract tests | After B1 (parallel with B3 & B4-FE) | `uv run pytest tests/test_feed_sse.py` |
| **B4-FE** | `T018`–`T022` | `frontend/src/{types/api,api/feedApi,components/FeedCard,store/feedSlice,pages/FeedPage}` + streaming Vitest | Parallel with B3 & B4-BE | `cd frontend && npm run typecheck && npm run test` |
| **B5-BE** | `T023`–`T026` | `services/media.py`, `services/source_sync.py` (enrichment), `workers/tasks.py`, `personal_run.py` dispatch + tests | After B3 | `uv run pytest tests/test_background_enrichment.py` |
| **B5-FE** | `T027`–`T028` | `frontend/src/pages/BreakdownPage/` + enrichment Vitest | After B4-FE (parallel with B5-BE) | `cd frontend && npm run test -- BreakdownPage` |
| **B6** | `T030`, `T033`–`T035` | `006`/`008`/`009` regressions, full backend + frontend gates, live `< 10 s` timing benchmark | Sequential after B2–B5 | `alembic check`, `ruff`, `pytest`, `lint`, `typecheck`, `vitest`, `first_card_ready_ms < 10000` |

---

## Implementation Strategy

### MVP First (`B1` + `B2` + `B3` + `B4`)
1. Complete `B1` (Setup + Foundational) and `B2` (Fast non-reasoning OpenRouter summary + `v6` prompt).
2. Complete `B3` (`US1` streaming pipeline) and `B4` (`US2` SSE + incremental `/feed` UI) in parallel.
3. **STOP and VALIDATE**: Confirm `< 10 s` first fully processed card in `/feed` with auto-insert / `«Показать новые (N)»`.

### Full Delivery (`B5` + `B6`)
4. Complete `B5` (`US3` Celery background enrichment + `BreakdownPage` auto-hydration) with backend and frontend in parallel.
5. Complete `B6` (`US4` regressions + full verification + live timing benchmark).
