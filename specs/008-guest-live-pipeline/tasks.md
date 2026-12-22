# Tasks: Immediate Live Initial Run for Guests & Explicit Demo Mode

**Input**: Design documents from `specs/008-guest-live-pipeline/` (`plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/api-contracts.md`, `contracts/frontend-flow-contract.md`, `quickstart.md`)
**Prerequisites**: Approved `docs/adr/0002-anonymous-live-guest-workspaces-and-initial-run.md` and `.specify/memory/constitution.md` (`v1.4.0`) recorded by main before code edits begin.

**Tests**: Explicitly required — this is a **critical-risk** feature (public DB write + paid AI dispatch, fail-closed auth/isolation, rate limiting, and automated deletion). Security, concurrency, and contract negative tests are embedded per user story and locked before merge.

**Organization**: Tasks are grouped by user story (`US1`–`US4`) to enable independent implementation and verification. Every constrained entity field cites its canonical definition in `data-model.md`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Maps to user stories in `spec.md` (`[US1]`, `[US2]`, `[US3]`, `[US4]`); omitted in Setup, Foundational, and Polish phases

---

## Phase 1: Setup (Shared Configuration & Schema Foundation)

**Purpose**: Introduce backward-compatible guest/retention/cleanup settings, evolve the `users` ORM model and Alembic schema (`0020_guest_workspaces`), and widen nullable-email pipeline types.

- [ ] T001 Add guest live-run policy, retention, and cleanup settings (`Settings.guest_live_runs_enabled`, `Settings.guest_live_run_ip_rate_limit_per_window`, `Settings.guest_live_run_ip_rate_window_seconds`, `Settings.guest_retention_days`, `Settings.guest_activity_touch_interval_seconds`, `Settings.guest_cleanup_enabled`, `Settings.guest_cleanup_interval_seconds`, `Settings.guest_cleanup_batch_size` per `data-model.md` §4) in `backend/app/core/config.py`
- [ ] T002 Update `User` ORM model with `User.email`, `User.password_hash`, `User.is_guest`, `User.last_active_at`, `User.guest_client_key_hash`, `ck_users_guest_credentials`, `uq_users_guest_client_key_hash`, and `ix_users_guest_last_active_at` per `data-model.md` §1.1 in `backend/app/models/user.py`
- [ ] T003 Create forward Alembic migration `0020_guest_workspaces` (`down_revision = "0019_user_initial_runs"`) implementing `User.email`, `User.password_hash`, `User.is_guest`, `User.last_active_at`, `User.guest_client_key_hash`, `ck_users_guest_credentials`, `uq_users_guest_client_key_hash`, `ix_users_guest_last_active_at`, and guest-cleanup downgrade path per `data-model.md` §1.1 in `backend/alembic/versions/0020_guest_workspaces.py`
- [ ] T004 [P] Widen `UserCollectResult.email` and `PipelineResult.email` to `str | None` (matching nullable `User.email` in `data-model.md` §1.1) and guard `email is None` CLI formatting in `backend/app/services/collect.py`, `backend/app/pipeline/run.py`, `backend/app/services/__main__.py`, and `backend/app/pipeline/__main__.py`

---

## Phase 2: Foundational (Blocking Auth, Policy, Schemas & 4-Mode Frontend Store)

**Purpose**: Core security infrastructure, shared schemas, existing SQLite fixture alignment, and frontend 4-mode state separation that all user stories depend on.

**⚠️ CRITICAL**: No user story work begins until its required backend or frontend foundational tasks are complete.

- [ ] T005 Implement `enforce_guest_live_run_policy` (global pause `503` + optional Redis Lua fixed-window per-IP rate limit `429` with `Retry-After`, `TRUSTED_PROXY_CIDRS` extraction, and future per-device hook; enforces `Settings.guest_live_runs_enabled`, `Settings.guest_live_run_ip_rate_limit_per_window`, `Settings.guest_live_run_ip_rate_window_seconds` per `data-model.md` §4–§5) in `backend/app/services/guest_policy.py`
- [ ] T006 Update `backend/app/core/auth.py` to enforce fail-closed guest inactivity expiration against `User.last_active_at` and `Settings.guest_retention_days` (`data-model.md` §1.1, §4), perform throttled `User.last_active_at` updates per `Settings.guest_activity_touch_interval_seconds`, add `get_optional_current_user`, and expose shared cookie set/clear helpers
- [ ] T007 [P] Update `CurrentUserResponse` (`email: str | None`, `is_guest: bool`) and `LoginResponse` (`is_guest: bool = False`) in `backend/app/schemas/auth.py`, and add `GuestOnboardingCompleteRequest` (`extra="forbid"`, `client_key` 16–128 chars, `sources`/`interests` max 50) and `GuestOnboardingCompleteResponse` per `contracts/api-contracts.md` §1 in `backend/app/schemas/onboarding.py`
- [ ] T008 Update `backend/app/services/auth.py` and `backend/app/api/auth.py` so `login_user` rejects `User.is_guest` / null `User.password_hash` (`401`), `change_password` rejects `User.is_guest` (`403`), `GET /api/auth/me` returns `is_guest` and clears stale `upivo_session` cookie on `401` when sent, and shared `_set_auth_cookie` helper is reused per `contracts/api-contracts.md` §3
- [ ] T009 [P] Audit and update manual SQLite `CREATE TABLE users` DDL fixtures (adding `User.is_guest`, `User.last_active_at`, `User.guest_client_key_hash`, nullable `User.email`/`User.password_hash` per `data-model.md` §1.1) and `/api/auth/me` JSON assertions across `backend/tests/test_auth.py`, `backend/tests/test_onboarding_initial_run_pipeline.py`, `backend/tests/test_onboarding_initial_run_api.py`, `backend/tests/test_api_security.py`, and `backend/tests/test_005_backend_gaps.py`
- [ ] T010 [P] Update `CurrentUserResponse`, `LoginResponse`, `UserSession` (`UserSession.userId`, `UserSession.email`, `UserSession.isGuest` per `data-model.md` §6.1), and add `GuestOnboardingCompleteRequest`/`GuestOnboardingCompleteResponse` in `frontend/src/types/api.ts`; add `upgradeGuest` in `frontend/src/api/authApi.ts` and `completeGuestOnboarding` in `frontend/src/api/onboardingApi.ts`
- [ ] T011 [P] Update `frontend/src/guest/guestStorage.ts` to store `GuestSandboxState.demoMode`, `GuestSandboxState.draftClientKey` (UUID v4), `GuestSandboxState.sources`, and `GuestSandboxState.interests` (`data-model.md` §6.2), stop treating legacy `onboarded: true` without `demoMode: true` as Demo Mode, and add `upivo_live_guest_hint_v1` read/write/clear helpers
- [ ] T012 Refactor `frontend/src/store/authSlice.ts` and `frontend/src/store/selectors.ts` to the 4-mode model (`AuthState.mode`, `AuthState.guestExpiredNotice` per `data-model.md` §6.1), add `enterDemoMode`, `exitDemoMode`, `completeGuestOnboardingThunk`, `upgradeGuestThunk`, and guest-vs-registered `401` expiry handling, and replace `selectIsGuestMode` with `selectIsDemoMode`, `selectIsLiveGuest`, `selectIsRegisteredUser`, `selectHasServerSession`, and `selectGuestExpiredNotice`
- [ ] T013 [P] Update `frontend/src/store/onboardingSlice.ts` (hydrate `run` from `completeGuestOnboardingThunk.fulfilled`, preserve `run` on `upgradeGuestThunk.fulfilled`, reset on `enterDemoMode`/`exitDemoMode`) and add mode-transition resets (`enterDemoMode`, `exitDemoMode`, `completeGuestOnboardingThunk.fulfilled`, explicitly NOT `upgradeGuestThunk.fulfilled`) in `frontend/src/store/feedSlice.ts`, `frontend/src/store/sourcesSlice.ts`, `frontend/src/store/interestsSlice.ts`, `frontend/src/store/digestsSlice.ts`, and `frontend/src/store/favoritesSlice.ts`
- [ ] T014 Update route guards in `frontend/src/App.tsx` per `contracts/frontend-flow-contract.md` §2 (`RequireSessionOrDemo` redirecting unauthenticated visits to `/`, `RequireRegisteredOnly` redirecting Live Guest to `/profile` on `/settings/password`, `UnauthenticatedOnly` and `RegisterRouteGuard` allowing Live Guest, `WelcomeGuard` checking `demoMode`) and migrate all content pages and hooks from `selectIsGuestMode` / `!session` to `selectIsDemoMode` in `frontend/src/hooks/useBookmarkFlow.ts`, `frontend/src/pages/AppSettingsPage/AppSettingsPage.tsx`, `frontend/src/pages/BreakdownPage/BreakdownPage.tsx`, `frontend/src/pages/ReaderPage/ReaderPage.tsx`, `frontend/src/pages/DigestsPage/DigestsPage.tsx`, `frontend/src/pages/DigestDetailPage/DigestDetailPage.tsx`, `frontend/src/pages/DigestSettingsPage/DigestSettingsPage.tsx`, `frontend/src/pages/CreateDigestPage/CreateDigestPage.tsx`, `frontend/src/pages/DigestGeneratingPage/DigestGeneratingPage.tsx`, `frontend/src/pages/FavoritesPage/FavoritesPage.tsx`, `frontend/src/pages/FolderDetailPage/FolderDetailPage.tsx`, `frontend/src/pages/SourcesPage/SourcesPage.tsx`, `frontend/src/pages/BrokenSourcePage/BrokenSourcePage.tsx`, `frontend/src/pages/InterestsPage/InterestsPage.tsx`, and `frontend/src/pages/EditInterestsPage/EditInterestsPage.tsx`

**Checkpoint**: Schema, core auth/policy, and 4-mode frontend store foundations are ready; user story implementation can proceed.

---

## Phase 3: User Story 1 — Immediate Live Initial Run After Guest Onboarding (Priority: P1) 🎯 MVP

**Goal**: First-time visitors finish onboarding (`/onboarding/sources` → `/onboarding/interests` via «Перейти в ленту» or «Пропустить») and immediately enter a real server-backed live feed with persisted initial-run progress, auto-refresh, shared catalog reuse, and zero scheduled background monitoring.

**Independent Test**: Open app unauthenticated → add ≥1 valid source → complete interests via «Перейти в ленту» or «Пропустить» → verify single `POST /api/onboarding/guest-complete` (`202` + `HttpOnly` cookie), immediate `/feed` arrival with «Первичная синхронизация», mid-run reload persistence, automatic feed refresh preserving filters, and zero scheduled monitoring.

### Tests for User Story 1

- [ ] T015 [P] [US1] Write backend contract and concurrency tests for `POST /api/onboarding/guest-complete` (valid sources + optional interests returning `202` + `HttpOnly` cookie; zero-source direct call recording `UserInitialRun.status="skipped"` and `UserInitialRun.reason_code="no_active_sources"` per `data-model.md` §3.2 with 0 Celery tasks; concurrent same-`client_key` requests within 60s creating ≤1 guest and ≤1 task; invalid source `422` leaving 0 orphan `users`; broker failure marking `failed`/`dispatch_failed`; active guest revisit returning `200` idempotently; read-only `GET /api/feed` & `GET /api/onboarding/initial-run`) in `backend/tests/test_guest_live_onboarding_api.py`

### Implementation for User Story 1

- [ ] T016 [US1] Implement `complete_guest_onboarding` (pre-write Spec 007 source verification & deduplication outside open DB writes, 60s hashed `User.guest_client_key_hash` idempotency check/recovery, atomic transaction creating `User` + `UserSource` + `UserInterest` + `UserInitialRun` respecting `User.is_guest`, `User.last_active_at`, `User.guest_client_key_hash`, `UserInitialRun.status`, `UserInitialRun.reason_code`, `UserInitialRun.generation` per `data-model.md` §1.1 & §3.2, and post-commit `_dispatch_committed_run`) in `backend/app/services/onboarding_initial_run.py`
- [ ] T017 [US1] Wire `POST /api/onboarding/guest-complete` (fail-closed `get_optional_current_user`, `enforce_guest_live_run_policy`, `HttpOnly; SameSite=Lax` cookie issuance with `Settings.guest_retention_days` TTL, `202`/`200`/`401`/`409`/`422`/`429`/`503` responses per `contracts/api-contracts.md` §1) in `backend/app/api/onboarding.py`
- [ ] T018 [US1] Update `frontend/src/pages/OnboardingInterestsPage/OnboardingInterestsPage.tsx` so unauthenticated draft completion («Перейти в ленту» and «Пропустить») guards double-clicks, dispatches `completeGuestOnboardingThunk`, clears local draft and writes `upivo_live_guest_hint_v1` on success, and navigates immediately to `/feed` (while active Live Guest revisit calls idempotent `completeOnboardingThunk`)
- [ ] T019 [P] [US1] Update `frontend/src/pages/FeedPage/FeedPage.tsx` to use `selectIsDemoMode` so Live Guests (`isDemo === false`, `authSession !== null`) hydrate and poll `GET /api/onboarding/initial-run`, auto-refresh preserving active search/filters, and show honest empty-completed state without demo fallback
- [ ] T020 [P] [US1] Add and update frontend tests for US1 guest live completion («Перейти в ленту» and «Пропустить»), double-click guard, live guest `/feed` polling/reload persistence, and filter-preserving refresh in `frontend/src/pages/OnboardingInterestsPage/__tests__/OnboardingInterestsPage.test.tsx`, `frontend/src/pages/FeedPage/__tests__/FeedPage.test.tsx`, and `frontend/src/store/__tests__/onboardingSlice.test.ts`

**Checkpoint**: US1 works end-to-end — unauthenticated visitors trigger a single real initial run and see live analyzed materials on `/feed`.

---

## Phase 4: User Story 2 — Explicit Demo Mode Entry on the Onboarding Sources Screen (Priority: P1) 🎯 MVP

**Goal**: Visitors can opt into zero-cost static Demo Mode directly from `/onboarding/sources` (even with 0 sources added), see a clear Russian demo indicator with 1-tap exit to real source setup or registration, and never see the Demo shortcut during registered onboarding.

**Independent Test**: Open `/onboarding/sources` unauthenticated at 0 sources → verify «Продолжить» is disabled and «Открыть демо без настройки» is enabled → tap Demo button → verify instant `< 1s` arrival on static `/feed` with 0 backend collection/AI/feed calls and clear «Демо-режим» indicator → tap «Настроить источники» → complete real live onboarding.

### Implementation & Tests for User Story 2

- [ ] T021 [US2] Update `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx` to display the dedicated secondary button «Открыть демо без настройки» (enabled at 0 and >0 draft sources, hidden when `session !== null`), enter `enterDemoMode()` skipping `/onboarding/interests` straight to `/feed`, and clear Demo Mode (`exitDemoMode()`) cleanly when re-entering `/onboarding/sources` from Demo Mode per `contracts/frontend-flow-contract.md` §3.2
- [ ] T022 [US2] Add the Russian Demo Mode indicator (`«Демо-режим»` with 1-tap «Настроить источники» and «Создать аккаунт» actions, zero backend feed/initial-run requests) in `frontend/src/pages/FeedPage/FeedPage.tsx`, and implement the Demo Mode profile variant (`«Профиль (демо)»` with «Настроить свои источники» and «Выйти из демо-режима») in `frontend/src/pages/ProfilePage/ProfilePage.tsx` per `contracts/frontend-flow-contract.md` §3.4 & §3.7
- [ ] T023 [P] [US2] Add and update frontend tests verifying Demo Mode button state at 0 sources vs >0 draft sources, hidden button for registered users, zero-API demo `/feed` rendering with no initial-run banner, and 1-tap transition back to real live onboarding in `frontend/src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx`, `frontend/src/pages/FeedPage/__tests__/FeedPage.test.tsx`, and `frontend/src/pages/ProfilePage/__tests__/ProfileAndSettings.test.tsx`

**Checkpoint**: US1 + US2 deliver the full user-requested split (default live initial run + explicit Demo Mode button on onboarding sources).

---

## Phase 5: User Story 3 — Seamless Upgrade from Live Guest Workspace to Registered Account (Priority: P1) 🎯 MVP

**Goal**: Live Guests registering a new account keep their exact workspace (`users.id`, all 11 personal-layer entity types, and active/completed `UserInitialRun`) with zero duplicate runs; Demo Mode registration starts clean with zero migrated demo items; signing into an existing account irreversibly clears guest state without merging.

**Independent Test**: (a) Upgrade active Live Guest both post-run and mid-run via `/register` → verify `POST /api/auth/guest/upgrade` (`200`), same `user_id`, full personal-layer retention, and 0 duplicate runs; (b) register from Demo Mode → verify 0 demo sources migrated and arrival at `/onboarding/sources`; (c) sign into existing account from Live Guest → verify existing workspace untouched and subsequent logout lands on `/`.

### Tests for User Story 3

- [ ] T024 [P] [US3] Write backend contract and negative tests for `POST /api/auth/guest/upgrade` (in-place upgrade preserving `users.id`, sources, interests, bookmarks, folders, reactions, digests, and active/completed `UserInitialRun` with 0 duplicate Celery tasks; `409` on duplicate email keeping guest workspace intact; `409` if called by already-registered user; `401` on missing/expired guest; `POST /api/auth/login` replacing guest cookie without modifying existing account) in `backend/tests/test_guest_live_onboarding_api.py`

### Implementation for User Story 3

- [ ] T025 [US3] Implement `upgrade_guest_account` (row-locked `FOR UPDATE` in-place transition setting `User.email`, `User.password_hash`, `User.is_guest = False`, `User.guest_client_key_hash = None`, `updated_at = now` per `data-model.md` §1.1) in `backend/app/services/auth.py` and expose `POST /api/auth/guest/upgrade` (setting fresh `HttpOnly; SameSite=Lax` cookie and returning `LoginResponse` per `contracts/api-contracts.md` §2) in `backend/app/api/auth.py`
- [ ] T026 [US3] Update `frontend/src/pages/RegisterPage/RegisterPage.tsx` to distinguish all 3 entry origins (Live Guest → `upgradeGuestThunk` landing on `/feed` without calling `completeOnboardingThunk`; Blocked Draft → `registerThunk({ migrateGuest: true })` + `completeOnboardingThunk`; Demo Mode / Fresh → `registerThunk({ migrateGuest: false })` discarding demo state and navigating to `/onboarding/sources`), and update Live Guest Profile upgrade card + live server counts in `frontend/src/pages/ProfilePage/ProfilePage.tsx` per `contracts/frontend-flow-contract.md` §3.5 & §3.7
- [ ] T027 [P] [US3] Update and extend frontend tests for Live Guest in-place upgrade (completed & mid-run, preserving `onboardingSlice.run` with 0 `/api/onboarding/complete` calls), Blocked Draft migration + initial run, Demo Mode clean registration (0 demo sources migrated), and existing-account sign-in clearing `upivo_live_guest_hint_v1` in `frontend/src/pages/RegisterPage/__tests__/RegisterPage.test.tsx`, `frontend/src/pages/LoginPage/__tests__/LoginPage.test.tsx`, and `frontend/src/store/__tests__/authSlice.test.ts`

**Checkpoint**: All three P1 user stories (US1, US2, US3) are complete and independently verified.

---

## Phase 6: User Story 4 — Abuse Prevention, Isolation, Cost Control, Expiry & Cleanup (Priority: P2)

**Goal**: Enforce strict cross-workspace isolation, fail-closed guest expiry, configurable pause/IP rate limits on both initial completion and manual retries, explicit Live Guest exit/reset, and maintenance-only periodic cleanup of expired unclaimed guests without ever deleting shared catalog rows or enabling scheduled collection/AI.

**Independent Test**: Trigger pause (`503`) and IP rate limit (`429` + `Retry-After`) on `guest-complete` and guest `initial-run/retry` (asserting 0 DB writes / 0 tasks and Russian recovery UI); test cross-workspace `403`, invalid/expired `401` + stale cookie clear + `/` redirect with notice, Live Guest exit/reset `ConfirmDialog` (`DELETE /api/auth/me`), and `guests.cleanup_expired` preserving shared catalog rows while `SCHEDULED_PIPELINE_ENABLED=false` stays off.

### Critical-Risk Security, Concurrency & Cleanup Tests for User Story 4

- [ ] T028 [P] [US4] Write critical-risk backend security and abuse-control negative tests covering: fail-closed `401` on invalid/expired cookie/Bearer and expired `User.last_active_at` (even with valid JWT `exp`) + stale cookie clear on `GET /api/auth/me`; cross-workspace `403` across sources/interests/feed/digests; `POST /api/auth/login` `401` and `POST /api/auth/change-password` `403` for `User.is_guest=True`; DB `CHECK` `ck_users_guest_credentials` constraint enforcement and multiple `NULL` `User.email` rows vs non-null duplicate `409`; `client_key` replay `409` outside 60s window (never minting cookie); `Settings.guest_live_runs_enabled=False` (`503`) and `Settings.guest_live_run_ip_rate_limit_per_window > 0` (`429` + `Retry-After` + `TRUSTED_PROXY_CIDRS` anti-spoofing) leaving 0 DB rows & 0 Celery dispatches on `guest-complete` and unchanged `UserInitialRun.manual_retry_count` & `UserInitialRun.generation` on guest `initial-run/retry` in `backend/tests/test_guest_live_onboarding_api.py` and `backend/tests/test_auth.py`
- [ ] T029 [P] [US4] Write maintenance cleanup and Beat schedule isolation tests verifying `guests.cleanup_expired` deletes all 11 personal-layer tables + `users` row for expired unclaimed guests while preserving 100% of shared `sources`, `feed_items`, `content_clusters`, `community_opinion_summaries`, active guests, and registered/upgraded users, and updating Beat assertions so `SCHEDULED_PIPELINE_ENABLED=false` never schedules `pipeline.run_scheduled` or `comments.refresh_staged` while `guests-cleanup-expired` is gated strictly by `Settings.guest_cleanup_enabled` in `backend/tests/test_guest_cleanup_worker.py` and `backend/tests/test_workers_scheduled.py`

### Implementation & Frontend Tests for User Story 4

- [ ] T030 [US4] Enforce `enforce_guest_live_run_policy` on guest manual retries in `backend/app/api/onboarding.py` (`retry_initial_run_route`, switching dependency to `get_current_user` + `request: Request`, checking pause `503` and retry eligibility before consuming IP rate-limit quota and before mutating `UserInitialRun.manual_retry_count` or `UserInitialRun.generation` per `contracts/api-contracts.md` §3.6)
- [ ] T031 [US4] Implement `cleanup_expired_guests` (using `Settings.guest_retention_days` & `Settings.guest_cleanup_batch_size`, `FOR UPDATE SKIP LOCKED` concurrent-upgrade safety, and reusing `delete_user_account`) in `backend/app/services/auth.py`, register maintenance-only task `guests.cleanup_expired` (zero collector/AI imports) in `backend/app/workers/tasks.py`, and wire `guests-cleanup-expired` gated by `Settings.guest_cleanup_enabled` & `Settings.guest_cleanup_interval_seconds` in `backend/app/workers/celery_app.py`
- [ ] T032 [US4] Implement blocked-onboarding recovery card (`429`/`503` keeping draft intact with «Создать аккаунт», «Войти», «Открыть демо») in `frontend/src/pages/OnboardingInterestsPage/OnboardingInterestsPage.tsx`, Live Guest destructive exit/reset row (`«Выйти и сбросить гостевые данные»` + `ConfirmDialog` → `DELETE /api/auth/me`) in `frontend/src/pages/ProfilePage/ProfilePage.tsx`, and expired Live Guest notice banner (`«Гостевая сессия истекла — настройте источники заново или войдите в аккаунт»`) in `frontend/src/pages/WelcomePage/WelcomePage.tsx` per `contracts/frontend-flow-contract.md` §3
- [ ] T033 [P] [US4] Add frontend tests for blocked `429`/`503` recovery (and «Создать аккаунт» carrying draft to `/register`), Live Guest exit/reset confirmation dialog (`DELETE /api/auth/me`), expired Live Guest boot and mid-use `401` routing cleanly to `/` with notice (zero error loop), direct unauthenticated `/feed` redirect to `/`, and `/settings/password` Live Guest redirect to `/profile` in `frontend/src/__tests__/App.test.tsx`, `frontend/src/pages/OnboardingInterestsPage/__tests__/OnboardingInterestsPage.test.tsx`, `frontend/src/pages/ProfilePage/__tests__/ProfileAndSettings.test.tsx`, and `frontend/src/store/__tests__/selectors.test.ts`

**Checkpoint**: All abuse-prevention, isolation, TTL expiry, and cleanup invariants are implemented and verified.

---

## Phase 7: Polish, Documentation Sync & Full Verification

**Purpose**: Synchronize design documentation and env templates, then run the full repository verification suite from `quickstart.md`.

- [ ] T034 [P] Synchronize `docs/DESIGN.md` with the approved «Гостевой режим» vs «Демо-режим» glossary terms and updated states for `Приветствие`, `Источники (гость)`, `Интересы и темы (гость)`, `Лента и поиск`, `Профиль (гость)` / `Профиль (демо)` per `contracts/frontend-flow-contract.md` §4
- [ ] T035 [P] Document optional `GUEST_LIVE_RUNS_ENABLED`, `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW`, `GUEST_LIVE_RUN_IP_RATE_WINDOW_SECONDS`, `GUEST_RETENTION_DAYS`, and `GUEST_CLEANUP_ENABLED` defaults in `.env.example` and `.env.prod.example`
- [ ] T036 Run full verification gates per `quickstart.md`: PostgreSQL migration checks (`uv run alembic upgrade head`, `uv run alembic check`, downgrade/upgrade round-trip), backend checks (`uv run ruff check .`, `uv run pytest` from `backend/`), and frontend checks (`npm run typecheck`, `npm run lint`, `npm test`, `npm run build` from `frontend/`)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)** → **Phase 2 (Foundational)** → **Phases 3–6 (User Stories US1–US4)** → **Phase 7 (Polish)**.
- Backend and frontend foundational tracks (`T005–T009` vs `T010–T014`) have zero file overlap and can execute **in parallel**.
- **US1 (`Phase 3`)**, **US2 (`Phase 4`)**, **US3 (`Phase 5`)**, and **US4 (`Phase 6`)** depend only on Phase 2 completion (with minor UI composition on shared pages `OnboardingInterestsPage`, `FeedPage`, `ProfilePage` sequenced cleanly inside Batch 4 below).

### Suggested MVP Scope

- **Minimum Deliverable for Closed Defense**: Phases 1–5 (`T001–T027`, covering `US1`, `US2`, `US3`) plus the core security/isolation & pause/rate-limit guardrails in Phase 6 (`T028–T033`) and Phase 7 verification (`T034–T036`). Because `US4` protects the newly opened public endpoint (`ADR-0002` / Constitution Principle III `v1.4.0`), **all 36 tasks MUST complete before PR merge**; `US1` alone (`T001–T020`) is the earliest runnable vertical slice for local smoke testing.

---

## Execution Batches & Recommended Delegation

All batches maintain **strictly non-overlapping file boundaries** so parallel batches never collide inside the worktree. Model assignments follow the global model allowlist (`Gemini Helium (Medium)`, `Gemini Helium (High)`, `Gemini Neon (Medium)`).

> **Pre-Batch Prerequisite (Main / Orchestrator)**: Commit/write approved `docs/adr/0002-anonymous-live-guest-workspaces-and-initial-run.md` and `.specify/memory/constitution.md` (`v1.4.0`) before launching Batch 1.

| Batch | Tasks | Non-Overlapping Scope | Parallelism | Role & Model Tier | Main Verification Gate |
|---|---|---|---|---|---|
| **Batch 1** | `T001–T008`, `T016`, `T025`, `T031` | Backend config, `User` model + Alembic `0020_guest_workspaces`, core auth TTL/cookies, `guest_policy.py`, schemas, services (`auth`, `onboarding_initial_run`, `collect`, `pipeline/run`), Celery `guests.cleanup_expired` | Sequential foundation (can run **in parallel with Batch 3**) | `fast-executor` (`Gemini Helium (High)` — critical-risk auth, DB `CHECK`, concurrency & cleanup) | `uv run alembic upgrade head`, `uv run alembic check`, downgrade round-trip, `uv run ruff check .` |
| **Batch 2** | `T009`, `T015`, `T017`, `T024`, `T028–T030` | Backend API routers (`api/auth.py`, `api/onboarding.py`) + existing SQLite DDL test updates + full new backend contract/security/concurrency/cleanup test suites (`backend/tests/**`) | After Batch 1 (**parallel with Batch 3 / Batch 4**) | `fast-executor` (`Gemini Helium (High)` — critical-risk negative tests & fail-closed routes) | `uv run ruff check . && uv run pytest` (all green incl. negative & concurrency tests) |
| **Batch 3** | `T010–T014` | Frontend API types/clients, `guestStorage.ts`, 4-mode `authSlice`/`selectors`, all domain slice resets, `App.tsx` route guards, and `selectIsDemoMode` swap across 14 content pages + `AppSettingsPage` + `useBookmarkFlow` | **Parallel with Batch 1 / Batch 2** (zero backend overlap) | `fast-executor` (`Gemini Helium (Medium)`) | `npm run typecheck && npm run lint` |
| **Batch 4** | `T018–T023`, `T026–T027`, `T032–T033` | Frontend UI flows (`WelcomePage`, `OnboardingSourcesPage`, `OnboardingInterestsPage`, `FeedPage`, `RegisterPage`, `ProfilePage`) + all frontend Vitest suites | After Batch 3 (**parallel with Batch 2**) | `fast-executor` (`Gemini Helium (Medium)`) | `npm run typecheck && npm run lint && npm test && npm run build` |
| **Batch 5** | `T034–T036` | `docs/DESIGN.md` sync, `.env.example` & `.env.prod.example` updates, full end-to-end verification run (`quickstart.md`) | After Batches 2 & 4 | `fast-executor` (`Gemini Helium (Medium)`) | Full backend (`alembic` + `ruff` + `pytest`) + frontend (`typecheck` + `lint` + `test` + `build`) green |
| **Final Gate** | Critical-risk code & invariant review | Full diff review against `spec.md`, `ADR-0002`, Constitution `v1.4.0`, and all 6 mandatory security/concurrency invariant groups | After Batch 5 (mandatory before PR/merge) | Fresh `reviewer` (`Gemini Neon (Medium)` — per global model allowlist) | `PASS` verdict with verified command outputs & zero security/isolation gaps |
