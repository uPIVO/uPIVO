# Implementation Plan: Manual Personal Feed Pipeline Run

**Branch**: `feat/009-manual-pipeline-run` | **Date**: 2026-12-21 | **Spec**: [`spec.md`](./spec.md)

**Input**: Feature specification from `/specs/009-manual-pipeline-run/spec.md`

## Summary

Allow authenticated users to manually trigger an asynchronous, personal-mode feed pipeline run scoped strictly to their own active sources from `/feed`, while keeping periodic scheduled scraping disabled by default (`SCHEDULED_PIPELINE_ENABLED=false`). The backend introduces a dedicated `user_manual_runs` table (`0020_user_manual_runs`, isolated from one-time `user_initial_runs`), extracts a shared user-scoped execution runner from `onboarding_run.py` into `backend/app/pipeline/personal_run.py` (tracking newly collected/analyzed items and recomputed personal relevance scores via `UserRelevanceOutcome.reused is False`), enforces atomic single-active-run serialization (`users FOR UPDATE` + partial unique index), 15-minute cooldown (skipping `failed`), and 10-runs/UTC-day quota (accounting read-only for `user_initial_runs`), and exposes `GET`/`POST /api/pipeline/manual-run`. The frontend adds a dedicated `manualRun` Redux slice, visibility-aware `3000 ms` status polling, a responsive «Обновить ленту» action row and status banners on `FeedPage.tsx`, automatic feed refresh preserving active search/filters, client-side per-user `lastSeenRunId` tracking for one-time return notices, and synchronized Russian screen-state documentation in `docs/DESIGN.md`.

## Technical Context

**Language/Version**: Python 3.12 (backend), TypeScript ~5.8.3 / React 19.1 (frontend)
**Primary Dependencies**: FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, Redis, Celery (no `result_backend`); React, Vite 6, Redux Toolkit, React Router, `axios`, Tailwind CSS v4, `shadcn/ui` (Radix UI), `lucide-react`
**Storage**: PostgreSQL (`user_manual_runs` new table; `user_initial_runs` read-only; shared `sources`, `feed_items`, `content_clusters`, `user_sources`, `user_interests`, `user_item_scores`); Redis (Celery broker); browser `localStorage` (`upivo_manual_run_last_seen_v1`)
**Testing**: `pytest` + `ruff` + `alembic upgrade head`/`alembic check` (backend); `vitest` + `@testing-library/react` + ESLint + `tsc --noEmit` + Vite build (frontend)
**Target Platform**: Linux server / Docker Compose (backend + Celery worker); mobile-first web browser (`320px`–`390px` viewports, `100dvh`)
**Project Type**: Full-stack web application (`backend/` + `frontend/` + `docs/`)
**Performance Goals**: Non-blocking `POST /api/pipeline/manual-run` response `< 300ms`; UI in-progress indicator visible within `2s` (`SC-001`); bounded per-run execution (`<= 5` publications/source, `<= 15` AI-analyzed units/run, concurrency `4`)
**Constraints**: Dual-mode JWT auth (`HttpOnly` cookie fail-closed primary, `Bearer` fallback); zero open DB transactions during connector/LLM calls; `PostgresAdvisoryLock (0x55504956, 84)` serialization with bounded Celery retries; zero mutations on `user_initial_runs`; zero requests in guest mode; no periodic Beat jobs activated
**Scale/Scope**: Per-user on-demand personal refresh (max 1 active run/user, 15-min cooldown on non-failed runs, 10 runs/UTC calendar day/user)

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-checked after Phase 1 design.*

| Principle | Status | Verification / Design Compliance |
|---|---|---|
| **I. Shared Data Model & Layer Boundaries** | PASS | Global `sources`/`feed_items`/`content_clusters` remain shared and deduplicated (`items_reused`). `user_manual_runs` is a separate personal operational table referencing `users.id` (`ON DELETE CASCADE`). `GET /api/pipeline/manual-run` and `GET /api/feed` remain strictly read-only with respect to connectors and AI. |
| **II. Provider-Neutral Connectors & AI Adapters** | PASS | Reuses `collect_for_user` (`SourceConnector`), `run_common_analysis` (`app/ai/base.py`/`factory.py`), `CommunityOpinionService`, and `UserRelevanceService`. All external HTTP/LLM calls execute outside open DB transactions. Unchanged summaries and up-to-date relevance scores are reused without repeating paid AI calls. |
| **III. Security, Auth & Secret Hygiene** | PASS | Both `/api/pipeline/manual-run` endpoints enforce `Depends(get_current_user_id)` with no client-supplied `user_id`. Guest mode makes 0 requests. `task_id` and raw internal errors are never returned; only allowlisted symbolic codes and safe Russian copy are exposed. No conflict with `docs/adr/0001-public-rate-limited-source-preview.md`. |
| **IV. Migration-Driven Schema Evolution** | PASS | Forward-only Alembic migration `0020_user_manual_runs` (`down_revision = "0019_user_initial_runs"`) paired with `UserManualRun` ORM model. Verified via `uv run alembic upgrade head` and `uv run alembic check`. |
| **V. Verifiable Quality & Honest Failures** | PASS | Deterministic `failed` vs `completed_with_warnings` classification (`FR-004`), bounded `PipelineLockBusy` retries, lazy staleness timeout (`stalled_timeout`), and full backend (`ruff`, `pytest`, `alembic`) + frontend (`lint`, `typecheck`, `test`, `build`) verification gates. |
| **VI. Spec-First Simplicity (YAGNI)** | PASS | Extracts a shared personal runner (`personal_run.py`) instead of duplicating `onboarding_run.py`; reuses existing `3000 ms` visibility-aware polling, `InfoBanner`, and `Button` primitives; adds zero new dependencies, admin roles, or Beat schedules. |
| **Language Policy** | PASS | All Spec Kit artifacts (`plan.md`, `research.md`, `data-model.md`, `contracts/api-contracts.md`, `quickstart.md`) are in English with verbatim Russian UI literals; `docs/DESIGN.md` update is planned in Russian. |

**Post-Design Re-Check**: PASS — zero violations, zero unjustified complexity.
**ADR Note**: No existing `Accepted` ADR is impacted. One **optional new ADR** is recommended for Denis's consideration after planning: recording the DB-backed per-user operational run table (`user_manual_runs`) + shared personal-pipeline runner + cross-table `users FOR UPDATE` quota/cooldown model.

## Project Structure

### Documentation (this feature)

```text
specs/009-manual-pipeline-run/
├── spec.md                      # Clarified feature specification
├── plan.md                      # This file (/speckit-plan output)
├── research.md                  # Phase 0 architectural & codebase research
├── data-model.md                # Phase 1 DB schema, state machine & client storage
├── quickstart.md                # Phase 1 end-to-end validation guide
├── contracts/
│   └── api-contracts.md         # Phase 1 HTTP, Celery & FeedPage UI contracts
└── tasks.md                     # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
backend/
├── alembic/
│   └── versions/
│       └── 0020_user_manual_runs.py         # New migration (down_revision = 0019_user_initial_runs)
├── app/
│   ├── api/
│   │   └── pipeline.py                      # New router: GET/POST /api/pipeline/manual-run
│   ├── core/
│   │   └── config.py                        # Add manual_pipeline_run_* environment settings
│   ├── main.py                              # Mount pipeline_router under /api
│   ├── models/
│   │   ├── __init__.py                      # Export UserManualRun
│   │   └── user_manual_run.py               # New ORM model + partial unique index
│   ├── pipeline/
│   │   ├── personal_run.py                  # Extracted shared user-scoped pipeline runner
│   │   ├── onboarding_run.py                # Thin wrapper over personal_run.py (unchanged contract)
│   │   └── manual_run.py                    # Thin wrapper over personal_run.py for user_manual_runs
│   ├── schemas/
│   │   └── pipeline.py                      # ManualRunStatusResponse, error payload & Russian messages
│   ├── services/
│   │   └── manual_pipeline_run.py           # Atomic trigger, cooldown/quota, staleness, read-only onboarding check
│   └── workers/
│       └── tasks.py                         # Register pipeline.run_manual_pipeline_run (no Beat schedule)
└── tests/
    ├── test_manual_pipeline_run_service.py  # Unit/DB tests: concurrency, cooldown, UTC quota, staleness, onboarding isolation
    ├── test_manual_pipeline_run_api.py      # HTTP contract tests: 202/200/401/409/429 + Retry-After
    └── test_manual_pipeline_run_runner.py   # Shared runner tests: source scoping, reuse, stale relevance recompute, warnings/failures

frontend/
├── src/
│   ├── api/
│   │   ├── client.ts                        # Preserve structured 409/429 fields if needed
│   │   └── manualRunApi.ts                  # fetchManualRunStatus, triggerManualRun
│   ├── pages/
│   │   └── FeedPage/
│   │       ├── FeedPage.tsx                 # «Обновить ленту» row, polling, auto-unlock, banners, auto-refresh, lastSeenRunId
│   │       └── FeedPage.manualRun.test.tsx  # Vitest/RTL tests for all manual-run UI states & guest isolation
│   └── store/
│       ├── index.ts                         # Register manualRun reducer
│       └── manualRunSlice.ts                # Thunks, state, per-user localStorage lastSeenRunId helper
docs/
└── DESIGN.md                                # Add Russian manual-refresh screen states, cooldown/quota copy & banner rules
```

**Structure Decision**: Standard full-stack layout following `docs/ARCHITECTURE.md` (`backend/app/*`, `frontend/src/*`, `docs/DESIGN.md`). Extracting `backend/app/pipeline/personal_run.py` keeps both onboarding (`006-onboarding-initial-run`) and manual runs (`009-manual-pipeline-run`) on a single verified execution engine without modifying the global CLI orchestrator (`backend/app/pipeline/run.py`).

## Detailed Architecture References

- **Architectural decisions & trade-offs**: [`research.md`](./research.md)
- **Database schema, partial unique index, state machine & availability rules**: [`data-model.md`](./data-model.md)
- **HTTP endpoints, status codes, Celery task & FeedPage UI contracts**: [`contracts/api-contracts.md`](./contracts/api-contracts.md)
- **End-to-end validation steps**: [`quickstart.md`](./quickstart.md)

## Complexity Tracking

No Constitution Check violations; no entries required.
