# Quickstart & Validation Guide: Guest Live Pipeline & Explicit Demo Mode

**Feature**: `008-guest-live-pipeline` | **Date**: 2026-12-21 | **Spec**: [`spec.md`](./spec.md)

Use this guide after implementation to validate schema migrations, backend APIs, Celery maintenance tasks, frontend flows, and security invariants end to end. See [`data-model.md`](./data-model.md) and [`contracts/`](./contracts/) for exact schemas and copy.

---

## 1. Prerequisites & Local Environment Setup

From the repository / worktree root:

```bash
# Start PostgreSQL + Redis and apply migrations up to 0020_guest_workspaces
uv run --no-project --python 3.12 start.py --setup
```

Verify migration head and schema consistency from `backend/`:

```bash
cd backend
uv run alembic upgrade head
uv run alembic check
# Verify clean downgrade -> upgrade round-trip on a dev/test database
uv run alembic downgrade 0019_user_initial_runs
uv run alembic upgrade head
```

---

## 2. Automated Verification Suites

### Backend (`backend/`)

```bash
cd backend
uv run ruff check .
uv run pytest
```

Targeted feature & security suites (run first during iteration):

```bash
cd backend
uv run pytest \
  tests/test_auth.py \
  tests/test_api_security.py \
  tests/test_workers_scheduled.py \
  tests/test_onboarding_initial_run_api.py \
  tests/test_onboarding_initial_run_pipeline.py \
  tests/test_guest_live_onboarding_api.py \
  tests/test_guest_cleanup_worker.py
```

### Frontend (`frontend/`)

```bash
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```

Targeted frontend flow suites:

```bash
cd frontend
npx vitest run \
  src/__tests__/App.test.tsx \
  src/store/__tests__/authSlice.test.ts \
  src/store/__tests__/onboardingSlice.test.ts \
  src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx \
  src/pages/OnboardingInterestsPage/__tests__/OnboardingInterestsPage.test.tsx \
  src/pages/FeedPage/__tests__/FeedPage.test.tsx \
  src/pages/RegisterPage/__tests__/RegisterPage.test.tsx \
  src/pages/ProfilePage/__tests__/ProfileAndSettings.test.tsx
```

---

## 3. End-to-End Smoke Scenarios (Local Stack)

Start the local stack (API + Celery worker + frontend dev server; ensure `SCHEDULED_PIPELINE_ENABLED=false` in `.env`):

1. **Terminal 1 (API)**: `uv run --no-project --python 3.12 start.py`
2. **Terminal 2 (Worker)**: `cd backend && uv run celery -A app.workers.celery_app:celery_app worker --loglevel=info`
3. **Terminal 3 (Frontend)**: `cd frontend && npm run dev`

### Scenario A — Live Guest Immediate Initial Run (US-1, SC-001, SC-004, SC-006)
1. Open a fresh incognito browser window at `http://localhost:5173/`.
2. Click **«Начать настройку»** → `/onboarding/sources`. Verify **«Продолжить»** is disabled at 0 sources while **«Открыть демо без настройки»** is enabled.
3. Add a reachable public source (e.g., `https://t.me/pg_news` or a verified Habr RSS URL) and click **«Продолжить»**. Verify in DB (`SELECT count(*) FROM users WHERE is_guest = true;`) that **0** guest rows exist yet.
4. Optionally add a topic on `/onboarding/interests` and click **«Перейти в ленту»** (or **«Пропустить»**).
5. Verify:
   - Network shows single `POST /api/onboarding/guest-complete` returning `202 Accepted` and setting `HttpOnly` cookie `upivo_session`.
   - Browser lands immediately on `/feed` showing **«Первичная синхронизация»** within `< 2s`.
   - Reloading `/feed` mid-run restores the persisted server status and keeps polling until terminal state.
   - Upon completion, real analyzed materials appear automatically (preserving any active search/filter) and polling stops.
   - Verify `SCHEDULED_PIPELINE_ENABLED=false` remains inactive (no `pipeline.run_scheduled` tasks dispatched).
   - Refreshing/filtering `/feed` triggers **0** collection or AI tasks.

### Scenario B — Explicit Demo Mode & Switch to Live Setup (US-2, SC-002)
1. Open a fresh incognito window → **«Начать настройку»** → `/onboarding/sources`.
2. With 0 sources (and repeat once after typing/adding a draft source), click **«Открыть демо без настройки»**.
3. Verify:
   - Instant navigation (`< 1s`) to `/feed` skipping `/onboarding/interests`.
   - **0** calls to `/api/onboarding/guest-complete`, `/api/onboarding/initial-run`, or `/api/feed`; **0** guest rows created in DB.
   - Clear Russian **«Демо-режим»** indicator is visible with **«Настроить источники»** and **«Создать аккаунт»**.
4. Click **«Настроить источники»**, add a real source, finish interests → verify Demo Mode exits cleanly and live initial run executes.

### Scenario C — Seamless Live Guest Upgrade vs Demo Registration vs Existing Sign-In (US-3, SC-003)
1. **Live Guest upgrade**: From an active Live Guest workspace (after adding a bookmark/reaction or while initial run is still running), open `/profile` → **«Создать аккаунт»** → submit email + password.
   - Verify `POST /api/auth/guest/upgrade` returns `200 OK`, keeps the exact same `user_id`, lands directly on `/feed`, retains all sources, interests, bookmarks, reactions, and `user_initial_runs` state, and triggers **0** duplicate initial runs.
2. **Demo Mode registration**: Enter Demo Mode → **«Создать аккаунт»** → register.
   - Verify `POST /api/auth/register` creates a fresh user with **0** demo sources/items migrated and lands on `/onboarding/sources` (without Demo button).
3. **Existing account sign-in**: From an active Live Guest workspace, open `/profile` → **«Войти»** → sign into an existing account.
   - Verify the existing account's workspace is untouched, guest state is cleared, and logging out afterward lands cleanly on `/` (`WelcomePage`), never back inside the previous guest workspace.

### Scenario D — Rate Limit / Global Pause Block & Draft Recovery (US-4, FR-010, SC-005, SC-007)
1. Temporarily set `GUEST_LIVE_RUNS_ENABLED=false` (or `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW=1`) and restart API.
2. Complete guest onboarding up to `/onboarding/interests` and click **«Перейти в ленту»**.
3. Verify:
   - `POST /api/onboarding/guest-complete` returns `503` (`guest_live_runs_paused`) or `429` (`guest_live_run_rate_limited` + `Retry-After`) with **0** new `users` rows and **0** Celery tasks.
   - User stays on `/onboarding/interests` with clear Russian message and **«Создать аккаунт»**, **«Войти»**, **«Открыть демо»**.
4. Click **«Создать аккаунт»** and register → verify local draft sources/interests migrate to the new account and automatically trigger `POST /api/onboarding/complete`.

### Scenario E — Guest Exit/Reset, Session Expiry & Cleanup Safety (FR-011, FR-014, SC-005)
1. **Explicit exit**: In Live Guest `/profile`, click **«Выйти и сбросить гостевые данные»** → confirm dialog → verify `DELETE /api/auth/me` (`204`), redirect to `/`, guest `users` row removed, shared `sources` and `feed_items` intact.
2. **Expired guest session**: Backdate a test guest's `last_active_at` beyond `GUEST_RETENTION_DAYS` (e.g., `-8 days`), reload browser → verify `GET /api/auth/me` returns `401` and clears cookie, app redirects cleanly to `/` showing `«Гостевая сессия истекла — настройте источники заново или войдите в аккаунт»`, and starting onboarding again works with zero error loops.
3. **Cleanup worker**: Run `guests.cleanup_expired` task → verify expired unclaimed guest + personal records are deleted while shared `sources`/`feed_items`/`content_clusters` and active/registered users remain untouched.
