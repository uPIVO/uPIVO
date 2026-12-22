# Quickstart Validation Guide: Fast First Processed News Card (< 10 Seconds)

**Feature**: `010-fast-first-news-pipeline` | **Date**: 2026-12-22

Use this guide to validate the end-to-end feature after implementation. See [data-model.md](./data-model.md), [contracts/sse-events.md](./contracts/sse-events.md), and [contracts/api-extensions.md](./contracts/api-extensions.md) for exact schemas and invariants.

---

## 1. Prerequisites & Local Environment

From the repository root (`/Users/denis/workspace/uPIVO/.worktrees/010-fast-first-news-pipeline`):

1. Start PostgreSQL, Redis, and verify migrations (zero new migrations for `010`):
   ```bash
   uv run --no-project --python 3.12 start.py --setup
   ```
2. Verify Alembic history is clean:
   ```bash
   cd backend && uv run alembic check
   ```
3. Start backend API + Celery worker (two terminals) and frontend dev server:
   ```bash
   # Terminal 1 (API)
   cd backend && uv run uvicorn app.main:app --reload --port 8000

   # Terminal 2 (Celery worker for personal runs + background enrichment)
   cd backend && uv run celery -A app.workers.celery_app:celery_app worker --loglevel=INFO

   # Terminal 3 (Frontend)
   cd frontend && npm run dev
   ```

---

## 2. Automated Verification Gates

### Backend (from `backend/`)
```bash
uv run ruff check .
uv run pytest
```
Confirm new/updated test suites cover:
- Parallel text-only source sync (zero media/comments on critical path; slow/failing source does not block fast sources; sync connectors offloaded via `to_thread`).
- `SourceQuotaAllocator` fair base share (`floor(ai_limit / N)`) and unused-slot redistribution on empty/failed sources.
- Late-attach clustering preservation (`clustering/persist.py`): late duplicate attaches to existing published cluster/standalone item without invalidating `summary`, `importance_score`, or `UserItemScore`.
- `OpenRouterAdapter` with `reasoning: {"enabled": false}`, tightened `content-summary-v6` prompt validation, `350`-char `feed_lead` overflow guard (max 1 follow-up shortening turn), and persistent `httpx.AsyncClient` reuse.
- Parallel `importance` + `personal_relevance` after `summary`, bounded relevance timeout with graceful degradation (`completed_with_warnings`).
- SSE endpoints (`GET /api/feed/stream`, `GET /api/feed/{item_id}/events`): fail-closed `401` on invalid cookie/unauthenticated, `404` on unsubscribed item, `503` on Redis outage, clean disconnect cleanup.
- Background enrichment task (`enrichment.enrich_content_unit`): downloads images, fetches comments, generates Community Opinion, updates Redis status + publishes `item_enriched`, and isolates failures from `UserInitialRun`/`UserManualRun`.
- Full `006`, `008`, and `009` regression tests (onboarding guard, Demo Mode, guest isolation, 15-min cooldown, 10/day UTC quota, advisory lock retry, read-only feed reads).

### Frontend (from `frontend/`)
```bash
npm run lint
npm run typecheck
npm run test
```
Confirm Vitest suites cover:
- `/feed` SSE `card_ready` auto-insert at top / empty feed (replacing `<FeedSkeleton />`) and buffering behind `«Показать новые (N)»` when scrolled down (`scrollY > 120`) without scroll jump.
- Active search/filter preservation during incremental updates.
- Automatic fallback from SSE to visibility-aware polling on `EventSource` error, and auto-stop on terminal `run_status`.
- `BreakdownPage` (`/item/:id`): clean 0-image render + subtle pending indicator when `enrichment.media === 'pending'` or `opinion === 'pending'`, automatic hydration on `item_enriched`, and graceful indicator cleanup on `failed` / `not_applicable`.
- Mobile viewport layout (`320px` / `390px`), `≥ 44×44px` touch targets, and Russian UI copy aligned with `docs/DESIGN.md`.

---

## 3. End-to-End Live Validation Scenarios

### Scenario A: `< 10 s` Time-to-First-Card (US1 & US2)
1. Complete onboarding (`006`), guest live setup (`008`), or click `Обновить ленту` (`009`) with a mix of fast and slow sources (e.g., Habr + Telegram + YouTube + Reddit).
2. Observe browser Network tab (`GET /api/feed/stream`) and `/feed` UI:
   - **Expected**: First fully processed card (title, concise `feed_lead`, accessible full breakdown, importance, and personal relevance if interests configured) appears in `< 10 s` while progress banner stays active.
   - **Expected**: Backend `app.pipeline.personal_run` log records `first_card_ready_ms < 10000`.
3. Scroll down mid-run as remaining cards arrive:
   - **Expected**: Reading position does not jump; `«Показать новые (N)»` appears; tapping it reveals queued cards.
4. Reload `/feed` mid-run:
   - **Expected**: Already-published cards render immediately from PostgreSQL and active progress banner resumes until terminal status.

### Scenario B: Background Enrichment on Opened Breakdown (US3)
1. Click the first newly arrived card immediately (within 10 s of run start) to open `/item/:id`.
2. **Expected**: Full breakdown renders cleanly with 0 images, zero broken placeholders, and a subtle pending indicator while background enrichment runs.
3. Keep `/item/:id` open without manually refreshing:
   - **Expected**: Images and Community Opinion block appear automatically once `item_enriched` arrives (or pending indicator clears gracefully if `< 3` comments or enrichment fails).

### Scenario C: Summary Quality & Promo-Code Guardrail (US4)
1. Inspect summaries generated for sponsor-heavy posts (e.g., YouTube descriptions containing promo codes) and long Habr articles:
   - **Expected**: Valid JSON with all 3 fields, zero promo-code leaks, concise `feed_lead` (`~220–260` chars target, `≤ 350` chars ceiling without mid-sentence hard truncation).
