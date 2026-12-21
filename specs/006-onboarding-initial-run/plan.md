# Implementation Plan: One-Time Initial Content Run After Onboarding

**Branch**: `feat/006-onboarding-initial-run` (Spec Kit feature `006-onboarding-initial-run`) | **Date**: 2026-12-21 | **Spec**: [`spec.md`](./spec.md)

**Input**: Feature specification from `specs/006-onboarding-initial-run/spec.md`

## Summary

Automatically launch a single, strictly one-time asynchronous initial collection and AI analysis run for newly registered authenticated accounts upon onboarding completion (from `/onboarding/interests` via «Перейти в ленту» or «Пропустить», and from `/register` when migrating guest settings with at least 1 active source) while keeping periodic scheduled background monitoring disabled (`SCHEDULED_PIPELINE_ENABLED=false`, empty Celery Beat schedule).

The technical design introduces a single-row-per-user PostgreSQL state table (`user_initial_runs`, migration `0019_user_initial_runs`) enforcing atomic one-time execution via `UNIQUE(user_id)` + `SELECT ... FOR UPDATE` + monotonic `generation` fencing, three session-authenticated endpoints under `/api/onboarding/*`, an on-demand Celery task (`pipeline.run_onboarding_initial_run`) reusing the shared `PostgresAdvisoryLock`, `collect_for_user`, `_normalize_and_cluster`, source-scoped `run_common_analysis` (defaults: `5` items/source, `15` AI units/run), `CommunityOpinionService`, and synchronous `UserRelevanceService` (when interests exist), plus a dedicated frontend `onboardingSlice` with bounded 3s polling, automatic filter-preserving feed reload, honest warning/failure/retry banners, and `/onboarding/sources` zero-source CTA guard.

## Technical Context

**Language/Version**: Python 3.12 (`backend/`, managed by `uv`), TypeScript 5.x strict mode + React 19 (`frontend/`, Vite)

**Primary Dependencies**:
- Backend: FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, Redis 7, Celery 5, Pydantic Settings
- Frontend: React, React Router (`react-router-dom`), Redux Toolkit, `axios`, Tailwind CSS + `shadcn/ui`, Lucide icons

**Storage**: PostgreSQL (`user_initial_runs` personal-layer table referencing `users.id ON DELETE CASCADE`; shared `sources`, `feed_items`, `content_clusters`, `community_opinion_summaries`, `user_item_scores`); Redis (Celery broker); browser `localStorage` (`upivo_initial_run_dismissed_v1` for terminal banner dismissal)

**Testing**:
- Backend: `pytest` (isolated in-memory SQLite + PostgreSQL migration checks via `alembic upgrade head` / `alembic check`), `ruff check .`
- Frontend: Vitest + React Testing Library (`npm test`), `tsc --noEmit` (`npm run typecheck`), ESLint (`npm run lint`), Vite build (`npm run build`)

**Target Platform**: Docker Compose production stack (`postgres`, `redis`, `migrate`, `api`, `worker`, `beat`, `web`/Caddy) + mobile-first (`390px` shell, `>= 320px` overflow-free) web frontend

**Project Type**: Full-stack web application (`backend/` + `frontend/`)

**Performance Goals**:
- `POST /api/onboarding/complete` returns non-blocking `202 Accepted` (or idempotent `200 OK`) in `< 150ms` (DB commit + Redis enqueue only, zero synchronous collection/AI).
- Feed displays «Первичная синхронизация» indicator within `< 2s` of landing on `/feed` (`SC-001`).
- Initial run spend and latency bounded by configurable defaults (`5` publications/source, `15` AI units/run, concurrency `4` for enrichment).

**Constraints**:
- `SCHEDULED_PIPELINE_ENABLED=false` stays off by default; `build_beat_schedule()` remains empty (`{}`).
- External AI APIs are paid: zero duplicate automatic runs per account, zero redundant paid AI calls for unchanged analyzed units, strict manual retry cap of `2` only prior to first success.
- Backward-compatible deployment: all new `Settings` fields have built-in defaults in `backend/app/core/config.py`; existing `.env.prod` requires zero mandatory edits.
- Strictly read-only `GET /api/feed` and `GET /api/onboarding/initial-run` with respect to source collection and AI analysis.
- Zero internal error leakage; Russian UI copy compliant with `docs/DESIGN.md` glossary.

**Scale/Scope**: 1 new DB table + Alembic migration (`0019_user_initial_runs`), 3 REST endpoints, 1 Celery task + pipeline orchestrator, 1 frontend Redux slice + API client, targeted updates to 4 frontend pages (`OnboardingSourcesPage`, `OnboardingInterestsPage`, `RegisterPage`, `FeedPage`) and 1 account-deletion cleanup hook (`backend/app/services/auth.py`).

## Constitution Check

*GATE: Checked pre-research and re-verified post-design.*

| Principle | Status | Verification |
|---|---|---|
| **I. Shared Data Model & Layer Boundaries** | PASS | `user_initial_runs` is personal-layer metadata referencing `users.id`. Collected items, clusters, summaries, and community opinions write to and reuse the shared global layer without per-user copies. `GET /api/feed` and `GET /api/onboarding/initial-run` never trigger collection or AI. |
| **II. Provider-Neutral Connectors & AI Adapters** | PASS | Reuses existing `collect_for_user` (`source_sync`), `run_common_analysis` (`ContentUnitAnalysisUseCase`), `CommunityOpinionService`, and `UserRelevanceService`. All LLM calls run strictly outside open DB transactions and reuse unchanged fingerprints (`force=False`). |
| **III. Security, Auth & Secret Hygiene** | PASS | All `/api/onboarding/*` endpoints use `Depends(get_current_user_id)` (dual-mode HttpOnly cookie fail-closed / Bearer fallback). `user_id` is derived strictly from JWT (no cross-user path/body ID). Responses expose only allowlisted `reason_code` + plain Russian `message` (no task IDs, stack traces, or secrets). |
| **IV. Migration-Driven Schema Evolution** | PASS | Forward migration `0019_user_initial_runs.py` (`down_revision = "0018_frontend_mvp_gaps"`) authored alongside ORM model `UserInitialRun` exported in `app/models/__init__.py`; verified with `alembic upgrade head`, downgrade test, and `alembic check`. |
| **V. Verifiable Quality & Honest Failures** | PASS | Partial degradation → `completed_with_warnings`; full source/AI failures, exhausted lock retries, broker errors, and staleness timeouts → `failed` (never masked as success). Critical-risk negative and concurrency tests planned upfront alongside full `ruff`, `pytest`, `typecheck`, `lint`, `vitest`, and `build`. |
| **VI. Spec-First Simplicity (YAGNI)** | PASS | Zero new libraries or infra (no WebSockets/SSE, no Beat cron reaper). Single `user_initial_runs` table, reuse of existing pipeline/services and existing `InfoBanner`/`FeedSkeleton`/`EmptyState` components. |
| **Language Policy** | PASS | All Spec Kit docs (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `contracts/api-contracts.md`, `quickstart.md`) in English with exact Russian UI copy/glossary terms preserved. |

## Project Structure

### Documentation (this feature)

```text
specs/006-onboarding-initial-run/
├── spec.md                      # Clarified feature specification
├── plan.md                      # This file (/speckit-plan output)
├── research.md                  # Phase 0 architectural & trade-off decisions
├── data-model.md                # Phase 1 DB schema (0019), state machine & Redux model
├── quickstart.md                # Phase 1 verification & smoke-test guide
├── contracts/
│   └── api-contracts.md         # Phase 1 REST, Celery task & UI behavior contracts
├── checklists/
│   └── requirements.md          # Existing specification quality checklist
└── tasks.md                     # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
backend/
├── alembic/versions/
│   └── 0019_user_initial_runs.py            # NEW: user_initial_runs table + constraints + index
├── app/
│   ├── core/
│   │   └── config.py                        # UPDATE: ONBOARDING_INITIAL_RUN_* defaults
│   ├── models/
│   │   ├── __init__.py                      # UPDATE: export UserInitialRun
│   │   └── user_initial_run.py              # NEW: UserInitialRun ORM model
│   ├── schemas/
│   │   └── onboarding.py                    # NEW: InitialRunStatusResponse & literals
│   ├── services/
│   │   ├── auth.py                          # UPDATE: delete user_initial_runs in delete_user_account
│   │   ├── onboarding_initial_run.py        # NEW: atomic trigger/status/retry/staleness service
│   │   └── user_relevance.py                # UPDATE: optional exclude_user_ids on score_content_unit_for_eligible_users
│   ├── pipeline/
│   │   ├── analysis.py                      # UPDATE: optional source_ids scope on run_common_analysis
│   │   └── onboarding_run.py                # NEW: bounded 5/15 orchestrator (collect → normalize/cluster → AI → opinion → sync relevance)
│   ├── workers/
│   │   └── tasks.py                         # UPDATE: pipeline.run_onboarding_initial_run task (on-demand only; Beat unchanged)
│   ├── api/
│   │   └── onboarding.py                    # NEW: POST /complete, GET /initial-run, POST /initial-run/retry
│   └── main.py                              # UPDATE: include onboarding_router under /api
└── tests/
    ├── test_onboarding_initial_run_api.py   # NEW: auth, ownership, idempotency, concurrency, retry cap, staleness, delete_account
    └── test_onboarding_initial_run_pipeline.py # NEW: 5/15 bounds, shared reuse, community_opinion, sync relevance, lock backoff, partial/full failures, Beat empty

frontend/
└── src/
    ├── types/
    │   └── api.ts                           # UPDATE: InitialRunStatus, InitialRunReasonCode, InitialRunStatusResponse
    ├── api/
    │   └── onboardingApi.ts                 # NEW: completeOnboarding, fetchInitialRunStatus, retryInitialRun
    ├── store/
    │   ├── index.ts                         # UPDATE: register onboarding reducer
    │   ├── onboardingSlice.ts               # NEW: thunks, abort/condition guards, localStorage dismiss persistence
    │   └── selectors.ts                     # UPDATE: onboarding selectors
    └── pages/
        ├── OnboardingSourcesPage/
        │   ├── OnboardingSourcesPage.tsx    # UPDATE: disable Продолжить at 0 sources + empty-state copy
        │   └── __tests__/
        │       └── GuestOnboarding.test.tsx # UPDATE: assert Продолжить disabled at 0 sources and enabled after add
        ├── OnboardingInterestsPage/
        │   ├── OnboardingInterestsPage.tsx  # UPDATE: trigger completeOnboardingThunk for auth users only
        │   └── __tests__/
        │       └── OnboardingInterestsPage.test.tsx # NEW: auth trigger (both CTAs) + double-click guard + guest zero-call isolation
        ├── RegisterPage/
        │   ├── RegisterPage.tsx             # UPDATE: trigger completeOnboardingThunk after guest migration with >= 1 source
        │   └── __tests__/
        │       └── RegisterPage.test.tsx    # UPDATE: assert initial-run trigger on guest migration with >= 1 source and no trigger on 0/fresh
        └── FeedPage/
            ├── FeedPage.tsx                 # UPDATE: status hydrate, 3s visibility-aware polling, filter-preserving reload, banners/skeletons/retry/dismiss
            └── __tests__/
                └── FeedPage.test.tsx        # UPDATE: fix URL-based mock for unmount test + add initial-run UI/polling/retry/filter-preservation tests

.env.prod.example                            # UPDATE: document optional ONBOARDING_INITIAL_RUN_SOURCE_LIMIT=5 & AI_LIMIT=15
```

**Structure Decision**: Extends the existing two-directory monorepo (`backend/app/*` and `frontend/src/*`) strictly within documented module boundaries (`models`, `schemas`, `services`, `pipeline`, `workers`, `api` on backend; `types`, `api`, `store`, `pages` on frontend). No new packages, containers, or services are added.

## Existing Test Impact & Critical-Risk Test Plan

### Existing Tests Requiring Updates
1. `frontend/src/pages/FeedPage/__tests__/FeedPage.test.tsx`:
   - Test `aborts in-flight feed request on unmount and resets status cleanly` currently uses `.mockImplementationOnce(...)` expecting only `/api/feed` to fire on mount. Because authenticated `FeedPage` now also dispatches `GET /api/onboarding/initial-run` on mount, update this test's mock to dispatch by `config.url` (returning a pending promise for `/api/feed` and a `not_started` snapshot for `/api/onboarding/initial-run`, asserting both abort cleanly on unmount).
   - Tests `completes initial feed load under React StrictMode...` and `shows empty feed, offline cache banner, and 500 error states` currently return `axiosResponse([])` as a catch-all fallback; add an explicit `/api/onboarding/initial-run` branch returning `not_started` so typed parsing never relies on an array fallback.
2. `frontend/src/pages/RegisterPage/__tests__/RegisterPage.test.tsx`:
   - Test `skips step subtitle, migrates guest data, and lands straight on /feed from completed guest mode`: add explicit `/api/onboarding/complete` handler and assert it IS called once (since `migratedSources === 1`).
   - Test `shows honest warning toast when guest migration partially fails` (`migratedSources === 0`): assert `/api/onboarding/complete` is NOT called.
   - Test `shows 409 duplicate email error and navigates fresh user to /onboarding/sources`: continues asserting `requestSpy` called 3 times (fresh user does NOT call `/api/onboarding/complete`).
3. `frontend/src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx`:
   - Keep existing happy path passing; add explicit assertion before adding a source that `Продолжить` is disabled at 0 sources and enabled once `https://t.me/pg_news` is added, and verify updated empty-state copy.
4. `backend/tests/test_workers_scheduled.py` & `backend/tests/test_deploy.py`:
   - Verify no regressions: `build_beat_schedule()` stays `{}` when `SCHEDULED_PIPELINE_ENABLED=false`; `test_deploy.py` passes with existing `_valid_env` without adding new mandatory env keys.

### Mandatory Critical-Risk Negative & Concurrency Tests (Lock Before Merge)
1. **Auth & ownership fail-closed**:
   - Unauthenticated `POST /api/onboarding/complete`, `GET /api/onboarding/initial-run`, `POST /api/onboarding/initial-run/retry` → `401`.
   - Invalid/expired cookie with valid Bearer header → `401` (fail-closed cookie rule).
   - User A completing onboarding does not affect User B's `GET /api/onboarding/initial-run` (`not_started`) or trigger User B's sources.
2. **Atomic one-time invariant**:
   - Sequential and concurrent (`ThreadPoolExecutor` / simulated `IntegrityError`) `POST /api/onboarding/complete` calls enqueue `run_onboarding_initial_run_task.delay` **at most once**; subsequent calls return `200 OK` with existing state.
   - Revisiting onboarding after `completed`, `completed_with_warnings`, or `skipped` never resets or re-enqueues.
3. **Strict retry cap & generation fencing**:
   - `POST /api/onboarding/initial-run/retry` returns `409` for `not_started`, `skipped`, `queued`, `running`, `completed`, `completed_with_warnings`.
   - From `failed`, retries 1 and 2 succeed (`202`, `generation` 2 and 3, `manual_retries_used` 1 and 2, `can_retry` flips to `false` on retry 2 completion/failure); retry 3 returns `409`.
   - Late/orphaned worker carrying `generation=1` after retry bumped `generation=2` exits immediately as `stale_generation` with 0 DB mutations and 0 connector/AI calls.
4. **Spend bounds & shared reuse**:
   - Collection passes `limit=5` per source; common AI passes `ai_limit=15` scoped strictly to user's active `source_ids`.
   - Pre-analyzed shared publications/clusters in user's sources trigger **0** paid common AI calls (`items_reused > 0`, `items_analyzed == 0`) while still scoring personal relevance for the new user if interests exist.
   - `POST /api/onboarding/complete` with 0 enabled sources records `skipped` (`no_active_sources`) and makes **0** Celery/connector/AI calls.
5. **Honest failure & recovery**:
   - `PipelineLockBusy` triggers bounded Celery backoff retries (`waiting_for_lock`) and records `failed` (`lock_busy_exhausted`) on exhaustion.
   - Stale `queued` (`> 180s`) and `running` (`> 600s`) transition lazily to `failed` (`stalled_timeout`) on `GET /api/onboarding/initial-run` so polling stops and «Повторить» appears.
   - Broker error on `.delay()` immediately marks row `failed` (`dispatch_failed`) instead of leaving an orphaned `queued` row.
   - Partial source failure, partial Community Opinion failure, and partial Personal Relevance failure record `completed_with_warnings` while keeping ready cards visible; 100% source or 100% common AI failure records `failed`.
   - `DELETE /api/auth/me` deletes `user_initial_runs` cleanly without touching shared `sources`/`feed_items`.

## Complexity Tracking

No Constitution Check violations. All principles I–VI pass without exceptions.
