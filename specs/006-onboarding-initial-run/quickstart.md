# Quickstart Validation Guide: One-Time Initial Content Run After Onboarding

**Feature**: `006-onboarding-initial-run`
**Branch**: `feat/006-onboarding-initial-run`
**References**: [`spec.md`](./spec.md) | [`data-model.md`](./data-model.md) | [`contracts/api-contracts.md`](./contracts/api-contracts.md)

## 1. Prerequisites & Environment

Start PostgreSQL + Redis and apply migrations from the repository root:

```bash
uv run --no-project --python 3.12 start.py --setup
```

Verify `SCHEDULED_PIPELINE_ENABLED` remains `false` in `.env` (default in `backend/app/core/config.py`).

## 2. Database Migration Verification

Run from `backend/`:

```bash
uv run alembic upgrade head
uv run alembic check
```

Optional downgrade/re-upgrade check on a disposable dev database:

```bash
uv run alembic downgrade 0018_frontend_mvp_gaps
uv run alembic upgrade head
uv run alembic check
```

Expected outcome: `0019_user_initial_runs` applies cleanly, `alembic check` reports no schema drift, and downgrade removes `user_initial_runs` cleanly.

## 3. Automated Backend Checks

Run from `backend/`:

```bash
uv run ruff check .
uv run pytest
```

Key verification coverage:
- **Schema & account deletion**: `user_initial_runs` uniqueness, check constraints, and cleanup on `DELETE /api/auth/me`.
- **Auth & isolation (negative tests)**: `401` for unauthenticated / invalid-cookie calls to `/api/onboarding/*`; cross-user isolation (User B never sees or triggers User A's run).
- **One-time atomic guard & retry cap (negative tests)**: concurrent/duplicate `POST /api/onboarding/complete` enqueues at most 1 Celery task; `POST /api/onboarding/initial-run/retry` returns `409` for `not_started`, `skipped`, `queued`, `running`, `completed`, `completed_with_warnings`, and after 2 retries; `generation` mismatch rejects zombie worker writes.
- **Celery Beat & pipeline bounds**: `build_beat_schedule()` returns `{}` when `SCHEDULED_PIPELINE_ENABLED=false`; initial run enforces `limit=5` per source and `ai_limit=15` units, reuses already-analyzed shared units with 0 redundant paid AI calls, runs `CommunityOpinionService`, and awaits synchronous `UserRelevanceService` when user interests exist.
- **Honest failures & staleness**: `PipelineLockBusy` triggers bounded backoff retry then `lock_busy_exhausted`; stale `queued`/`running` transitions lazily to `stalled_timeout`; partial source / opinion / relevance failures produce `completed_with_warnings`; full source/AI failure produces `failed`; broker dispatch failure transitions to `dispatch_failed`.
- **Deploy compatibility**: `backend/tests/test_deploy.py` passes with existing `.env.prod` fixture (no new mandatory keys).

## 4. Automated Frontend Checks

Run from `frontend/`:

```bash
npm run typecheck
npm run lint
npm test
npm run build
```

Key verification coverage:
- `OnboardingSourcesPage`: «Продолжить» disabled at 0 sources, enabled after adding 1 source (both authenticated and guest flows), updated empty-state text.
- `OnboardingInterestsPage`: authenticated «Перейти в ленту» and «Пропустить» both trigger `POST /api/onboarding/complete` and navigate to `/feed`; guest flow makes 0 backend requests.
- `RegisterPage`: guest registration with `>= 1` migrated source triggers `POST /api/onboarding/complete`; guest registration with 0 migrated sources (e.g. failed migration) and fresh registration do NOT trigger it.
- `FeedPage`: guest mode makes 0 `/api/onboarding/*` requests; authenticated active run shows «Первичная синхронизация» banner + 4 skeletons (or non-blocking banner over existing shared cards), polls every `3000 ms`, stops polling on terminal state, auto-reloads feed while preserving active search/filter state, renders honest warning/failure/empty-result banners, supports bounded «Повторить», and persists banner dismissal across reloads.

## 5. Manual End-to-End Smoke Flow (Local)

1. Start API (`uv run --no-project --python 3.12 start.py`) and Celery worker (`cd backend && uv run celery -A app.workers.celery_app:celery_app worker --loglevel=INFO`) and frontend (`cd frontend && npm run dev`). Keep Celery Beat stopped or verify `beat_schedule` is empty.
2. Register a brand-new account → verify `/onboarding/sources` disables «Продолжить» until at least 1 source (e.g., Habr or a public Telegram channel) is added.
3. Add 1 source → advance to `/onboarding/interests` → optionally add 1 interest → click «Перейти в ленту».
4. Observe `/feed`:
   - Within `< 2s`, «Первичная синхронизация» banner and 4 loading skeletons appear.
   - Reload browser (`F5`) mid-run → banner persists from server status.
   - Wait for worker completion → feed automatically refreshes and renders real analyzed cards without manual reload; status polling stops in Network tab.
   - Dismiss completion banner and reload (`F5`) → banner stays dismissed and no polling occurs.
5. Navigate manually back to `/onboarding/interests` and click «Перейти в ленту» again → verify `POST /api/onboarding/complete` returns `200 OK` with the existing `completed` status and worker logs 0 new tasks.
6. Verify guest onboarding in an incognito window → confirm 0 requests to `/api/onboarding/*` in Network tab.
