# Implementation Plan: Immediate Live Initial Run for Guests & Explicit Demo Mode

**Branch**: `feat/008-guest-live-pipeline` (Spec Kit feature `008-guest-live-pipeline`) | **Date**: 2026-12-21 | **Spec**: [`spec.md`](./spec.md)

**Input**: Feature specification from `specs/008-guest-live-pipeline/spec.md`

---

## Summary

Replace the static-only guest onboarding flow with a real, bounded, one-time asynchronous collection and AI analysis run for first-time visitors immediately upon finishing onboarding (`/onboarding/interests` via «Перейти в ленту» or «Пропустить»), while introducing an explicit, zero-cost **Demo Mode** button directly on `/onboarding/sources` (enabled even at 0 sources, hidden for registered users). Periodic scheduled background monitoring (`SCHEDULED_PIPELINE_ENABLED=false`) remains disabled by default.

The technical design extends the existing `users` table (forward Alembic migration `0020_guest_workspaces`) with explicit guest workspace columns (`is_guest`, nullable `email`/`password_hash`, `last_active_at`, `guest_client_key_hash`) enforced by a DB `CHECK` constraint (`ck_users_guest_credentials`), introduces one narrow public atomic completion endpoint (`POST /api/onboarding/guest-complete`) guarded by Spec 007 SSRF verification, short-window hashed idempotency, a global pause switch (`GUEST_LIVE_RUNS_ENABLED`), and an optional Redis fixed-window per-IP rate limiter (`GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW`, covering both guest completion and guest manual retries), adds an authenticated in-place upgrade endpoint (`POST /api/auth/guest/upgrade`) that preserves `users.id` and the entire personal layer + in-flight `UserInitialRun` with zero duplicate runs, adds a maintenance-only expired guest cleanup Beat task (`guests.cleanup_expired`) decoupled from `SCHEDULED_PIPELINE_ENABLED`, and refactors frontend auth state into four clean modes (`unauthenticated`, `demo`, `guest_live`, `authenticated`) so every existing page gives Live Guests full server-backed parity while strictly isolating Demo Mode.

---

## Technical Context

**Language/Version**: Python 3.12 (`backend/`, managed by `uv`), TypeScript 5.x strict mode + React 19 (`frontend/`, Vite)

**Primary Dependencies**:
- Backend: FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, Redis 7, Celery 5 / Celery Beat, Pydantic Settings, PyJWT (`HS256`)
- Frontend: React, React Router (`react-router-dom`), Redux Toolkit, `axios` (`withCredentials: true`), Tailwind CSS + `shadcn/ui`, Lucide icons

**Storage**:
- PostgreSQL: evolved `users` table (`0020_guest_workspaces`) + existing 11 personal-layer tables (`user_sources`, `user_interests`, `user_initial_runs`, `user_item_scores`, `feedback`, `favorites`, `folders`, `feed_item_folders`, `digests`, `digest_items`, `user_digest_settings`) referencing shared global catalog (`sources`, `feed_items`, `content_clusters`, `community_opinion_summaries`)
- Redis: Celery broker + existing Spec 007 source verification cache/rate limits + optional guest live-run fixed-window limiter (`upivo:rl:guest_live_run:ip:*`) with bounded in-memory `OrderedDict` fallback
- Browser `localStorage`: `upivo_guest_v1` (local draft + explicit `demoMode` sandbox), `upivo_live_guest_hint_v1` (expired-guest notice detection), `upivo_initial_run_dismissed_v1`, `upivo_feed_cache_v1`

**Testing**:
- Backend: `uv run ruff check .`, `uv run pytest`, `uv run alembic upgrade head`, `uv run alembic check`, downgrade round-trip check
- Frontend: `npm run typecheck` (`tsc --noEmit`), `npm run lint`, `npm test` (Vitest + React Testing Library), `npm run build`

**Target Platform**: Docker Compose stack (`postgres`, `redis`, `migrate`, `api`, `worker`, `beat`, `web`/Caddy) + mobile-first (`390px` shell, `>= 320px` overflow-free, `>= 44x44px` tap targets) web frontend

**Project Type**: Full-stack web application (`backend/` + `frontend/`)

**Performance Goals**:
- `POST /api/onboarding/guest-complete` returns non-blocking `202 Accepted` (or `200 OK` on `skipped`/replay) promptly after cached source validation + single DB commit + Redis enqueue (zero synchronous collection or AI).
- Live guest lands on `/feed` displaying «Первичная синхронизация» within `< 2s` (`SC-001`).
- Demo Mode button on `/onboarding/sources` transitions to static demo `/feed` in `< 1s` with `0` backend collection/AI requests (`SC-002`).
- Guest activity timestamp (`last_active_at`) updates are throttled to `<= 1` write per 15 minutes (`900s`) per active guest (`0` extra queries for registered users).

**Constraints**:
- **Governance gate before implementation**: Requires Denis's explicit approval of proposed `ADR-0002` and targeted Constitution Principle III amendment (`v1.3.0 -> v1.4.0`).
- `SCHEDULED_PIPELINE_ENABLED=false` stays off by default; `pipeline.run_scheduled` and `comments.refresh_staged` remain absent from Celery Beat when disabled.
- Shared pipeline bounds reused (`5` items/source, `15` AI units/run, `2` manual retries, `force=False` shared AI reuse); no restrictive default IP block or guest-only source cap for closed-defense release (`GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW=0` default, `GUEST_LIVE_RUNS_ENABLED=true` default).
- Backward-compatible deployment: all new `Settings` fields have built-in defaults; existing `.env.prod` requires zero mandatory changes.
- Strictly read-only feed/status reads; zero internal error leakage; `docs/DESIGN.md` Russian glossary compliance.

**Scale/Scope**: 1 Alembic migration (`0020_guest_workspaces`), 2 new REST endpoints (`POST /api/onboarding/guest-complete`, `POST /api/auth/guest/upgrade`), 1 small policy service (`guest_policy.py`), 1 maintenance-only Celery task (`guests.cleanup_expired`), targeted auth/onboarding/config updates, frontend 4-mode state refactor (`selectIsGuestMode` -> `selectIsDemoMode` / `selectIsLiveGuest` / `selectIsRegisteredUser`), 6 updated auth/onboarding/profile/feed pages, and `docs/DESIGN.md` sync.

---

## Constitution Check

*GATE: Checked pre-research and re-verified post-design.*

| Principle | Pre-Research | Post-Design | Verification & Notes |
|---|---|---|---|
| **I. Shared Data Model & Layer Boundaries** | PASS | PASS | Live Guests reference shared `sources`, `feed_items`, `content_clusters`, and `community_opinion_summaries` via existing `user_*` personal tables with zero global copies. Read routes (`GET /api/feed`, `GET /api/onboarding/initial-run`) never trigger collection or AI. Cleanup deletes only personal tables + `users` row. |
| **II. Provider-Neutral Connectors & AI Adapters** | PASS | PASS | Reuses Spec 006 `run_onboarding_initial_run` (`collect_for_user`, `run_common_analysis` with `force=False`, `CommunityOpinionService`, `UserRelevanceService`) and Spec 007 `verify_and_resolve_source`. All external network/AI calls execute strictly outside open DB transactions. |
| **III. Security, Auth & Secret Hygiene** | **EXCEPTION REQUIRED** | **CONDITIONAL PASS (Pending ADR-0002 + v1.4.0 Approval)** | Opening public `POST /api/onboarding/guest-complete` expands the public surface beyond `v1.3.0` (`auth`, `health`, stateless `/api/sources/preview`). Design enforces fail-closed dual-mode HS256 JWT (`HttpOnly; SameSite=Lax`), inactivity TTL (`401` + stale cookie clear on `/api/auth/me`), cross-workspace `403`, DB `CHECK` constraint preventing guest login/password abuse, hashed 60s idempotency window (no session takeover), Spec 007 SSRF verification prior to DB writes, and configurable pause (`503`) + per-IP rate limit (`429` + `Retry-After`) covering both initial runs and manual retries. **Implementation MUST wait for approval of ADR-0002 + Constitution `v1.4.0`.** |
| **IV. Migration-Driven Schema Evolution** | PASS | PASS | Forward migration `0020_guest_workspaces.py` (`down_revision = "0019_user_initial_runs"`) authored alongside `app/models/user.py` update; preserves all existing rows (`is_guest = false`); includes manually reviewed guest-cleanup downgrade path; verified via `alembic upgrade head`, downgrade round-trip, and `alembic check`. |
| **V. Verifiable Quality & Honest Failures** | PASS | PASS | Reuses Spec 006 honest failure/warning/lock-backoff/staleness states; blocked (`429`/`503`) guest completion creates 0 DB rows and shows clear Russian recovery actions on screen; expired guests redirect cleanly to `/` without error loops. Mandatory negative & concurrency security test plan locked upfront. |
| **VI. Spec-First Simplicity (YAGNI)** | PASS | PASS | Zero new libraries, zero shadow guest tables, zero WebSockets/SSE, zero premature per-device fingerprinting (clean extension hook in `guest_policy.py` only). Reuses `users`, `user_initial_runs`, `delete_user_account`, `rate_limit.py`, `client_ip.py`, `onboarding_run.py`, and existing `shadcn/ui` primitives. |
| **Language Policy** | PASS | PASS | All Spec Kit docs (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `contracts/*`, `quickstart.md`) authored in English; proposed `ADR-0002`, `docs/DESIGN.md` updates, commit messages, and user-facing copy follow Russian repository rules. |

---

## Proposed Governance Updates (Awaiting Human Approval Before Implementation)

Per Constitution Governance and `speckit-plan` ADR rules, the following two repository governance documents MUST be approved and applied before code implementation starts (not edited during `/speckit-plan`):

### 1. Proposed `docs/adr/0002-anonymous-live-guest-workspaces-and-initial-run.md` (Russian, `Status: Proposed -> Accepted`, extends ADR-0001)
- **Context**: First-time visitors must experience one real bounded collection + AI run immediately after guest onboarding without mandatory upfront registration, while keeping Demo Mode as an explicit opt-in zero-cost button on `/onboarding/sources`. `ADR-0001` and Constitution Principle III (`v1.3.0`) assumed zero DB writes and zero collection/AI for unauthenticated callers.
- **Decision**:
  1. **Unified `users` guest representation**: Add `is_guest`, nullable `email`/`password_hash`, mandatory guest `last_active_at`, and hashed 60s idempotency `guest_client_key_hash` with DB `CHECK` constraint (`ck_users_guest_credentials`), plus authenticated in-place upgrade `POST /api/auth/guest/upgrade` (preserving `users.id`, personal layer, and in-flight `UserInitialRun`).
  2. **Single narrow public write endpoint**: Open `POST /api/onboarding/guest-complete` under strict pre-write gates: fail-closed auth check, 60s hashed idempotency check (no takeover outside window), `GUEST_LIVE_RUNS_ENABLED` pause switch (`503`), optional `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW` (`429` + `Retry-After` honoring `TRUSTED_PROXY_CIDRS`), and Spec 007 SSRF-protected source verification before any DB write.
  3. **Strict guest isolation & lifecycle**: Standard HS256 JWT (`HttpOnly; SameSite=Lax` primary fail-closed cookie, Bearer fallback), cross-workspace `403`, `/api/auth/login` `401` and `/api/auth/change-password` `403` for `is_guest=true`, inactivity expiry (`GUEST_RETENTION_DAYS=7`) enforced fail-closed with `401` + stale cookie clear on `/api/auth/me`, and maintenance-only Celery Beat cleanup (`guests.cleanup_expired`) reusing `delete_user_account` without touching shared catalog rows or enabling `SCHEDULED_PIPELINE_ENABLED`.
  4. **Closed-defense vs public-launch controls**: Closed-defense defaults (`GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW=0`, `GUEST_LIVE_RUNS_ENABLED=true`, shared 5/15/2 bounds); before any open-internet launch, operators MUST enable `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW > 0` + `TRUSTED_PROXY_CIDRS` and may add per-device quotas inside `guest_policy.py`.
- **Consequences**: Expands public outbound/AI trigger surface to one tightly controlled endpoint; requires maintaining full critical-risk negative tests (listed below) on every change. `ADR-0001` remains `Accepted` for `POST /api/sources/preview`.

### 2. Proposed `.specify/memory/constitution.md` Principle III Amendment (`v1.3.0 -> v1.4.0`, MINOR bump)
- Add `POST /api/onboarding/guest-complete` to the narrow public endpoint allowlist alongside `/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, health endpoints, and `POST /api/sources/preview`.
- Codify mandatory security invariants directly in Principle III:
  - `POST /api/onboarding/guest-complete` MUST validate sources via Spec 007 SSRF protections prior to DB persistence, enforce atomic one-time execution (`UNIQUE(user_id)` + short-window hashed idempotency key), enforce configurable pause (`GUEST_LIVE_RUNS_ENABLED`) and optional per-IP rate limiting (`429` + `Retry-After`, covering both initial completion and guest manual retries) before DB writes or task dispatch, reuse shared per-run bounds (`5/15/2`) and shared catalog deduplication, and MUST NOT activate `SCHEDULED_PIPELINE_ENABLED`.
  - Anonymous guest workspaces (`users.is_guest = true`) MUST enforce the same fail-closed dual-mode HS256 JWT and token-owner `401`/`403` isolation, DB-level credential integrity (`CHECK` constraint), prohibition of `/api/auth/login` and `/api/auth/change-password`, fail-closed inactivity expiration (`GUEST_RETENTION_DAYS`), and maintenance-only personal-layer cleanup (`guests.cleanup_expired`) that never deletes shared catalog rows or triggers collection/AI.

---

## Project Structure

### Documentation (this feature)

```text
specs/008-guest-live-pipeline/
├── spec.md                              # Approved feature specification
├── plan.md                              # This file (/speckit-plan output)
├── research.md                          # Phase 0 architectural decisions & nullable-field audit
├── data-model.md                        # Phase 1 DB migration 0020, lifecycle, config & frontend store
├── quickstart.md                        # Phase 1 validation & smoke-test guide
├── contracts/
│   ├── api-contracts.md                 # Phase 1 REST API & maintenance worker contracts
│   └── frontend-flow-contract.md        # Phase 1 4-mode frontend state, route guards, UI copy & DESIGN.md sync
└── tasks.md                             # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
docs/
├── adr/
│   └── 0002-anonymous-live-guest-workspaces-and-initial-run.md  # NEW (after approval): ADR-0002
└── DESIGN.md                                                    # UPDATE: Demo Mode vs Live Guest glossary & screens

.specify/memory/
└── constitution.md                                              # UPDATE (after approval): Principle III v1.4.0

backend/
├── alembic/versions/
│   └── 0020_guest_workspaces.py                 # NEW: users.is_guest, nullable email/password_hash, last_active_at, guest_client_key_hash, CHECK/UNIQUE/INDEX
├── app/
│   ├── core/
│   │   ├── config.py                            # UPDATE: GUEST_LIVE_RUNS_ENABLED, GUEST_LIVE_RUN_IP_RATE_LIMIT_*, GUEST_RETENTION_DAYS, GUEST_CLEANUP_*
│   │   └── auth.py                              # UPDATE: guest inactivity TTL fail-closed 401, throttled last_active_at touch, get_optional_current_user, cookie helper
│   ├── models/
│   │   └── user.py                              # UPDATE: is_guest, nullable email/password_hash, last_active_at, guest_client_key_hash, ck_users_guest_credentials
│   ├── schemas/
│   │   ├── auth.py                              # UPDATE: CurrentUserResponse(email: str | None, is_guest: bool), LoginResponse(is_guest: bool = False)
│   │   └── onboarding.py                        # UPDATE: GuestOnboardingCompleteRequest, GuestOnboardingCompleteResponse
│   ├── services/
│   │   ├── auth.py                              # UPDATE: guard login_user/change_password on is_guest, add upgrade_guest_account & cleanup_expired_guests
│   │   ├── guest_policy.py                      # NEW: enforce_guest_live_run_policy (pause 503 + optional Redis IP rate limit 429; future per-device hook)
│   │   ├── onboarding_initial_run.py            # UPDATE: complete_guest_onboarding (atomic source verify -> create guest + links + interests + run -> dispatch)
│   │   ├── collect.py                           # UPDATE: UserCollectResult.email: str | None
│   │   └── __main__.py                          # UPDATE: safe formatting when email is None
│   ├── pipeline/
│   │   ├── run.py                               # UPDATE: PipelineResult.email: str | None
│   │   └── __main__.py                          # UPDATE: safe formatting when email is None
│   ├── workers/
│   │   ├── celery_app.py                        # UPDATE: add maintenance-only guests-cleanup-expired schedule gated by guest_cleanup_enabled
│   │   └── tasks.py                             # UPDATE: add guests.cleanup_expired task (zero collector/AI imports)
│   └── api/
│       ├── auth.py                              # UPDATE: POST /api/auth/guest/upgrade, GET /api/auth/me (is_guest + stale cookie clear on 401), 403 change-password for guest, shared _set_auth_cookie
│       └── onboarding.py                        # UPDATE: POST /api/onboarding/guest-complete, enforce guest_policy on guest POST /api/onboarding/initial-run/retry
└── tests/
    ├── test_auth.py                             # UPDATE: users DDL with new columns + is_guest in /me + guest login/change-password negative tests
    ├── test_workers_scheduled.py                # UPDATE: assert scheduled pipeline tasks absent when SCHEDULED_PIPELINE_ENABLED=false; guests cleanup independent
    ├── test_guest_live_onboarding_api.py        # NEW: full security, concurrency, idempotency, pause/rate-limit, upgrade, expiry, isolation & 0-source tests
    └── test_guest_cleanup_worker.py             # NEW: TTL retention cleanup deletes personal layer only, skips active/registered/upgraded users, preserves shared catalog

frontend/
└── src/
    ├── types/
    │   └── api.ts                               # UPDATE: CurrentUserResponse (email: string | null, is_guest), UserSession (isGuest), GuestOnboardingCompleteRequest/Response
    ├── api/
    │   ├── authApi.ts                           # UPDATE: upgradeGuest(payload, signal)
    │   └── onboardingApi.ts                     # UPDATE: completeGuestOnboarding(payload, signal)
    ├── guest/
    │   ├── guestStorage.ts                      # UPDATE: demoMode flag, draftClientKey (UUID), liveGuestHint helpers, legacy onboarded handling
    │   └── guestMigration.ts                    # KEEP: reused for blocked-draft registration recovery
    ├── store/
    │   ├── authSlice.ts                         # UPDATE: 4-mode AuthMode, guestExpiredNotice, enterDemoMode/exitDemoMode, completeGuestOnboardingThunk, upgradeGuestThunk, guest expiry handling
    │   ├── selectors.ts                         # UPDATE: replace selectIsGuestMode with selectIsDemoMode, add selectIsLiveGuest, selectIsRegisteredUser, selectHasServerSession, selectGuestExpiredNotice
    │   ├── onboardingSlice.ts                   # UPDATE: hydrate run from completeGuestOnboardingThunk.fulfilled; preserve run on upgradeGuestThunk.fulfilled; reset on enterDemoMode/exitDemoMode
    │   ├── feedSlice.ts                         # UPDATE: reset on enterDemoMode, exitDemoMode, completeGuestOnboardingThunk.fulfilled (NOT on upgradeGuestThunk.fulfilled)
    │   ├── sourcesSlice.ts                      # UPDATE: same mode-transition resets
    │   ├── interestsSlice.ts                    # UPDATE: same mode-transition resets
    │   ├── digestsSlice.ts                      # UPDATE: same mode-transition resets
    │   └── favoritesSlice.ts                    # UPDATE: same mode-transition resets
    ├── App.tsx                                  # UPDATE: RequireSessionOrDemo (redirect unauth -> /), RequireRegisteredOnly (/settings/password), UnauthenticatedOnly & RegisterRouteGuard allow Live Guest, WelcomeGuard uses demoMode
    ├── hooks/
    │   └── useBookmarkFlow.ts                   # UPDATE: parameter rename isDemo for clarity
    └── pages/
        ├── WelcomePage/WelcomePage.tsx          # UPDATE: display guestExpiredNotice banner
        ├── OnboardingSourcesPage/               # UPDATE: add "Открыть демо без настройки" button (hidden for registered); exit demo on entry
        ├── OnboardingInterestsPage/             # UPDATE: call completeGuestOnboardingThunk for drafts + blocked 429/503 recovery card
        ├── FeedPage/FeedPage.tsx                # UPDATE: selectIsDemoMode + Russian "Демо-режим" banner with 1-tap exit/register; Live Guest uses full live pipeline
        ├── RegisterPage/RegisterPage.tsx        # UPDATE: 3 origins (Live Guest -> upgradeGuestThunk; Blocked Draft -> register + migrate + initial run; Demo/Fresh -> clean register -> /onboarding/sources)
        ├── ProfilePage/ProfilePage.tsx          # UPDATE: Live Guest (live counts + upgrade CTA + "Выйти и сбросить гостевые данные" ConfirmDialog) vs Demo Mode vs Registered
        ├── AppSettingsPage/AppSettingsPage.tsx  # UPDATE: use selectIsDemoMode instead of !session
        ├── BreakdownPage/BreakdownPage.tsx      # UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── ReaderPage/ReaderPage.tsx            # UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── DigestsPage/DigestsPage.tsx          # UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── DigestDetailPage/DigestDetailPage.tsx# UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── DigestSettingsPage/DigestSettingsPage.tsx # UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── CreateDigestPage/CreateDigestPage.tsx# UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── DigestGeneratingPage/DigestGeneratingPage.tsx # UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── FavoritesPage/FavoritesPage.tsx      # UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── FolderDetailPage/FolderDetailPage.tsx# UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── SourcesPage/SourcesPage.tsx          # UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── BrokenSourcePage/BrokenSourcePage.tsx# UPDATE: selectIsGuestMode -> selectIsDemoMode
        ├── InterestsPage/InterestsPage.tsx      # UPDATE: selectIsGuestMode -> selectIsDemoMode
        └── EditInterestsPage/EditInterestsPage.tsx # UPDATE: selectIsGuestMode -> selectIsDemoMode

.env.prod.example                                # UPDATE: document optional GUEST_LIVE_RUNS_ENABLED, GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW, GUEST_RETENTION_DAYS
```

**Structure Decision**: Extends the existing monorepo (`backend/app/*`, `frontend/src/*`) strictly inside documented module boundaries. Adds only one small backend helper module (`backend/app/services/guest_policy.py`) and zero new containers, packages, or shadow tables.

---

## Existing Tests Impact

1. **`backend/tests/test_auth.py` (L36-L39, L191, L197)**:
   - Hand-crafted SQLite `CREATE TABLE users` lacks `is_guest`, `last_active_at`, `guest_client_key_hash` — update fixture DDL and update `/api/auth/me` exact JSON assertions to include `"is_guest": False`. (Audit any other tests with manual `CREATE TABLE users`, e.g., `test_onboarding_initial_run_pipeline.py:L46-L51`, `test_onboarding_initial_run_api.py`, `test_api_security.py`, `test_005_backend_gaps.py`, so ORM queries against `User` work cleanly across all SQLite fixtures.)
2. **`backend/tests/test_workers_scheduled.py` (L76, L81-L91)**:
   - Update `build_beat_schedule` assertions: when `scheduled_pipeline_enabled=False`, `SCHEDULED_TASK_NAME` and `COMMENTS_REFRESH_TASK_NAME` are absent while `guests-cleanup-expired` is controlled strictly by `guest_cleanup_enabled`; when both are `False`, `build_beat_schedule(...) == {}`.
3. **`frontend/src/__tests__/App.test.tsx`**:
   - Update unauthenticated direct `/feed` redirect expectation (`/` instead of `/login`, per Spec Edge Case 7) and add tests for Live Guest access to `/register` & `/login`, Live Guest blocked from `/settings/password`, and expired guest notice routing to `/`.
4. **`frontend/src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx` & `OnboardingInterestsPage.test.tsx`**:
   - Update guest onboarding tests for `POST /api/onboarding/guest-complete`, Demo Mode button enabled at 0 sources (and hidden for registered), and blocked `429`/`503` recovery actions.
5. **`frontend/src/pages/RegisterPage/__tests__/RegisterPage.test.tsx`**:
   - Update tests to cover all 3 entry origins: Live Guest in-place upgrade (`POST /api/auth/guest/upgrade`, 0 `/api/onboarding/complete` calls), Blocked Draft migration (`register` + migrate + `/api/onboarding/complete`), and Demo Mode registration (`0` demo items migrated, navigates to `/onboarding/sources`).
6. **`frontend/src/pages/ProfilePage/__tests__/ProfileAndSettings.test.tsx`, `FeedPage.test.tsx`, `store/__tests__/authSlice.test.ts`, `store/__tests__/selectors.test.ts`**:
   - Update `mode: 'guest'` / `selectIsGuestMode` fixtures to `mode: 'demo'` / `selectIsDemoMode`, and add Live Guest coverage (real feed/polling, Demo banner + exit, Live Guest profile reset dialog).

---

## Mandatory Critical-Risk Security & Concurrency Invariants (Lock Before Implementation)

Because this feature touches authentication, anonymous write access, external SSRF/collection triggers, paid AI dispatch, and automated deletion, the following invariants and negative tests are **mandatory gates** before merge (with fresh `reviewer` verification):

1. **Fail-Closed Auth & Stale Cookie Clearance**:
   - Invalid, malformed, tampered, or expired JWT cookie/Bearer on `POST /api/onboarding/guest-complete`, `POST /api/auth/guest/upgrade`, `GET /api/auth/me`, and all user-scoped routes returns `401` (never falls back to Bearer when cookie is present, never falls back to unauthenticated guest).
   - Expired guest inactivity (`last_active_at < now - GUEST_RETENTION_DAYS`) returns `401` even if JWT `exp` has not expired; `GET /api/auth/me` clears the stale `upivo_session` cookie on `401` when cookie was sent.
2. **Strict Cross-Workspace Isolation**:
   - Live Guest A presenting valid credentials cannot read or mutate Live Guest B's or Registered User C's `/api/users/{other_id}/sources`, `/interests`, `/topics`, `/feedback`, `/api/feed?user_id={other_id}`, `/api/digests?user_id={other_id}` → `403 Forbidden`, zero leaked records.
3. **Credential & Privilege Boundaries**:
   - `POST /api/auth/login` rejects any guest row (`is_guest = true` / `password_hash IS NULL`) with `401`.
   - `POST /api/auth/change-password` rejects Live Guest with `403`.
   - DB `CHECK` constraint `ck_users_guest_credentials` rejects inserting a guest with non-null email/password or null `last_active_at`, and rejects a registered user with null email/password or non-null `guest_client_key_hash`.
   - Multiple guest rows (`email IS NULL`) coexist without unique-index collision, while duplicate non-null emails still raise `409 Conflict` on both `/api/auth/register` and `/api/auth/guest/upgrade`.
   - `POST /api/auth/guest/upgrade` returns `409` if called by an already-registered user (`is_guest = false`), and leaves the guest workspace intact if the chosen email is already taken (`409`).
4. **Atomic One-Time Execution & Anti-Takeover Idempotency**:
   - Concurrent `POST /api/onboarding/guest-complete` requests sharing the same `client_key` create **at most 1** guest `users` row and dispatch `pipeline.run_onboarding_initial_run` **at most once**; second request recovers idempotently within the 60s race window.
   - Replaying `client_key` **outside** the 60s window without a valid JWT returns `409 Conflict` and **never** mints a session cookie.
   - Direct `POST /api/onboarding/guest-complete` with `sources: []` persists `UserInitialRun(status="skipped", reason_code="no_active_sources")` with **0** Celery/collector/AI calls.
   - Live Guest revisiting onboarding or editing sources/interests later triggers **0** additional automatic initial runs.
5. **Pre-Write Abuse & Cost Gates (Zero Leak on Block)**:
   - When `GUEST_LIVE_RUNS_ENABLED=false` (`503`) or `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW > 0` is exceeded (`429` + `Retry-After`, respecting `TRUSTED_PROXY_CIDRS` and ignoring spoofed `X-Forwarded-For` from untrusted peers):
     - On `POST /api/onboarding/guest-complete`: **0** `users` rows created, **0** `user_sources`/`user_initial_runs` rows created, **0** external verification calls, **0** Celery dispatches.
     - On guest `POST /api/onboarding/initial-run/retry`: `manual_retry_count` and `generation` remain unchanged, **0** Celery dispatches.
   - Invalid source URL on `POST /api/onboarding/guest-complete` (`422` / `503`) creates **0** orphan `users` rows.
   - Spec 007 SSRF protections remain enforced on all URLs submitted to `POST /api/onboarding/guest-complete`.
6. **Upgrade, Demo & Cleanup Data Integrity**:
   - Upgrading a Live Guest mid-run or post-run preserves `users.id`, all 11 personal-layer entity types, and `UserInitialRun` with **0** duplicate Celery tasks.
   - Entering Demo Mode makes **0** backend collection/AI/feed requests; registering from Demo Mode migrates **0** demo sources/items.
   - `guests.cleanup_expired` and `DELETE /api/auth/me` delete all personal-layer rows of expired/exiting guests while preserving **100%** of shared `sources`, `feed_items`, `content_clusters`, `community_opinion_summaries`, active guests, and registered users — and never invoke collectors, AI, or `run_shared_pipeline`.

---

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| **Constitution Principle III (`v1.3.0`)**: adding public `POST /api/onboarding/guest-complete` that persists a temporary guest workspace and triggers one bounded collection + AI run | Core feature requirement (`spec.md` US-1, FR-001): first-time unauthenticated visitors must immediately experience real analyzed materials from their chosen sources before creating an account. | Keeping guest mode static-only directly contradicts the user request; requiring upfront registration adds mandatory signup friction that the feature explicitly eliminates. Mitigated via proposed `ADR-0002`, Constitution `v1.4.0` amendment, Spec 007 SSRF validation prior to DB writes, hashed 60s idempotency, pause toggle, optional per-IP rate limit, shared 5/15/2 bounds, fail-closed TTL, and automated cleanup. |
