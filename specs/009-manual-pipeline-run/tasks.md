# Tasks: Manual Personal Feed Pipeline Run

**Input**: Design documents from `/specs/009-manual-pipeline-run/`
**Prerequisites**: [`plan.md`](./plan.md), [`spec.md`](./spec.md), [`research.md`](./research.md), [`data-model.md`](./data-model.md), [`contracts/api-contracts.md`](./contracts/api-contracts.md), [`quickstart.md`](./quickstart.md)

**Organization**: Tasks are grouped by phase and user story (`US1`–`US4`) with explicit `data-model.md` citations for every constrained field, dedicated negative/concurrency tests for critical invariants, and non-overlapping file boundaries for parallel execution batches.

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: Can run in parallel (different files, no dependency on incomplete tasks)
- **[Story]**: User story label (`[US1]`, `[US2]`, `[US3]`, `[US4]`) for story phases only

---

## Phase 1: Setup (Shared Configuration & Schemas)

**Purpose**: Environment-configurable defaults and strict request/response/error schemas shared across backend services, workers, and API routes.

- [x] T001 Add `manual_pipeline_run_*` settings (`cooldown_seconds=900`, `daily_limit=10`, `source_limit=5`, `ai_limit=15`, `lock_max_retries=5`, `lock_backoff_base_seconds=15`, `lock_backoff_max_seconds=120`, `queued_timeout_seconds=180`, `running_timeout_seconds=600`, `enrichment_concurrency=4`) in `backend/app/core/config.py`
- [x] T002 [P] Define `ManualRunStatus`, `ManualRunReasonCode`, `ManualRunBlockReason`, `ManualRunSummary` (omitting `UserManualRun.task_id` per `data-model.md`), `ManualRunStatusResponse` (`extra="forbid"`, UTC timestamps), structured `409`/`429` error payload schema, and canonical Russian message resolver per `contracts/api-contracts.md` and `data-model.md` (`UserManualRun.status`, `UserManualRun.reason_code`, `UserManualRun.sources_total`, `UserManualRun.sources_processed`, `UserManualRun.sources_failed`, `UserManualRun.items_collected`, `UserManualRun.items_analyzed`, `UserManualRun.items_reused`, `UserManualRun.scores_updated`, `UserManualRun.queued_at`, `UserManualRun.started_at`, `UserManualRun.completed_at`, `UserManualRun.updated_at`) in `backend/app/schemas/pipeline.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Database schema, forward migration, shared personal-pipeline runner extraction, and frontend API client foundation. MUST complete before user story implementation.

- [x] T003 Create `UserManualRun` SQLAlchemy model in `backend/app/models/user_manual_run.py` implementing all columns, check constraints, and indexes from `data-model.md` (`UserManualRun.id`, `UserManualRun.user_id`, `UserManualRun.status`, `UserManualRun.lock_retry_count`, `UserManualRun.sources_total`, `UserManualRun.sources_processed`, `UserManualRun.sources_failed`, `UserManualRun.items_collected`, `UserManualRun.items_analyzed`, `UserManualRun.items_reused`, `UserManualRun.scores_updated`, `UserManualRun.reason_code`, `UserManualRun.task_id`, `UserManualRun.queued_at`, `UserManualRun.started_at`, `UserManualRun.completed_at`, `UserManualRun.created_at`, `UserManualRun.updated_at`, including partial unique index `uq_user_manual_runs_one_active_per_user`) and export `UserManualRun` in `backend/app/models/__init__.py`
- [x] T004 Create Alembic migration `backend/alembic/versions/0020_user_manual_runs.py` (`down_revision = "0019_user_initial_runs"`) matching all `UserManualRun.*` column types, `ck_user_manual_runs_status`, `ck_user_manual_runs_counters_non_negative`, `uq_user_manual_runs_one_active_per_user`, `ix_user_manual_runs_user_created_at`, and `ix_user_manual_runs_status_updated_at` per `data-model.md`
- [x] T005 Extract shared user-scoped pipeline execution helper into `backend/app/pipeline/personal_run.py` from `backend/app/pipeline/onboarding_run.py` (preserving `PostgresAdvisoryLock (0x55504956, 84)` + `run_with_lock_watchdog`, short DB sessions outside HTTP/LLM calls, parameterized state callbacks and `empty_sources_status`, and extending `_run_personal_relevance` to return `(relevance_failed, scores_updated)` by counting `UserRelevanceOutcome.status is CURRENT and reused is False`), and refactor `backend/app/pipeline/onboarding_run.py` as a thin wrapper preserving its existing `run_onboarding_initial_run` signature and `OnboardingRunResult`
- [x] T006 [P] Update `frontend/src/api/client.ts` `ApiError` parsing to retain structured `409`/`429` manual-run error fields (`block_reason`, `active_run_source`, `cooldown_until`, `daily_runs_used`, `daily_runs_limit`, `daily_runs_remaining`, `daily_quota_resets_at`) alongside `detail`, `code`, and `retryAfterSeconds`
- [x] T007 [P] Create `frontend/src/api/manualRunApi.ts` exposing `fetchManualRunStatus(signal?)` (`GET /api/pipeline/manual-run`) and `triggerManualRun(signal?)` (`POST /api/pipeline/manual-run`) typed per `contracts/api-contracts.md`

**Checkpoint**: Migration head is `0020_user_manual_runs`, shared personal runner is extracted without regressing onboarding tests, and frontend API client is ready.

---

## Phase 3: User Story 1 — Manual Personal Feed Refresh Trigger (Priority: P1) 🎯 MVP Core

**Goal**: Authenticated users with at least one active source can trigger an asynchronous personal pipeline run scoped strictly to their active sources, reusing shared publications/base AI results and recomputing missing or stale personal relevance scores within the 15-unit cap, with periodic Beat monitoring remaining disabled.

**Independent Test**: Authenticated user calls `POST /api/pipeline/manual-run` -> `202 Accepted`, Celery executes strictly for that user's active sources, shared items/base AI are reused (`items_reused`), stale/missing personal relevance scores are recomputed (`scores_updated > 0`), and `build_beat_schedule()` remains `{}`.

- [x] T008 [US1] Implement `backend/app/services/manual_pipeline_run.py` with atomic trigger (`SELECT users.id ... FOR UPDATE`, precedence `active_run -> no_active_sources -> daily_limit -> cooldown`, `IntegrityError` recovery), read-only `user_initial_runs` overlap/cooldown/UTC-day quota calculation (never mutating `user_initial_runs` per `FR-008`), lazy staleness expiration (`stalled_timeout`), broker dispatch (`dispatch_failed` -> `failed` with `0s` cooldown and quota count), and run-guarded worker transition helpers (`claim_manual_run`, `touch_manual_run_heartbeat`, `record_manual_run_lock_retry`, `finalize_manual_run`) enforcing `data-model.md` (`UserManualRun.id`, `UserManualRun.user_id`, `UserManualRun.status`, `UserManualRun.lock_retry_count`, `UserManualRun.sources_total`, `UserManualRun.sources_processed`, `UserManualRun.sources_failed`, `UserManualRun.items_collected`, `UserManualRun.items_analyzed`, `UserManualRun.items_reused`, `UserManualRun.scores_updated`, `UserManualRun.reason_code`, `UserManualRun.task_id`, `UserManualRun.queued_at`, `UserManualRun.started_at`, `UserManualRun.completed_at`, `UserManualRun.created_at`, `UserManualRun.updated_at`)
- [x] T009 [US1] Implement thin manual-run adapter in `backend/app/pipeline/manual_run.py` over `backend/app/pipeline/personal_run.py` and register Celery task `pipeline.run_manual_pipeline_run(user_id, run_id)` in `backend/app/workers/tasks.py` with bounded `PipelineLockBusy` exponential backoff retries (`waiting_for_lock` -> `lock_busy_exhausted`) and zero Celery Beat registration
- [x] T010 [US1] Implement `backend/app/api/pipeline.py` (`APIRouter(prefix="/pipeline", tags=["pipeline"])`) exposing `GET /api/pipeline/manual-run` (`200`) and `POST /api/pipeline/manual-run` (`202`, `200` on `dispatch_failed`, `409` on `active_run`/`no_active_sources`, `429` + `Retry-After` on `cooldown`/`daily_limit`, all requiring `Depends(get_current_user_id)`) per `contracts/api-contracts.md`, and mount `pipeline_router` under `/api` in `backend/app/main.py`
- [x] T011 [P] [US1] Add shared-runner integration tests in `backend/tests/test_manual_pipeline_run_runner.py` verifying strict user source isolation, shared publication/summary reuse (`items_reused`, 0 duplicate global publications, 0 redundant base AI calls), stale/missing personal relevance recomputation after interest changes or subscribing to an already-collected source (`scores_updated > 0`, capped at `15`), valid runs with 0 user interests, unchanged `006-onboarding-initial-run` behavior, and `build_beat_schedule() == {}` when `SCHEDULED_PIPELINE_ENABLED=false`
- [x] T012 [P] [US1] Add API happy-path and broker-failure contract tests in `backend/tests/test_manual_pipeline_run_api.py` verifying `POST /api/pipeline/manual-run` -> `202 Accepted`, `GET /api/pipeline/manual-run` -> `200 OK` (omitting `UserManualRun.task_id`, exposing `has_updates` and `scores_updated`), and `dispatch_failed` -> `200 OK` (`status="failed"`, `reason_code="dispatch_failed"`, `0s` cooldown, counted in `daily_runs_used`)

**Checkpoint**: End-to-end backend personal pipeline trigger, execution, relevance recomputation, and HTTP contract work cleanly.

---

## Phase 4: User Story 3 — Cooldown, Daily Quota, Account Isolation, and Access Boundaries (Priority: P1)

**Goal**: Lock critical server-side safety invariants via negative and concurrency tests: atomic duplicate-trigger protection, 15-minute cooldown (skipping `failed`), 10-runs/UTC-day quota (`00:00 UTC` reset, including `failed` and onboarding initial runs), zero-source zero-cost refusal, read-only `user_initial_runs`, and strict auth isolation.

**Independent Test**: Automated negative & concurrency test suites prove 0 duplicate runs/quota double-spends on concurrent `POST`s, 0 cooldown/quota bypasses, 0 `user_initial_runs` mutations, and 0 unauthenticated/cross-user access.

- [x] T013 [US3] Add negative and concurrency service tests in `backend/tests/test_manual_pipeline_run_service.py` covering: (a) double-click / concurrent `POST` triggers serialized via `users FOR UPDATE` + partial unique index `uq_user_manual_runs_one_active_per_user` (at most 1 run created, at most 1 quota slot consumed); (b) 15-minute cooldown enforced after `completed` and `completed_with_warnings` manual runs AND finished `user_initial_runs`, with `0s` cooldown after `failed`; (c) UTC calendar-day 10-run quota (`00:00 UTC` simultaneous reset) counting manual runs (including `failed`) plus non-skipped `user_initial_runs` executed that UTC day; (d) `0` active sources returning `no_active_sources` without consuming cooldown or daily quota; and (e) strict read-only `user_initial_runs` invariant (`FR-008`), including when an onboarding run is stale
- [x] T014 [P] [US3] Extend `backend/tests/test_manual_pipeline_run_api.py` with negative auth, conflict, and rate-limit tests covering: `401 Unauthorized` on unauthenticated/invalid/expired cookie `GET` and `POST`, no cross-user state disclosure, `409 Conflict` (`active_run`, `no_active_sources`), `429 Too Many Requests` with `Retry-After` header and structured body (`cooldown`, `daily_limit`), and read-only `GET /api/pipeline/manual-run` and `GET /api/feed` never triggering collection or AI

**Checkpoint**: All critical-risk server invariants (auth, concurrency, cooldown, UTC quota, onboarding isolation) are locked with negative tests.

---

## Phase 5: User Story 4 — Honest Handling of Partial Failures, Complete Failures, Empty Sources, and Onboarding Overlap (Priority: P2)

**Goal**: Verify honest classification between `failed` (immediate retry, no cooldown) and `completed_with_warnings` (15-min cooldown), bounded `PipelineLockBusy` retries, lazy staleness recovery (`stalled_timeout`), and non-conflicting overlap with active onboarding runs.

**Independent Test**: Automated runner and service tests verify every partial/complete failure boundary (`FR-004`), lock-contention retry exhaustion, staleness timeout recovery, and onboarding overlap without mutating `user_initial_runs`.

- [x] T015 [P] [US4] Extend `backend/tests/test_manual_pipeline_run_runner.py` with `FR-004` failure-boundary and lock-contention tests: `completed_with_warnings` (`partial_source_failure`, `partial_ai_failure`, `partial_enrichment_failure` for opinion/relevance), `failed` (`all_sources_failed`, `ai_provider_failed` when all selected new units fail base AI, `lock_lost`, `internal_error`, `no_active_sources` disabled before execution), and Celery `PipelineLockBusy` bounded retries recording `waiting_for_lock` and finalizing `lock_busy_exhausted` when retries expire
- [x] T016 [P] [US4] Extend `backend/tests/test_manual_pipeline_run_service.py` with onboarding overlap and staleness recovery tests: active `user_initial_runs` blocks manual trigger with `active_run` (`active_run_source="onboarding"`), stale `user_manual_runs` (`queued` > `180s` or `running` > `600s`) lazily transitions to `failed` (`stalled_timeout`) allowing immediate retry within daily quota, and manual runs never alter `user_initial_runs`

**Checkpoint**: All backend edge cases, failure boundaries, lock retries, and staleness transitions are verified.

---

## Phase 6: User Story 2 — Live Progress Visibility, Reload Persistence, and Automatic Feed Refresh (Priority: P1)

**Goal**: Authenticated users trigger and track manual feed refreshes on `/feed` with non-blocking progress feedback, empty-feed loading placeholders, reload/tab-switch persistence, automatic feed refresh preserving active search/filters, local-timezone cooldown/quota display with auto-unlock, one-time away-from-feed terminal notices, and zero requests in guest mode.

**Independent Test**: Vitest/RTL suite verifies all authenticated UI states, visibility-aware polling start/stop, reload persistence, auto-refresh preserving search/filters, per-user `upivo_manual_run_last_seen_v1` one-time notices, cooldown/quota auto-unlock, and guest-mode zero-request isolation.

- [x] T017 [US2] Create `frontend/src/store/manualRunSlice.ts` implementing `fetchManualRunStatusThunk`, `triggerManualRunThunk` (with `AbortSignal`, duplicate-request guard, and `409`/`429` state sync), per-user `localStorage` marker `upivo_manual_run_last_seen_v1` per `data-model.md` (`Record<string, number>` keyed by `String(user.id)` -> `UserManualRun.id`), state resets on auth transitions (`logout`, `sessionExpired`, `enterGuestMode`, `loginThunk.fulfilled`, `registerThunk.fulfilled`) and per-user key cleanup on `deleteAccountThunk.fulfilled`, and register `manualRun` reducer in `frontend/src/store/index.ts`
- [x] T018 [US2] Integrate manual refresh UX in `frontend/src/pages/FeedPage/FeedPage.tsx` per `contracts/api-contracts.md`: authenticated-only compact `flex-wrap` action row below `SearchBar` with «Обновить ленту» button (`min-h-11`, `>= 44x44px`, zero overflow at `320px`) and local-timezone cooldown / `00:00 UTC` daily-limit caption; mount fetch + visibility-aware `3000 ms` polling strictly while active (stopping on terminal status or `401`); client auto-unlock timer on `cooldown_until`/`daily_quota_resets_at`; non-blocking active `InfoBanner` + `<FeedSkeleton count={4} />` when feed is empty; coordination with active onboarding banner; automatic `reloadAuthFeed()` on active->terminal completion preserving active `query`/`sourceTypes`/`sourceIds`; one-time return terminal notice (`completed` updated, `completed` 0 updates, `completed_with_warnings`, `failed` with immediate «Повторить» when `can_run`) via `upivo_manual_run_last_seen_v1`; and `no_active_sources` banner linking to `/sources`
- [x] T019 [P] [US2] Create `frontend/src/pages/FeedPage/FeedPage.manualRun.test.tsx` covering: guest mode (`0` requests to `/api/pipeline/*`, button hidden); authenticated trigger -> active banner, readable existing cards, empty-feed `<FeedSkeleton />`, `3000 ms` polling stop on terminal state; reload persistence; auto-refresh preserving active search query and filters; zero-updates vs updated completion messages; `completed_with_warnings` and `failed` immediate «Повторить»; `no_active_sources` guidance; cooldown and `00:00 UTC` daily-limit local-time display + auto-unlock; onboarding active overlap; and one-time away-from-feed notice via `upivo_manual_run_last_seen_v1` (not repeated after dismissal or reload)

**Checkpoint**: Full frontend experience on `/feed` is implemented and covered by unit/component tests.

---

## Phase 7: Polish, Documentation & Verification

**Purpose**: Synchronize Russian UI documentation (`docs/DESIGN.md`) and run all required quality, migration, and responsive UI checks from `quickstart.md`.

- [x] T020 [P] Update `docs/DESIGN.md` (in Russian, aligned with glossary and design tokens) to document `/feed` manual refresh control («Обновить ленту»), progress/empty-feed states, cooldown and `00:00 UTC` daily-limit local-time copy, zero-updates/warning/failure/no-sources states, one-time return notice behavior, and coordination with the onboarding initial-run banner
- [x] T021 Run backend verification suite from `backend/`: `uv run ruff check app tests` ✅, `uv run pytest -q` (1478 passed, 35 skipped) ✅, and live PostgreSQL 16 (`upivo_009_check` on `localhost:5434`): `alembic upgrade head`, `alembic check` (`No new upgrade operations detected.`), `alembic downgrade 0019_user_initial_runs`, re-upgrade, constraints, `ON DELETE CASCADE`, and 6-thread `SELECT ... FOR UPDATE` concurrency check ✅
- [x] T022 [P] Run frontend verification suite from `frontend/`: `npm run lint`, `npm run typecheck`, `npm run test`, and `npm run build`, resolving any failures
- [ ] T023 Verify responsive mobile ergonomics (`320px` and `390px` viewports, `0` horizontal overflow, `>= 44x44px` tap targets, clean browser console) and validate end-to-end flows from `specs/009-manual-pipeline-run/quickstart.md`

---

## Dependencies & Execution Batches

### Story & Phase Dependencies

```text
Phase 1 (T001–T002)
       │
       ▼
Phase 2 (T003–T007)
   ├──► Phase 3: US1 Backend (T008–T012) ──► Phase 4: US3 Neg/Concurrency (T013–T014)
   │                                     └──► Phase 5: US4 Failures/Overlap (T015–T016)
   ├──► Phase 6: US2 Frontend (T017–T019)   [depends only on T006–T007 + contracts/api-contracts.md]
   └──► Docs (T020)                         [independent]
       │
       ▼
Phase 7 Verification (T021–T023)
```

### Recommended Non-Overlapping Execution Batches

| Batch | Tasks | Mode | File Boundaries (Non-Overlapping) | Verification Gate |
|---|---|---|---|---|
| **Batch 1 — Backend Foundation & Shared Runner** | `T001`, `T002`, `T003`, `T004`, `T005` | Sequential | `backend/app/core/config.py`, `backend/app/schemas/pipeline.py`, `backend/app/models/user_manual_run.py`, `backend/app/models/__init__.py`, `backend/alembic/versions/0020_user_manual_runs.py`, `backend/app/pipeline/personal_run.py`, `backend/app/pipeline/onboarding_run.py` | `alembic upgrade head`, `alembic check`, existing onboarding `pytest` passes |
| **Batch 2A — Backend Service, Celery, API & Tests** | `T008`–`T016` | Parallel with 2B & 2C | `backend/app/services/manual_pipeline_run.py`, `backend/app/pipeline/manual_run.py`, `backend/app/workers/tasks.py`, `backend/app/api/pipeline.py`, `backend/app/main.py`, `backend/tests/test_manual_pipeline_run_*.py` | `uv run ruff check .` + `uv run pytest` (incl. negative & concurrency tests) |
| **Batch 2B — Frontend API, Slice, FeedPage & Tests** | `T006`, `T007`, `T017`, `T018`, `T019` | Parallel with 2A & 2C | `frontend/src/api/client.ts`, `frontend/src/api/manualRunApi.ts`, `frontend/src/store/manualRunSlice.ts`, `frontend/src/store/index.ts`, `frontend/src/pages/FeedPage/FeedPage.tsx`, `frontend/src/pages/FeedPage/FeedPage.manualRun.test.tsx` | `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build` |
| **Batch 2C — Design Registry Sync** | `T020` | Parallel with 2A & 2B | `docs/DESIGN.md` | Glossary & Russian copy check |
| **Batch 3 — Full Integration & Live UI Check** | `T021`, `T022`, `T023` | Sequential after Batch 2 | Read-only checks across `backend/`, `frontend/`, live `320px`/`390px` viewport | Full `quickstart.md` validation + fresh `reviewer` (`Neon Med`) |

### Suggested MVP Scope

- **MVP (P1 complete)**: Phases 1–4 + Phase 6 (`T001`–`T014`, `T017`–`T019`) deliver authenticated manual refresh, shared runner reuse + stale relevance recomputation, atomic cooldown/UTC-quota/auth safety invariants, and full `/feed` UX.
- **Full Feature**: Add Phase 5 (`T015`–`T016`) + Phase 7 (`T020`–`T023`) for complete failure-boundary/overlap test coverage, `docs/DESIGN.md` sync, and final end-to-end verification.
