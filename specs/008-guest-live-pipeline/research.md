# Phase 0 Research: Immediate Live Initial Run for Guests & Explicit Demo Mode

**Feature**: `008-guest-live-pipeline` | **Date**: 2026-12-21 | **Spec**: [`spec.md`](./spec.md)

This document resolves all architectural unknowns identified during planning, grounded in the verified codebase at branch `feat/008-guest-live-pipeline`.

---

## Decision 1: Unified `users` Table with In-Place Guest Upgrade vs Separate Guest Workspace Tables

- **Decision**: Extend the existing `users` table (`backend/app/models/user.py`) with explicit guest workspace columns (`is_guest`, nullable `email`, nullable `password_hash`, `last_active_at`, `guest_client_key_hash`) enforced by a database `CHECK` constraint (`ck_users_guest_credentials`), and upgrade active Live Guests **in place** via a dedicated authenticated endpoint `POST /api/auth/guest/upgrade` (keeping `POST /api/auth/register` pure for fresh account creation).
- **Rationale**:
  1. **Zero-duplication full feature parity (FR-005)**: All 11 personal-layer tables (`user_sources`, `user_interests`, `user_item_scores`, `feedback`, `favorites`, `folders`, `feed_item_folders`, `digests`, `digest_items`, `user_digest_settings`, `user_initial_runs`) and all existing REST routers (`/api/feed`, `/api/users/{user_id}/*`, `/api/favorites`, `/api/digests`, `/api/onboarding/*`) already key off `users.id` via `get_current_user_id` / `require_same_user`. A Live Guest gets identical server-backed behavior with zero shadow routes.
  2. **Race-free, copy-free seamless upgrade (FR-009)**: Upgrading an active Live Guest updates the single `users` row (`is_guest = false`, `email = normalized`, `password_hash = scrypt(...)`, `guest_client_key_hash = NULL`) while keeping the **exact same `user.id`**. Every subscription, interest, personal relevance score, reaction, bookmark, folder, thematic digest, and `user_initial_runs` row transfers automatically with zero row copying. Even if `pipeline.run_onboarding_initial_run` is actively executing in Celery for that `user_id`, it finishes cleanly under the upgraded permanent account with zero duplicate initial runs.
  3. **Safe, reusable deletion (FR-011, FR-014)**: `delete_user_account(session, user_id)` (`backend/app/services/auth.py:L111-L171`) already deletes all 11 personal-layer tables in PostgreSQL/SQLite FK-safe order (including resetting `Folder.parent_id = None`) without touching shared `sources`, `feed_items`, `content_clusters`, or `community_opinion_summaries`. Both explicit guest exit (`DELETE /api/auth/me`) and expired-guest batch cleanup reuse it directly.
  4. **Why `POST /api/auth/guest/upgrade` instead of overloading `POST /api/auth/register`**:
     - `POST /api/auth/guest/upgrade` uses `Depends(get_current_user)` (authenticated user-scoped route, no extra public route surface), enforces `user.is_guest == True` (`409 Conflict` if already registered), fails closed with `401` if the guest session expired (preventing an expired guest from silently landing in an empty fresh account), sets a fresh `HttpOnly; SameSite=Lax` cookie, and returns `LoginResponse` in one atomic round-trip (eliminating `partialSignup` failure states).
     - `POST /api/auth/register` remains 100% backward-compatible (no `Set-Cookie`, pure fresh-account creation for Welcome, Demo Mode, and rate-limited/paused onboarding drafts, preserving `backend/tests/test_auth.py:L63`).
  5. **Nullable `email` / `password_hash` impact audit (verified across `backend/app/`)**:
     - `backend/app/models/user.py:L15-L16`: make `email` and `password_hash` nullable; add `is_guest`, `last_active_at`, `guest_client_key_hash`, and `CheckConstraint` guaranteeing `(is_guest = true AND email IS NULL AND password_hash IS NULL AND last_active_at IS NOT NULL) OR (is_guest = false AND email IS NOT NULL AND password_hash IS NOT NULL)`. PostgreSQL and SQLite `UNIQUE` on `email` both allow multiple `NULL` rows natively while blocking duplicate non-null emails.
     - `backend/app/services/auth.py:L81-L86` (`login_user`): guard `if user is None or user.is_guest or not user.password_hash: raise UnknownLoginError(normalized)` so guests can never authenticate via `/api/auth/login`.
     - `backend/app/services/auth.py:L90-L108` (`change_password`) & `backend/app/api/auth.py:L131-L152`: reject `user.is_guest` explicitly (`GuestPasswordChangeError` → `403 Forbidden`) before calling `verify_password`.
     - `backend/app/schemas/auth.py:L43-L45` (`CurrentUserResponse`) & `backend/app/api/auth.py:L105-L116` (`get_me`): change `email: str | None` and add `is_guest: bool = False`. (`RegisteredUser` and `LoginResponse` remain `email: str` because they only represent registered accounts; `LoginResponse` adds `is_guest: bool = False` for consistency.)
     - `backend/app/services/collect.py:L23,L69` (`UserCollectResult.email`) & `backend/app/pipeline/run.py:L252,L472` (`PipelineResult.email`): widen type annotation to `email: str | None` so `collect_for_user(str(user_id))` invoked by `backend/app/pipeline/onboarding_run.py` handles Live Guests cleanly; handle `email or f"guest#{user_id}"` in CLI formatting (`app/services/__main__.py`, `app/pipeline/__main__.py`).
- **Alternatives considered**:
  - *Separate `guest_workspaces` + `guest_sources` + `guest_interests` + ... shadow tables with copy migration on registration*: Rejected. Requires duplicating 11 tables and every service/endpoint or adding polymorphic FKs everywhere, and introduces complex race conditions when a guest registers while an initial pipeline run is in flight.
  - *Overloading `POST /api/auth/register` to auto-detect a guest cookie*: Rejected. Creates ambiguity if a browser holds a stale/expired cookie or registered cookie during fresh registration, and breaks the existing stateless no-cookie contract of `POST /api/auth/register` (`test_auth.py:L63`).

---

## Decision 2: Atomic Guest Onboarding Completion (`POST /api/onboarding/guest-complete`) & Concurrency Idempotency

- **Decision**: Expose a single public atomic endpoint `POST /api/onboarding/guest-complete` that accepts `{ client_key, sources, interests }`, performs all security/policy/validation checks **before** creating any database row, creates the guest `User` + `UserSource`s + `UserInterest`s + `UserInitialRun` in one PostgreSQL transaction, dispatches at most one Celery `pipeline.run_onboarding_initial_run` task post-commit, and issues a standard HS256 JWT in the `HttpOnly; SameSite=Lax` cookie (`upivo_session`) plus response body (`token`, `user_id`, `is_guest`, `initial_run`).
- **Rationale**:
  1. **Local drafts until final confirmation (FR-001, Edge Case 2)**: During `/onboarding/sources` and `/onboarding/interests`, unauthenticated visitors only call `POST /api/sources/preview` (stateless, Spec 007) and persist draft sources/interests in browser `localStorage` alongside a browser-generated 128-bit+ `client_key` (`crypto.randomUUID()`). Abandoning onboarding or choosing Demo Mode produces zero DB rows.
  2. **Strict pre-write validation & policy ordering (FR-010, FR-012)**:
     - Step 1 (Fail-closed auth check): Inspect cookie/Bearer via `get_optional_current_user`. Invalid/expired credentials → `401` (fail-closed). Already-registered user → `409 Conflict`. Already-active Live Guest → return `200 OK` idempotently with current `InitialRunStatusResponse` (zero new user, zero rate-limit charge, zero new run).
     - Step 2 (Short-window idempotency check by `sha256(client_key)`): Before incrementing rate limits or creating a user, check if an active guest with `guest_client_key_hash == sha256(client_key)` already exists. To prevent session-hijacking via leaked keys, a cookie/session replay without an existing JWT is permitted **only** if `user.is_guest == True` AND `(now - user.created_at) <= 60s` (the concurrent-tab / double-click race window). Outside that 60s window, replaying `client_key` without a valid JWT fails closed with `409 Conflict` (never mints a cookie).
     - Step 3 (Pause & rate-limit gate): Check `GUEST_LIVE_RUNS_ENABLED` (`503` + `code: "guest_live_runs_paused"`) and optional `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW` (`429` + `Retry-After` + `code: "guest_live_run_rate_limited"`). Rejects **before** any DB insert, external verification, or Celery dispatch.
     - Step 4 (Out-of-transaction source verification & deduplication): Parse and verify every submitted source via Spec 007 `parse_source_input` + `verify_and_resolve_source(parsed, actor=GuestIP(client_ip))` (hits 24h Redis preview cache for already-previewed links) and normalize/deduplicate interests (`normalize_interest_text`) **before** inserting `users`. Invalid source input returns `422` / `503` with zero orphan `users` rows.
     - Step 5 (Single atomic DB commit): Insert `User(is_guest=True, ...)`, upsert shared `Source` + `UserSource(enabled=True)`, insert `UserInterest`, and insert `UserInitialRun` (`status="skipped", reason_code="no_active_sources"` when 0 sources per FR-012; `status="queued", generation=1` when `>= 1` source). On `IntegrityError` on `guest_client_key_hash` (true simultaneous multi-tab race), roll back and execute the Step 2 idempotent recovery path so at most one guest and one Celery task are ever created.
     - Step 6 (Post-commit dispatch & cookie): If `status == "queued"`, call existing `_dispatch_committed_run(...)` (`backend/app/services/onboarding_initial_run.py:L467`) so broker failures honestly transition the row to `failed` (`dispatch_failed`). Issue HS256 JWT (`ttl_seconds = guest_retention_days * 86400`), set `HttpOnly; SameSite=Lax` cookie (`Secure` via `effective_auth_cookie_secure`), return `202 Accepted` (if enqueued) or `200 OK` (if skipped/replayed).
  3. **Recovery from blocked state (FR-009, FR-010)**: Because Step 3 rejects without touching `localStorage`, the visitor stays on `/onboarding/interests` with their draft sources & interests intact. Tapping «Создать аккаунт» routes to `/register` with draft migration enabled (`POST /api/auth/register` → `POST /api/auth/login` → `migrateGuestDataToAccount` → `POST /api/onboarding/complete`), creating a permanent account and automatically starting its initial run.
- **Alternatives considered**:
  - *Two-step `POST /api/auth/guest` on Welcome/Sources + sequential `POST /users/{id}/sources` + `POST /api/onboarding/complete`*: Rejected. Violates FR-001 ("draft sources and topics MUST stay local to the browser with zero server-side guest workspace mutations" until onboarding completion), creates orphan guest accounts when visitors abandon or tap Demo Mode, and fails to atomically gate workspace creation behind the rate limit / pause check.
  - *Storing raw `client_key` without a replay window*: Rejected. A leaked `client_key` in logs/DB could mint a guest session indefinitely; hashing (`sha256`) + 60-second replay window closes the takeover gap while fully eliminating double-click and multi-tab races.

---

## Decision 3: Configurable Guest Rate Limiting & Global Pause Policy

- **Decision**: Introduce a dedicated policy helper `backend/app/services/guest_policy.py` reusing `app/core/rate_limit.py` (`check_rate_limit` Redis Lua fixed-window + bounded `OrderedDict` fallback) and `app/core/client_ip.py` (`extract_client_ip` with `TRUSTED_PROXY_CIDRS`). Apply it to **both** `POST /api/onboarding/guest-complete` and guest invocations of `POST /api/onboarding/initial-run/retry`.
- **Rationale**:
  1. **Closed-defense friendly defaults + one-env-var public hardening (FR-010)**:
     - `GUEST_LIVE_RUNS_ENABLED: bool = True` — global kill switch; when `false`, blocks new guest completions and guest manual retries with `503 Service Unavailable` (`code: "guest_live_runs_paused"`) before any DB mutation or task dispatch.
     - `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW: int = 0` (`ge=0`) — `0` disables the per-IP throttle by default for closed-defense demos on shared university/conference Wi-Fi; setting any positive integer (e.g., `3`) immediately activates Redis fixed-window enforcement (`upivo:rl:guest_live_run:ip:{client_ip}`) with `429 Too Many Requests`, `Retry-After` header, and `code: "guest_live_run_rate_limited"`.
     - `GUEST_LIVE_RUN_IP_RATE_WINDOW_SECONDS: int = 3600` (`gt=0`) — configurable window length (default 1 hour).
  2. **Consistent enforcement on manual retries**: `POST /api/onboarding/initial-run/retry` resolves `User` via `get_current_user`. When `user.is_guest` is `True`, it checks eligibility (must be `failed` with remaining retries so stray `409` clicks do not burn rate-limit tokens) and enforces `guest_policy` **before** incrementing `manual_retry_count` or dispatching Celery. Registered users (`is_guest == False`) are never throttled by guest limits.
  3. **Future per-device rate-limiting extension point (Out of Scope now)**: `enforce_guest_live_run_policy(request, settings)` encapsulates actor extraction and bucket checks so a future signed-device-token / device-quota bucket can be added inside that single function without modifying API routes, schemas, or pipeline logic.
- **Alternatives considered**:
  - *Hardcoded restrictive default IP limit (e.g., 2/hour)*: Rejected. Explicitly contradicts FR-010 and `spec.md` Assumptions for closed course defense where multiple evaluators share one NAT IP.
  - *Rate-limiting only `guest-complete` and not `initial-run/retry`*: Rejected. Violates FR-010 ("covering both initial guest runs and their manual retries").

---

## Decision 4: Guest Inactivity Retention, Fail-Closed Expiration & Maintenance-Only Celery Beat Cleanup

- **Decision**:
  1. Track guest activity in `users.last_active_at` (set at creation, refreshed lazily in `app/core/auth.py` at most once per `GUEST_ACTIVITY_TOUCH_INTERVAL_SECONDS = 900` seconds for active guests only — zero extra writes for registered users).
  2. Enforce inactivity expiration **fail-closed** inside `_resolve_user_from_token` (`backend/app/core/auth.py`): if `user.is_guest` and `(user.last_active_at or user.created_at) < now - timedelta(days=settings.guest_retention_days)`, immediately raise `401 Unauthorized` (even if JWT `exp` has not elapsed).
  3. Clear stale invalid/expired `upivo_session` cookie on `GET /api/auth/me` `401` responses (only when the cookie was actually sent in `request.cookies`) so a returning browser with an expired guest cookie never gets trapped in a fail-closed `401` loop on subsequent `POST /api/sources/preview` or `POST /api/onboarding/guest-complete` calls.
  4. Schedule a strictly **maintenance-only** periodic Celery Beat task `guests.cleanup_expired` (`GUEST_CLEANUP_ENABLED=true`, `GUEST_CLEANUP_INTERVAL_SECONDS=3600`, `GUEST_CLEANUP_BATCH_SIZE=100`) that finds expired `users` rows (`is_guest = true AND last_active_at < cutoff`, ordered by `last_active_at ASC`, bounded by batch size) and deletes each via `delete_user_account(session, user_id)` — **never** touching `sources`, `feed_items`, `content_clusters`, or `community_opinion_summaries`, and **never** importing or triggering any collector, AI service, or `run_shared_pipeline`.
- **Rationale**:
  1. **Decoupled from `SCHEDULED_PIPELINE_ENABLED=false` (US-1 AS-5, FR-007, FR-014)**: `build_beat_schedule()` adds `guests-cleanup-expired` when `conf.guest_cleanup_enabled` is `True`, and adds `shared-pipeline` + `comments-refresh-staged` **only** when `conf.scheduled_pipeline_enabled` is `True`. Thus `SCHEDULED_PIPELINE_ENABLED=false` guarantees zero recurring collection or AI runs while automated guest cleanup still operates in the existing `beat` container.
  2. **Safe concurrent upgrade protection during cleanup**: Before deleting an expired candidate `user_id`, cleanup re-verifies inside a row-locked check (`SELECT id FROM users WHERE id = :id AND is_guest = true AND last_active_at < :cutoff FOR UPDATE SKIP LOCKED`) so a guest actively upgrading in the exact same millisecond can never be deleted.
  3. **Existing test updates noted**: `backend/tests/test_workers_scheduled.py:L76` currently asserts `build_beat_schedule(Settings(scheduled_pipeline_enabled=False)) == {}`; update it to assert `SCHEDULED_TASK_NAME` and `COMMENTS_REFRESH_TASK_NAME` are absent when `scheduled_pipeline_enabled=False` (and `{}` when both `scheduled_pipeline_enabled=False` and `guest_cleanup_enabled=False`).
- **Alternatives considered**:
  - *Opportunistic cleanup inside `POST /api/onboarding/guest-complete`*: Rejected. Ties user-facing request latency to bulk personal-table deletes and leaves expired guests in PostgreSQL indefinitely when no new guests onboard.
  - *PostgreSQL `ON DELETE CASCADE` alone*: Rejected. Verified in codebase that `digests`, `user_sources`, and `folders` do **not** declare `ondelete="CASCADE"` on `ForeignKey("users.id")`, and `folders.parent_id` self-FK requires explicit `parent_id = None` reset before deletion — which `delete_user_account` already handles cleanly.

---

## Decision 5: Clean Frontend 4-Mode State Model (Unauthenticated vs Demo Mode vs Live Guest vs Registered)

- **Decision**: Eliminate the overloaded `mode === 'guest'` / `isGuest = !session` idiom and separate **Demo Mode** (static client-side sandbox) from **Live Guest Mode** (real server-backed session with `session.isGuest === true`):
  - `UserSession`: `{ userId: number; email: string | null; isGuest: boolean }`.
  - `AuthMode`: `'idle' | 'loading' | 'authenticated' | 'guest_live' | 'demo' | 'unauthenticated'`.
  - Replace `selectIsGuestMode` with explicit, non-overlapping selectors:
    - `selectIsDemoMode`: `state.auth.mode === 'demo' && !state.auth.session` (used by all 14 content pages, `AppSettingsPage`, and `useBookmarkFlow` — **only** true in explicit Demo Mode!).
    - `selectIsLiveGuest`: `state.auth.mode === 'guest_live' && Boolean(state.auth.session?.isGuest)`.
    - `selectIsRegisteredUser`: `state.auth.mode === 'authenticated' && Boolean(state.auth.session && !state.auth.session.isGuest)`.
    - `selectHasServerSession`: `state.auth.session !== null` (true for both Registered and Live Guest).
  - Separate browser `localStorage` persistence cleanly in `frontend/src/guest/guestStorage.ts`:
    - `upivo_guest_v1`: local onboarding draft (`draftClientKey`, `sources`, `interests`) + Demo Mode sandbox interactions (`demoMode: boolean`, `reactions`, `hiddenKeys`, `folders`, `bookmarks`, `digestSettings`, `deletedDigestIds`). Stop reading legacy `onboarded: true` as auto-demo unless explicitly converted to `demoMode: true` via the Demo Mode button!
    - `upivo_live_guest_hint_v1`: lightweight boolean flag (`"1"`) set when entering/hydrating a Live Guest session and cleared on upgrade, login, logout, or explicit exit/reset — allows `App.tsx` / `checkSessionThunk` to detect an expired Live Guest session on boot `401` and show «Гостевая сессия истекла — настройте источники заново или войдите в аккаунт» on `WelcomePage` without affecting brand-new visitors or registered users!
- **Rationale**:
  1. **Zero accidental demo fallbacks for Live Guests**: Renaming `selectIsGuestMode` → `selectIsDemoMode` makes TypeScript (`tsc --noEmit`) verify every single page/hook callsite at compile time. Every content page (`FeedPage`, `BreakdownPage`, `ReaderPage`, `DigestsPage`, `DigestDetailPage`, `DigestSettingsPage`, `CreateDigestPage`, `DigestGeneratingPage`, `FavoritesPage`, `FolderDetailPage`, `SourcesPage`, `BrokenSourcePage`, `InterestsPage`, `EditInterestsPage`, `AppSettingsPage`, `useBookmarkFlow`) automatically treats Live Guest as a real server-backed session (`isDemo === false`, `session.userId` present) and treats Demo Mode as the isolated static sandbox (`isDemo === true`, zero backend calls).
  2. **Clean slice resets on mode transitions**: Reset all domain slices (`feed`, `sources`, `interests`, `digests`, `favorites`, `onboarding`) on `enterDemoMode`, `exitDemoMode`, `completeGuestOnboardingThunk.fulfilled` (except `onboardingSlice`, which hydrates `action.payload.initialRun` directly!), `loginThunk.fulfilled`, `registerThunk.fulfilled`, `logoutThunk.fulfilled`, `deleteAccountThunk.fulfilled`, and `sessionExpired`. Do **not** reset domain slices or `onboardingSlice` on `upgradeGuestThunk.fulfilled` because `userId` is unchanged and live data / in-flight run status continue seamlessly!
  3. **Fixed route guards (`frontend/src/App.tsx`)**:
     - `UnauthenticatedOnly` (`/login`) and `RegisterRouteGuard` (`/register`) now check `isRegisteredUser` (`session && !session.isGuest`) instead of `Boolean(session)` so Live Guests can navigate to `/register` (upgrade) and `/login` (switch to existing account)!
     - `RequireRegisteredOnly` (`/settings/password`) blocks Live Guests (redirecting to `/profile`) because guests have no password.
     - `RequireSessionOrDemo` redirects unauthenticated direct navigation (e.g., `/feed` with no session and not in Demo Mode) to `/` (`WelcomePage`, satisfying Spec Edge Case 7) instead of `/login`, while registered mid-use `sessionExpiredFlag` still routes to `/session-expired`.
- **Alternatives considered**:
  - *Keeping `selectIsGuestMode` as an alias for demo mode*: Rejected. High risk of confusion between "guest" (Live Guest) and "demo" (static sandbox) across 20+ pages and future PRs.

---

## Decision 6: Governance Gate — Proposed `ADR-0002` & Constitution Principle III (`v1.3.0 → v1.4.0`)

- **Decision**: Require explicit human approval of `docs/adr/0002-anonymous-live-guest-workspaces-and-initial-run.md` and a targeted MINOR amendment to `.specify/memory/constitution.md` Principle III (`v1.3.0 → v1.4.0`) **before** implementation begins.
- **Rationale**: Constitution Principle III (`v1.3.0`) restricts public endpoints to `/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, health checks, and stateless `POST /api/sources/preview`, and `docs/adr/0001-public-rate-limited-source-preview.md` explicitly assumes zero PostgreSQL writes and zero collection/AI runs for unauthenticated callers. Adding public `POST /api/onboarding/guest-complete` (which persists a temporary guest workspace and dispatches one bounded collection+AI run) materially expands Principle III's public boundary and must be recorded explicitly rather than bypassed silently. `ADR-0001` remains `Accepted` (still governing `POST /api/sources/preview`); `ADR-0002` extends it for Live Guest onboarding & lifecycle.
- **Alternatives considered**:
  - *Proceeding without an ADR or constitution amendment*: Rejected. Violates Constitution Governance and `speckit-plan` ADR policy.

---

## Decision 7: `docs/DESIGN.md` Synchronization Scope

- **Decision**: Schedule a documentation sync of `docs/DESIGN.md` (and `docs/PROTOTYPE_FLOWS.md` if applicable) as part of implementation tasks to register the new Russian UI states and copy aligned with the approved glossary:
  1. `Источники (гость)` (`OnboardingSourcesPage`): secondary Demo Mode button («Открыть демо без настройки») enabled at 0 sources; absent for registered users.
  2. `Лента и поиск` (`FeedPage`) in Demo Mode: non-intrusive Russian indicator («Демо-режим») with 1-tap actions «Настроить источники» and «Создать аккаунт».
  3. `Интересы и темы (гость)` (`OnboardingInterestsPage`): blocked/rate-limited/paused inline card with «Создать аккаунт», «Войти», «Открыть демо».
  4. `Профиль (гость)` (`ProfilePage`): Live Guest variant with live server counts, upgrade CTA («Сохраните свою ленту» → «Создать аккаунт» / «Войти»), and destructive action «Выйти и сбросить гостевые данные» + confirmation modal; Demo Mode variant («Профиль (демо)») with «Настроить свои источники» and «Выйти из демо-режима».
  5. `Приветствие` (`WelcomePage`): expired Live Guest notice banner («Гостевая сессия истекла — настройте источники заново или войдите в аккаунт»).
  6. Note that `docs/DESIGN.md` glossary previously lacked a term distinguishing live guest vs demo; add «Демо-режим» (static example preview) vs «Гостевой режим» (temporary live workspace) explicitly while continuing to forbid «Кластер», «Ранжирование», «Умная лента», and raw error codes.
- **Rationale**: Keeps `docs/DESIGN.md` as the durable single source of truth per `AGENTS.md`.
