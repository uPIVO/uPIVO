# Tasks: One-Time Initial Content Run After Onboarding

**Input**: Design documents from `specs/006-onboarding-initial-run/`
**Prerequisites**: [`plan.md`](./plan.md), [`spec.md`](./spec.md), [`research.md`](./research.md), [`data-model.md`](./data-model.md), [`contracts/api-contracts.md`](./contracts/api-contracts.md), [`quickstart.md`](./quickstart.md)

**Tests**: Critical-risk negative, concurrency, spend-bound, and UI tests are **mandatory** per `plan.md` (paid external AI APIs, authentication boundaries, concurrent state transitions, and existing test updates). Lock invariants with negative tests alongside or ahead of each story's implementation.

**Organization**: Tasks are grouped by user story (`US1`–`US4`) for independent traceability and mapped into non-overlapping execution batches (`backend/` vs `frontend/`) in [Dependencies & Execution Order](#dependencies--execution-order).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on incomplete tasks)
- **[Story]**: User story label (`[US1]`, `[US2]`, `[US3]`, `[US4]`; omitted in Setup, Foundational, and Polish phases)
- Every task cites exact repository-relative file paths

---

## Phase 1: Setup (Configuration & Deploy Compatibility)

**Purpose**: Add production-safe default settings without breaking existing `.env.prod` deployments or enabling Celery Beat.

- [ ] T001 Add `ONBOARDING_INITIAL_RUN_*` tuning fields with validated defaults (`source_limit=5`, `ai_limit=15`, `max_manual_retries=2`, `lock_max_retries=5`, `lock_backoff_base_seconds=15`, `lock_backoff_max_seconds=120`, `queued_timeout_seconds=180`, `running_timeout_seconds=600`, `enrichment_concurrency=4`) while keeping `scheduled_pipeline_enabled=False` in `backend/app/core/config.py`
- [ ] T002 [P] Document optional `ONBOARDING_INITIAL_RUN_SOURCE_LIMIT=5` and `ONBOARDING_INITIAL_RUN_AI_LIMIT=15` settings (preserving `SCHEDULED_PIPELINE_ENABLED=false` and zero new mandatory deploy keys) in `.env.prod.example`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared persistence model, Alembic migration, Pydantic response contract, account-deletion cleanup, and frontend API/Redux plumbing required across all user stories.

**⚠️ CRITICAL**: Complete backend schema/contracts before backend story implementation; frontend types/API/slice can run in parallel with backend foundation because HTTP contracts are locked in `contracts/api-contracts.md`.

### Backend Foundation

- [ ] T003 Create `UserInitialRun` ORM model in `backend/app/models/user_initial_run.py` and export it in `backend/app/models/__init__.py`, implementing all columns, defaults, and constraints defined in `data-model.md` (`UserInitialRun.id`, `UserInitialRun.user_id`, `UserInitialRun.status`, `UserInitialRun.generation`, `UserInitialRun.manual_retry_count`, `UserInitialRun.lock_retry_count`, `UserInitialRun.sources_total`, `UserInitialRun.sources_processed`, `UserInitialRun.sources_failed`, `UserInitialRun.items_collected`, `UserInitialRun.items_analyzed`, `UserInitialRun.items_reused`, `UserInitialRun.reason_code`, `UserInitialRun.task_id`, `UserInitialRun.queued_at`, `UserInitialRun.started_at`, `UserInitialRun.completed_at`, `UserInitialRun.created_at`, `UserInitialRun.updated_at`)
- [ ] T004 Create Alembic migration `backend/alembic/versions/0019_user_initial_runs.py` (`down_revision = "0018_frontend_mvp_gaps"`) creating `user_initial_runs` with `pk_user_initial_runs`, `uq_user_initial_runs_user_id`, `ON DELETE CASCADE` FK on `UserInitialRun.user_id`, `ck_user_initial_runs_status` on `UserInitialRun.status`, `ck_user_initial_runs_counters_non_negative` on `UserInitialRun.generation` and counter columns per `data-model.md`, `ix_user_initial_runs_status_updated_at`, and a clean `downgrade()`
- [ ] T005 [P] Create `InitialRunStatus`, `InitialRunReasonCode`, and `InitialRunStatusResponse` Pydantic schemas (omitting internal `UserInitialRun.task_id` and mapping safe Russian `message` per `contracts/api-contracts.md` and `data-model.md` `UserInitialRun.status` / `UserInitialRun.reason_code`) in `backend/app/schemas/onboarding.py`
- [ ] T006 [P] Delete personal `user_initial_runs` rows inside `delete_user_account()` (guarded by `has_table(session, "user_initial_runs")` for SQLite test safety) without affecting shared `sources`/`feed_items` in `backend/app/services/auth.py`

### Frontend Foundation (Parallelizable with Backend Foundation)

- [ ] T007 [P] Add `InitialRunStatus`, `InitialRunReasonCode`, and `InitialRunStatusResponse` TypeScript union literals and interfaces matching `data-model.md` (`InitialRunStatusResponse.status`, `InitialRunStatusResponse.reason_code`, `InitialRunStatusResponse.is_active`, `InitialRunStatusResponse.generation`, `InitialRunStatusResponse.can_retry`, `InitialRunStatusResponse.manual_retries_used`, `InitialRunStatusResponse.manual_retries_remaining`) and `contracts/api-contracts.md` in `frontend/src/types/api.ts`
- [ ] T008 [P] Create axios API client functions `completeOnboarding`, `fetchInitialRunStatus`, and `retryInitialRun` supporting `AbortSignal` in `frontend/src/api/onboardingApi.ts` (depends on T007)
- [ ] T009 Create Redux Toolkit slice (`completeOnboardingThunk`, `fetchInitialRunStatusThunk`, `retryInitialRunThunk` with explicit 3-generic typing, `signal`, `condition` dedup, `isAbortError` handling, `OnboardingState.dismissedKey` persistence under `localStorage` key `upivo_initial_run_dismissed_v1` per `data-model.md`, and reset on `logout`/`logoutThunk`/`sessionExpired`/`deleteAccountThunk`/`enterGuestMode`) in `frontend/src/store/onboardingSlice.ts`, register `onboarding` reducer in `frontend/src/store/index.ts`, and export memoized selectors in `frontend/src/store/selectors.ts` (depends on T008)

**Checkpoint**: Migration `0019_user_initial_runs`, backend schemas/settings, and frontend `onboarding` Redux slice are in place.

---

## Phase 3: User Story 1 - Automatic One-Time Initial Run on Onboarding Completion (Priority: P1) 🎯 MVP

**Goal**: Automatically trigger a single asynchronous, bounded (`5` items/source, `15` AI units) initial collection, normalization, entity extraction, clustering, common AI, Community Opinion, and synchronous personal relevance run when an authenticated user finishes onboarding (`/onboarding/interests` via «Перейти в ленту» or «Пропустить`, or `/register` guest migration with `>= 1` source), while keeping `SCHEDULED_PIPELINE_ENABLED=false` and Celery Beat empty.

**Independent Test**: Register a new account, add at least one active source, click «Перейти в ленту» or «Пропустить» (or migrate a guest with `>= 1` source), and verify `POST /api/onboarding/complete` returns `202 Accepted`, enqueues exactly one `pipeline.run_onboarding_initial_run` task, executes within `5/15` bounds reusing already-analyzed shared units with 0 redundant paid AI calls, generates Community Opinion and synchronous personal relevance, and keeps `build_beat_schedule() == {}`.

### Critical-Risk Tests for User Story 1 ⚠️

- [ ] T010 [P] [US1] Write API happy-path and spend-bound tests (authenticated `POST /api/onboarding/complete` returns `202` with `status="queued"`, non-blocking enqueue, guest-migration flow contract, and `DELETE /api/auth/me` cleanup of `user_initial_runs`) in `backend/tests/test_onboarding_initial_run_api.py`
- [ ] T011 [P] [US1] Write pipeline tests verifying `limit=5` per source, `ai_limit=15` scoped strictly to user's active `source_ids`, 0 redundant paid common AI calls on already-analyzed shared items (`items_reused > 0`, `items_analyzed == 0`), `CommunityOpinionService` execution, synchronous `UserRelevanceService` completion before `completed` when interests exist (and clean skip when no interests), `exclude_user_ids={user_id}` avoiding duplicate async relevance dispatch for the triggering user, and empty `build_beat_schedule()` when `SCHEDULED_PIPELINE_ENABLED=false` in `backend/tests/test_onboarding_initial_run_pipeline.py`

### Implementation for User Story 1

- [ ] T012 [US1] Implement `onboarding_initial_run` service core (`complete_onboarding`, `get_initial_run_status`, and generation-guarded worker state transitions `claim_running_generation`, `touch_heartbeat`, `finalize_initial_run`) with atomic `SELECT ... FOR UPDATE` on `users` + `IntegrityError` handling and injectable task dispatcher in `backend/app/services/onboarding_initial_run.py` (depends on T001, T003, T005)
- [ ] T013 [US1] Implement `POST /api/onboarding/complete` and `GET /api/onboarding/initial-run` routes authenticated strictly via `Depends(get_current_user_id)` in `backend/app/api/onboarding.py` and mount `onboarding_router` under `/api` in `backend/app/main.py` (depends on T012)
- [ ] T014 [P] [US1] Add optional `source_ids: Collection[int] | None = None` filter to `run_common_analysis` / `_select_units` / `_iter_candidates` (default `None` preserving existing `run_pipeline` and `run_shared_pipeline` behavior) in `backend/app/pipeline/analysis.py`
- [ ] T015 [P] [US1] Add optional `exclude_user_ids: Collection[int] | None = None` parameter to `UserRelevanceService.score_content_unit_for_eligible_users` (default `None` preserving existing callers) in `backend/app/services/user_relevance.py`
- [ ] T016 [US1] Implement bounded `run_onboarding_initial_run(...)` orchestrator (acquiring shared `PostgresAdvisoryLock`, `collect_for_user(limit=5)` under `run_with_lock_watchdog`, `_normalize_and_cluster`, source-scoped `run_common_analysis(ai_limit=15)` with custom `dispatch` excluding `user_id`, bounded `CommunityOpinionService` up to `ai_limit`, synchronous `UserRelevanceService` scoring up to `ai_limit` when user has interests, and per-stage `updated_at` heartbeats) in `backend/app/pipeline/onboarding_run.py` (depends on T012, T014, T015)
- [ ] T017 [US1] Register on-demand Celery task `pipeline.run_onboarding_initial_run` (`run_onboarding_initial_run_task(self, user_id: int, generation: int)`) in `backend/app/workers/tasks.py` without touching `build_beat_schedule()` in `backend/app/workers/celery_app.py` (depends on T016)
- [ ] T018 [P] [US1] Update `OnboardingInterestsPage.tsx` so authenticated users clicking «Перейти в ленту» or «Пропустить» guard against double-clicks, dispatch `completeOnboardingThunk()`, and navigate to `/feed` in `finally` (never blocking navigation on error) in `frontend/src/pages/OnboardingInterestsPage/OnboardingInterestsPage.tsx` (depends on T009)
- [ ] T019 [P] [US1] Update `RegisterPage.tsx` so guest-to-account migration with `migratedFromGuest === true` and `(migrationResult?.migratedSources ?? 0) >= 1` dispatches `completeOnboardingThunk()` before navigating to `/feed`, while `migratedSources === 0` and fresh email registration do not call it, in `frontend/src/pages/RegisterPage/RegisterPage.tsx` (depends on T009)
- [ ] T020 [P] [US1] Update `frontend/src/pages/RegisterPage/__tests__/RegisterPage.test.tsx` to verify `/api/onboarding/complete` is called once on guest migration with `>= 1` migrated source, NOT called when `migratedSources === 0`, and NOT called on fresh email registration (depends on T019)

**Checkpoint**: User Story 1 MVP is end-to-end functional (authenticated onboarding & guest-migration trigger one bounded initial run; Beat stays empty; shared AI reused).

---

## Phase 4: User Story 2 - Live Progress Visibility and Automatic Feed Refresh (Priority: P1)

**Goal**: Show real server-persisted initial-synchronization progress on `/feed` (surviving reloads, tab switches, and re-login), automatically reload the feed upon completion while preserving active search/filter state, stop polling once terminal, and let terminal banners dismiss cleanly across sessions.

**Independent Test**: Load `/feed` for an authenticated user whose initial run is `queued`/`running`, verify «Первичная синхронизация» banner and 4 `FeedSkeleton` placeholders (or non-blocking banner over existing shared cards), simulate reload mid-run, transition status to `completed`, and confirm automatic feed reload (preserving active `query`/`sourceTypes`/`sourceIds`), cessation of polling, empty-result message when 0 items exist, and persistent banner dismissal via `localStorage`.

### Tests for User Story 2 ⚠️

- [ ] T021 [P] [US2] Update existing mocks in `frontend/src/pages/FeedPage/__tests__/FeedPage.test.tsx` (route-aware mock for unmount abort test + explicit `/api/onboarding/initial-run` `not_started` branch in StrictMode and empty/500 tests) and add tests covering active `queued`/`running` banner + 4 skeletons, non-blocking banner over existing shared items, 3s polling pause/resume and immediate stop on terminal state, automatic feed reload preserving active search/filter state, completed-with-0-items copy, and persistent banner dismissal across remounts

### Implementation for User Story 2

- [ ] T022 [US2] Integrate `onboardingSlice` into `frontend/src/pages/FeedPage/FeedPage.tsx`: hydrate `GET /api/onboarding/initial-run` on authenticated mount (abort on unmount), run `3000 ms` visibility-aware polling strictly while `run.is_active === true`, trigger filter-preserving `reloadAuthFeed()` on `active -> terminal` transition, render `InfoBanner` (`Первичная синхронизация` / `Первичная синхронизация завершена`) + `<FeedSkeleton count={4} />` when active with 0 items, render empty-result `EmptyState` (`Свежих публикаций пока нет`) after `completed` with 0 items, and support persistent «Скрыть» dismissal per `contracts/api-contracts.md` (depends on T009, T021)

**Checkpoint**: User Story 2 delivers reload-resilient live progress tracking and automatic filter-preserving feed refresh on `/feed`.

---

## Phase 5: User Story 3 - Strict One-Time Guard, Guest Isolation, and Read-Only Feed Boundary (Priority: P1)

**Goal**: Enforce atomically on the server that automatic initial runs execute at most once per account, block unauthenticated/cross-user access, enforce zero-source CTA guard on `/onboarding/sources`, isolate guest mode with 0 backend requests, and guarantee `GET /api/feed` and `GET /api/onboarding/initial-run` remain strictly read-only.

**Independent Test**: Verify (a) unauthenticated and invalid-cookie+Bearer calls to `/api/onboarding/*` return `401`, (b) User A and User B states are strictly isolated, (c) concurrent/duplicate `POST /api/onboarding/complete` calls enqueue at most 1 task and revisiting onboarding after completion returns `200 OK` without enqueueing, (d) pre-existing accounts report `not_started` with 0 DB inserts and 0 tasks, (e) `/onboarding/sources` disables «Продолжить» at 0 sources for both guest and auth users, and (f) guest onboarding + guest `/feed` make 0 `/api/onboarding/*` requests.

### Critical-Risk Negative & Concurrency Tests for User Story 3 ⚠️

- [ ] T023 [P] [US3] Add negative auth, ownership, idempotency, and concurrency tests to `backend/tests/test_onboarding_initial_run_api.py`: `401` on missing auth and invalid/expired cookie paired with valid `Bearer` (fail-closed) across all 3 endpoints; cross-user isolation between User A and User B; sequential and concurrent (`ThreadPoolExecutor` / simulated `IntegrityError`) `POST /api/onboarding/complete` enqueuing at most 1 task; revisit after `completed`/`completed_with_warnings`/`skipped` returning `200` with 0 enqueues; `GET /api/onboarding/initial-run` returning `not_started` for pre-existing users without inserting a row or invoking connectors/AI
- [ ] T024 [P] [US3] Create `frontend/src/pages/OnboardingInterestsPage/__tests__/OnboardingInterestsPage.test.tsx` testing authenticated trigger via both «Перейти в ленту» and «Пропустить», double-click prevention, non-blocking navigation on transient API failure, and strict 0-request isolation in guest mode
- [ ] T025 [P] [US3] Update `frontend/src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx` to assert «Продолжить» is disabled at 0 sources, updated empty-state copy renders, «Продолжить» enables after adding `https://t.me/pg_news`, and complete guest flow still issues 0 backend requests

### Implementation for User Story 3

- [ ] T026 [US3] Harden `/onboarding/sources` in `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx`: set `disabled={items.length === 0 || submitting}` on «Продолжить» for both authenticated and guest modes and update empty-state copy to `"Пока ничего не добавлено. Добавьте хотя бы один источник, чтобы продолжить настройку ленты."` per `contracts/api-contracts.md` (depends on T025)
- [ ] T027 [US3] Verify guest isolation in `frontend/src/pages/FeedPage/FeedPage.tsx` (0 `/api/onboarding/*` calls, 0 polling timers, 0 initial-run banners in guest mode) and add explicit guest-isolation assertion to `frontend/src/pages/FeedPage/__tests__/FeedPage.test.tsx` (depends on T022)

**Checkpoint**: User Story 3 locks all authentication, one-time concurrency, zero-source UI guard, and guest-isolation invariants.

---

## Phase 6: User Story 4 - Honest Handling of Partial Errors, Failures, Lock Contention, and Empty Setup (Priority: P2)

**Goal**: Surface every non-happy-path outcome honestly (partial source/AI/opinion/relevance failures → `completed_with_warnings`, full failures / broker dispatch failures / staleness timeouts / lock exhaustion → `failed`, zero active sources → `skipped`), handle `PipelineLockBusy` with bounded automatic backoff, and provide a strictly bounded manual retry («Повторить», max 2 retries only prior to first success) protected by `generation` fencing.

**Independent Test**: Exercise (a) 0 active sources on direct `POST /api/onboarding/complete` and `retry` → `skipped`, (b) partial source / Community Opinion / Personal Relevance failure → `completed_with_warnings` with ready cards visible, (c) 100% source or common AI failure → `failed`, (d) `PipelineLockBusy` → bounded backoff retries then `lock_busy_exhausted`, (e) stale `queued`/`running` → lazy `stalled_timeout`, (f) broker `.delay()` failure → `dispatch_failed`, (g) `POST /api/onboarding/initial-run/retry` allowing exactly 2 retries from `failed` and returning `409` on 3rd attempt or on any non-`failed` status, and (h) zombie worker with stale `generation` exiting with 0 mutations.

### Critical-Risk Negative & Failure-Path Tests for User Story 4 ⚠️

- [ ] T028 [P] [US4] Add retry-cap, zero-source, staleness, and dispatch-failure negative tests to `backend/tests/test_onboarding_initial_run_api.py`: `POST /api/onboarding/complete` with 0 active sources → `200` `skipped` (`no_active_sources`, 0 tasks/AI); broker `.delay()` exception → `failed` (`dispatch_failed`); lazy staleness transition on `GET` (`queued > 180s` and `running > 600s` → `stalled_timeout`); `POST /api/onboarding/initial-run/retry` returning `409` for `not_started`, `skipped`, `queued`, `running`, `completed`, `completed_with_warnings`, and 3rd retry; retries 1 and 2 returning `202` with incremented `generation` and `manual_retries_used` (`can_retry` false after exhaustion); retry with 0 active sources → `skipped`
- [ ] T029 [P] [US4] Add failure-classification, lock-contention, and `generation`-fencing tests to `backend/tests/test_onboarding_initial_run_pipeline.py`: `PipelineLockBusy` updating `reason_code="waiting_for_lock"`, incrementing `lock_retry_count`, and invoking bounded exponential backoff `self.retry(...)` up to 5 times before recording `failed` (`lock_busy_exhausted`); `PipelineLockLost` recording `failed` (`lock_lost`) without Celery auto-retry; partial source / common AI / Community Opinion / Personal Relevance failures recording `completed_with_warnings` with corresponding `reason_code`; 100% source or common AI failure recording `failed` (`all_sources_failed` / `ai_provider_failed`); stale `generation` worker exiting immediately as `stale_generation` with 0 DB writes and 0 AI calls
- [ ] T030 [P] [US4] Add warning, failure, and bounded retry UI tests to `frontend/src/pages/FeedPage/__tests__/FeedPage.test.tsx`: `completed_with_warnings` warning banner over ready cards; `failed` danger banner with «Повторить» (`can_retry=true`) triggering `POST /api/onboarding/initial-run/retry` and resuming polling; «Повторить» hidden when `can_retry=false`; `skipped` rendering standard empty-feed prompt without initial-run banner; zero internal error strings or forbidden glossary terms («кластер», «ранжирование»)

### Implementation for User Story 4

- [ ] T031 [US4] Implement lazy staleness timeout (`_expire_if_stale` updating `UserInitialRun.status` to `failed`, `UserInitialRun.reason_code` to `stalled_timeout`, `UserInitialRun.completed_at` via conditional `UPDATE`), broker dispatch-failure recovery (`dispatch_failed`), `retry_initial_run` with strict `manual_retry_count < max_manual_retries` and `status == 'failed'` guard (`generation += 1`, `manual_retry_count += 1`, zero-source `skipped` check), and `record_lock_retry` in `backend/app/services/onboarding_initial_run.py` (depends on T012)
- [ ] T032 [US4] Implement `POST /api/onboarding/initial-run/retry` endpoint returning `202` / `200` / `401` / `409` with Russian conflict details per `contracts/api-contracts.md` in `backend/app/api/onboarding.py` (depends on T031)
- [ ] T033 [US4] Implement honest outcome classification (`all_sources_failed`, `ai_provider_failed`, `partial_source_failure`, `partial_ai_failure`, `partial_enrichment_failure`, `lock_lost`, `internal_error`), `generation` fencing checks before and after every stage, and `PipelineLockBusy` bounded exponential backoff + `lock_busy_exhausted` handling across `backend/app/pipeline/onboarding_run.py` and `backend/app/workers/tasks.py` (depends on T016, T017, T031)
- [ ] T034 [US4] Render `completed_with_warnings` (`tone="warning"`), `failed` (`tone="danger"` with bounded «Повторить» calling `retryInitialRunThunk` when `run.can_retry` and disabled while `retrying`), `skipped` fallback, and `waiting_for_lock` status text in `frontend/src/pages/FeedPage/FeedPage.tsx` (depends on T022, T030)

**Checkpoint**: All non-happy-path outcomes, bounded retries, staleness recovery, and lock-contention backoff are verified end-to-end.

---

## Phase 7: Polish & Cross-Cutting Verification

**Purpose**: Verify full migration lifecycle, regression suites, deploy compatibility, terminology, accessibility, and build gates per `quickstart.md`.

- [ ] T035 Verify Alembic migration forward/downgrade/drift check (`uv run alembic upgrade head`, `uv run alembic downgrade 0018_frontend_mvp_gaps`, `uv run alembic upgrade head`, `uv run alembic check`) in `backend/`
- [ ] T036 Run full backend verification suite (`uv run ruff check .` and `uv run pytest`, explicitly confirming `backend/tests/test_workers_scheduled.py`, `backend/tests/test_deploy.py`, `backend/tests/test_onboarding_initial_run_api.py`, and `backend/tests/test_onboarding_initial_run_pipeline.py` pass) in `backend/`
- [ ] T037 Run full frontend verification suite (`npm run typecheck`, `npm run lint`, `npm test`, `npm run build`) and verify `docs/DESIGN.md` glossary compliance, `>= 44×44px` tap targets, and `>= 320px` overflow-free layout on updated banners/buttons in `frontend/`

---

## Dependencies & Execution Order

### Phase Dependencies
- **Phase 1 (Setup)** → no dependencies.
- **Phase 2 (Foundational)**:
  - Backend foundation (`T003`–`T006`) depends on `T001`.
  - Frontend foundation (`T007`–`T009`) has no backend code dependency (contracts locked in `contracts/api-contracts.md`) and runs **in parallel** with Phase 1 + Backend Foundation.
- **Phase 3 (US1)**, **Phase 4 (US2)**, **Phase 5 (US3)**, **Phase 6 (US4)** build cleanly across backend (`api` + `pipeline`) and frontend (`onboarding pages` + `FeedPage`) layers.
- **Phase 7 (Polish & Verification)** runs after all implementation and test tasks complete.

### Non-Overlapping Parallel Execution Batches (Recommended for Implementation)

To enable parallel workers with **zero file overlap**, group the tasks above into 2 parallel waves + 1 final verification wave:

| Wave | Batch | Scope & Task IDs | Exclusive File Boundaries (Zero Overlap) | Verification Gate |
|---|---|---|---|---|
| **Wave 1** *(parallel)* | **Batch 1 — Backend Foundation, Service, API & API Negative Tests** | `T001`, `T002`, `T003`, `T004`, `T005`, `T006`, `T010`, `T012`, `T013`, `T023`, `T028`, `T031`, `T032` | `.env.prod.example`, `backend/app/core/config.py`, `backend/app/models/user_initial_run.py`, `backend/app/models/__init__.py`, `backend/alembic/versions/0019_user_initial_runs.py`, `backend/app/schemas/onboarding.py`, `backend/app/services/auth.py`, `backend/app/services/onboarding_initial_run.py`, `backend/app/api/onboarding.py`, `backend/app/main.py`, `backend/tests/test_onboarding_initial_run_api.py` | `uv run ruff check .`, `uv run pytest tests/test_onboarding_initial_run_api.py tests/test_auth.py tests/test_deploy.py`, `alembic upgrade head` + `alembic check` |
| **Wave 1** *(parallel)* | **Batch 2 — Frontend Types, API Client & Redux Slice** | `T007`, `T008`, `T009` | `frontend/src/types/api.ts`, `frontend/src/api/onboardingApi.ts`, `frontend/src/store/onboardingSlice.ts`, `frontend/src/store/index.ts`, `frontend/src/store/selectors.ts` | `npm run typecheck`, `npm run lint` |
| **Wave 2** *(parallel, after Wave 1)* | **Batch 3 — Backend Pipeline Orchestrator, Celery Task & Pipeline Tests** | `T011`, `T014`, `T015`, `T016`, `T017`, `T029`, `T033` | `backend/app/pipeline/analysis.py`, `backend/app/services/user_relevance.py`, `backend/app/pipeline/onboarding_run.py`, `backend/app/workers/tasks.py`, `backend/tests/test_onboarding_initial_run_pipeline.py` | `uv run ruff check .`, `uv run pytest` (incl. `test_onboarding_initial_run_pipeline.py`, `test_workers_scheduled.py`, existing pipeline/relevance tests) |
| **Wave 2** *(parallel, after Wave 1)* | **Batch 4 — Frontend Onboarding & Guest-Migration Pages + Tests** | `T018`, `T019`, `T020`, `T024`, `T025`, `T026` | `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx`, `frontend/src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx`, `frontend/src/pages/OnboardingInterestsPage/OnboardingInterestsPage.tsx`, `frontend/src/pages/OnboardingInterestsPage/__tests__/OnboardingInterestsPage.test.tsx`, `frontend/src/pages/RegisterPage/RegisterPage.tsx`, `frontend/src/pages/RegisterPage/__tests__/RegisterPage.test.tsx` | `npm run typecheck`, `npm run lint`, `npm test -- OnboardingSourcesPage OnboardingInterestsPage RegisterPage` |
| **Wave 2** *(parallel, after Wave 1)* | **Batch 5 — Frontend FeedPage Polling, Auto-Refresh, Banners & Retry + Tests** | `T021`, `T022`, `T027`, `T030`, `T034` | `frontend/src/pages/FeedPage/FeedPage.tsx`, `frontend/src/pages/FeedPage/__tests__/FeedPage.test.tsx` | `npm run typecheck`, `npm run lint`, `npm test -- FeedPage` |
| **Wave 3** *(sequential, after Wave 2)* | **Batch 6 — End-to-End Integration Verification** | `T035`, `T036`, `T037` | Read-only verification across `backend/` & `frontend/` | Full `quickstart.md` gates: `alembic upgrade/downgrade/upgrade/check`, full `backend/` `ruff` + `pytest`, full `frontend/` `typecheck` + `lint` + `test` + `build` |

### Critical-Risk Invariants Checklist (Must Hold Before Review/Merge)
1. **Atomic one-time guard**: `UNIQUE(user_id)` + `SELECT ... FOR UPDATE` on `users` + `IntegrityError` fallback → at most 1 automatic run enqueued per account (`T003`, `T004`, `T012`, `T023`).
2. **Zombie-worker fencing**: Every worker state write filters `WHERE user_id = :uid AND generation = :gen`; superseded workers exit as `stale_generation` with 0 mutations/AI (`T012`, `T016`, `T029`, `T033`).
3. **Strict manual retry cap (`<= 2`)**: `409 Conflict` on `completed`, `completed_with_warnings`, `skipped`, `not_started`, active `queued`/`running`, and 3rd retry (`T028`, `T031`, `T032`).
4. **Auth & ownership fail-closed**: `401` on missing auth or invalid cookie + valid Bearer; `user_id` derived solely from JWT (`T013`, `T023`, `T032`).
5. **Spend bounds (`5/15`) & shared reuse**: `limit=5` per source, `ai_limit=15` scoped to user's `source_ids`, 0 redundant paid common AI on unchanged analyzed units, `CommunityOpinionService` + synchronous `UserRelevanceService` (`T011`, `T014`, `T015`, `T016`).
6. **Beat disabled & deploy compatible**: `SCHEDULED_PIPELINE_ENABLED=false` stays off, `build_beat_schedule() == {}`, existing `.env.prod` passes `test_deploy.py` (`T001`, `T002`, `T011`, `T017`, `T036`).
7. **Account deletion & guest isolation**: `DELETE /api/auth/me` cleans `user_initial_runs`; guest mode issues 0 `/api/onboarding/*` calls (`T006`, `T010`, `T024`, `T025`, `T027`).

---

## Implementation Strategy

- **MVP Slice**: Completing Wave 1 + Batch 3 + Batch 4 (`US1` + `US3`) establishes the full server-side one-time guard, bounded pipeline, and onboarding/guest-migration triggers.
- **Full Feature Delivery**: Adding Batch 5 (`US2` + `US4` UI) in parallel during Wave 2 completes reload-resilient live progress, automatic filter-preserving feed refresh, honest warnings/failures, and bounded manual retry.
- **Verification**: Wave 3 validates PostgreSQL migrations (upgrade + downgrade + check) and full backend/frontend regression suites before code review.
