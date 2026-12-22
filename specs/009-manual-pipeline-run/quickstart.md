# Quickstart Validation Guide: Manual Personal Feed Pipeline Run

**Feature**: `009-manual-pipeline-run`
**Date**: 2026-12-21
**Spec**: [`spec.md`](./spec.md) | **Data Model**: [`data-model.md`](./data-model.md) | **Contracts**: [`contracts/api-contracts.md`](./contracts/api-contracts.md)

Use this guide after implementation to verify the feature end-to-end across database migrations, backend API/worker invariants, and frontend UI flows.

---

## 1. Prerequisites & Environment Setup

From the repository root (`/Users/denis/workspace/uPIVO/.worktrees/009-manual-pipeline-run`):

```bash
# 1. Start PostgreSQL and Redis and apply Alembic migrations (including 0020_user_manual_runs)
uv run --no-project --python 3.12 start.py --setup

# 2. Verify schema parity with ORM models
cd backend
uv run alembic upgrade head
uv run alembic check
```

Expected: `alembic upgrade head` reaches `0020_user_manual_runs` cleanly and `alembic check` reports no unmigrated schema changes.

---

## 2. Automated Verification Suites

### Backend Checks (`backend/`)

```bash
cd backend
uv run ruff check .
uv run pytest
```

Key test coverage to verify:
- **Migration & partial unique index**: `uq_user_manual_runs_one_active_per_user` rejects a second concurrent `queued`/`running` row for the same user while allowing multiple historical terminal rows.
- **Trigger & concurrency invariants**: concurrent `POST /api/pipeline/manual-run` requests start at most 1 run and consume at most 1 daily quota slot; `401` on unauthenticated calls; `409` on `active_run` (manual or active onboarding) and `no_active_sources` (0 quota/cooldown consumed); `429` + `Retry-After` on `cooldown` and `daily_limit`.
- **Cooldown & UTC daily quota**: `completed` / `completed_with_warnings` manual or onboarding runs activate the 15-minute cooldown; `failed` runs apply `0s` cooldown (immediate retry allowed) while still counting toward the 10-runs/UTC-day quota; `user_initial_runs` is never mutated by manual-run operations.
- **Shared personal runner**: collects only the requesting user's active sources; reuses shared summaries/importance (`items_reused`); recomputes stale/missing personal relevance scores after interest changes (`scores_updated > 0`) within the 15-unit cap; enforces `failed` vs `completed_with_warnings` boundary (`FR-004`); retries `PipelineLockBusy` with bounded backoff; lazily expires stale runs (`stalled_timeout`); leaves `SCHEDULED_PIPELINE_ENABLED=false` and `build_beat_schedule() == {}`.

### Frontend Checks (`frontend/`)

```bash
cd frontend
npm run lint
npm run typecheck
npm run test
npm run build
```

Key frontend test coverage to verify:
- **Guest mode**: zero requests to `/api/pipeline/manual-run`, manual refresh button hidden.
- **Authenticated lifecycle**: initial status load, trigger -> `queued`/`running` banner + disabled button, `<FeedSkeleton />` when feed is empty, visibility-aware `3000 ms` polling stopping on terminal state, automatic feed reload preserving active search query and filters when `has_updates === true`.
- **Terminal states & away-from-feed marker**: zero-updates notice, partial-warning notice, failure notice with immediate «Повторить» when quota remains, and one-time return notice via `upivo_manual_run_last_seen_v1` per user ID (not repeated after dismissal or reload).
- **Cooldown & daily quota UI**: disabled trigger with local-timezone next-available / `00:00 UTC` reset time, auto re-enabling after cooldown expiry without re-login.
- **Mobile ergonomics**: zero horizontal overflow and `>= 44x44px` tap targets at `320px` and `390px`.

---

## 3. Manual End-to-End Smoke Flow (Local Stack)

Start the backend API, Celery worker (without Celery Beat), and frontend dev server in separate terminals:

```bash
# Terminal 1: FastAPI (from repo root)
uv run --no-project --python 3.12 start.py

# Terminal 2: Celery worker (from backend/)
cd backend && uv run celery -A app.workers.celery_app worker --loglevel=info

# Terminal 3: Frontend (from frontend/)
cd frontend && npm run dev
```

### Walkthrough Checklist

1. **Authenticated manual refresh**:
   - Sign in as a registered user with at least one enabled source.
   - Open `/feed`, click **«Обновить ленту»**.
   - Verify `POST /api/pipeline/manual-run` returns `202 Accepted`, the non-blocking banner appears while existing feed cards stay readable, and `GET /api/pipeline/manual-run` polls every `3s`.
   - Reload the browser mid-run -> active banner and disabled button restore automatically.
   - Wait for completion -> feed reloads automatically (preserving any active search/filters), polling stops, and cooldown countdown appears.
2. **Cooldown & immediate failure retry**:
   - Confirm «Обновить ленту» is disabled during the 15-minute cooldown and displays local next-available time.
   - Confirm a `POST /api/pipeline/manual-run` during cooldown returns `429 Too Many Requests` with `Retry-After`.
   - In a test/dev scenario with an unreachable source (all sources fail -> `failed`), verify `0s` cooldown allows immediate «Повторить» while `daily_runs_used` increments by 1.
3. **Interest-change relevance recomputation**:
   - Edit an interest on `/interests`, return to `/feed`, and trigger a manual refresh (once cooldown allows).
   - Verify `scores_updated > 0` in the completed run response and the feed automatically reloads with refreshed relevance ordering.
4. **Away-from-feed one-time notice**:
   - Trigger a manual refresh, navigate immediately to `/settings`, wait for the worker to finish, then return to `/feed`.
   - Verify the terminal outcome banner appears once; reload `/feed` and verify it does not reappear.
5. **Guest isolation**:
   - Open `/feed` in guest mode -> confirm zero network requests to `/api/pipeline/*` and no refresh button rendered.
6. **Clean shutdown**:
   - Stop services with `uv run --no-project --python 3.12 start.py --stop`.
