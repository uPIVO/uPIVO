# Phase 0 Research: Manual Personal Feed Pipeline Run

**Feature**: `009-manual-pipeline-run`
**Date**: 2026-12-21
**Spec**: [`spec.md`](./spec.md)

This document resolves all technical design decisions for on-demand personal pipeline runs based on verified inspection of the repository at branch `feat/009-manual-pipeline-run` (base `fc0c39d`).

---

## 1. Persistence Model & Isolation from `user_initial_runs`

- **Decision**: Introduce a dedicated `user_manual_runs` table via Alembic migration `0020_user_manual_runs` (`down_revision = "0019_user_initial_runs"`), leaving `user_initial_runs` strictly untouched and read-only from the manual-run service. Enforce at most one active (`queued` or `running`) manual run per user with a partial unique index `uq_user_manual_runs_one_active_per_user` on `(user_id) WHERE status IN ('queued', 'running')`, and serialize trigger transactions across both tables via `SELECT users.id FROM users WHERE id = :user_id FOR UPDATE`.
- **Rationale**:
  - `user_initial_runs` (`backend/app/models/user_initial_run.py`) enforces `UNIQUE(user_id)` to guarantee the one-time onboarding invariant (`006-onboarding-initial-run`). Overloading or mutating that table for repeat manual runs would break `FR-008` and lose onboarding history.
  - PostgreSQL (and SQLite 3.8+ used in unit tests) both support partial unique indexes (`sqlite_where` / `postgresql_where`), giving database-level enforcement against duplicate active runs even if an application check were bypassed.
  - Locking the owning `users` row `FOR UPDATE` matches the exact locking order already used in `backend/app/services/onboarding_initial_run.py` (`_lock_user`) and `backend/app/services/user_interests.py`, preventing deadlocks and atomically serializing `POST /api/onboarding/complete`, `POST /api/onboarding/initial-run/retry`, and `POST /api/pipeline/manual-run`.
- **Alternatives considered**:
  - *Single unified `pipeline_runs` table replacing `user_initial_runs`*: Rejected because it would require a destructive data migration on an existing table and risk regressing `006-onboarding-initial-run` invariants.
  - *Storing cooldown/quota only in Redis (`app/core/rate_limit.py`)*: Rejected because Redis state is ephemeral (a Redis flush or restart would reset daily quotas and active cooldowns), does not provide durable run history/counters (`FR-012`), and cannot participate atomically in the PostgreSQL transaction that creates the run record.

---

## 2. Cooldown, UTC Daily Quota & Onboarding Read-Only Overlap

- **Decision**: Compute cooldown, UTC calendar-day quota (`00:00 UTC` simultaneous reset), and active-run overlap directly from PostgreSQL (`user_manual_runs` + read-only query on `user_initial_runs`) inside the manual-run service. Evaluate blocking conditions in strict precedence order: `active_run` -> `no_active_sources` -> `daily_limit` -> `cooldown`.
- **Rationale**:
  - **Zero mutation of `user_initial_runs` (`FR-008`)**: If a `user_initial_runs` row is in `queued`/`running`, the manual-run service checks its staleness in memory using `onboarding_initial_run_queued_timeout_seconds` / `onboarding_initial_run_running_timeout_seconds` without issuing an `UPDATE` on `user_initial_runs`. A genuinely active onboarding run blocks manual runs (`active_run`), while an orphaned/stale onboarding run does not permanently wedge manual runs and never violates `FR-008`.
  - **Precedence order**:
    1. `active_run`: Prevents duplicate execution when either a manual run or onboarding initial run is active.
    2. `no_active_sources`: Checked before quota/cooldown so users with zero enabled sources receive actionable guidance (`FR-011`) rather than an unhelpful cooldown timer; consumes neither cooldown nor quota.
    3. `daily_limit`: Checked before `cooldown` because once 10 runs are used in the current UTC calendar day, the user cannot run again until `00:00 UTC` even if a 15-minute cooldown would expire sooner.
    4. `cooldown`: Applies `manual_pipeline_run_cooldown_seconds` (default `900s`) strictly from the latest `completed_at` across `user_manual_runs` and `user_initial_runs` whose status is `completed` or `completed_with_warnings`. Runs ending in `failed` never set a cooldown (`FR-005`), enabling immediate retry within the daily quota.
  - **UTC day counting**: Counts all `user_manual_runs` rows for `user_id` with `created_at >= utc_day_start` (including `failed`), plus `1` if `user_initial_runs` exists for `user_id` with `status != 'skipped'` and `COALESCE(queued_at, created_at) >= utc_day_start`.
- **Alternatives considered**:
  - *Rolling 24-hour quota window*: Explicitly ruled out in spec clarifications in favor of fixed UTC calendar day (`00:00 UTC` reset).
  - *Mutating stale `user_initial_runs` from manual-run endpoints*: Rejected because `FR-008` strictly forbids mutating the onboarding initial-run record from manual-run flows.

---

## 3. Shared User-Scoped Pipeline Runner Extraction

- **Decision**: Extract a shared personal pipeline execution engine into `backend/app/pipeline/personal_run.py` from `backend/app/pipeline/onboarding_run.py`. Keep `run_onboarding_initial_run(...)` in `onboarding_run.py` as a thin adapter preserving its exact public signature and `OnboardingRunResult` return type, and add `backend/app/pipeline/manual_run.py` as the thin adapter for `user_manual_runs`.
- **Rationale**:
  - `backend/app/pipeline/run.py` (`run_pipeline()`) runs global stages (`_run_global_stages`) across all active sources of all users and cannot be called directly for personal mode.
  - `onboarding_run.py` already implements the exact 5-stage user-scoped flow under `PostgresAdvisoryLock (0x55504956, 84)` with `run_with_lock_watchdog`, short DB transactions outside network/LLM calls, source-scoped `collect_for_user`, `_normalize_and_cluster`, `run_common_analysis` (with `exclude_user_ids=[user_id]` for other-user relevance dispatch), `CommunityOpinionService`, and synchronous `UserRelevanceService`.
  - Parameterizing state persistence via a small callback adapter (`is_queued`, `claim`, `touch`, `finalize`, plus `empty_sources_status` = `"skipped"` for onboarding vs. `"failed"` for manual runs) eliminates ~450 lines of duplicated orchestration logic while preserving 100% of `006-onboarding-initial-run` behavior.
- **Alternatives considered**:
  - *Duplicating `onboarding_run.py` into `manual_run.py`*: Rejected due to high drift risk in advisory-lock watchdog, heartbeat handling, and outcome classification.
  - *Adding a `user_id` branch inside `backend/app/pipeline/run.py`*: Rejected because `run.py` is the global/CLI orchestrator and mixing per-user state-machine callbacks into it violates module clarity (`Principle VI`).

---

## 4. Stale / Missing Personal Relevance Detection & `scores_updated` Tracking

- **Decision**: Reuse `UserRelevanceService.score_user_content_unit(user_id, ref.kind, ref.unit_id)` over the up-to-`ai_limit` (`15`) most recent summarized content units from the user's active sources, and extend `_run_personal_relevance(...)` to return `(relevance_failed, scores_updated)` by counting outcomes where `outcome.status is UserRelevanceStatus.CURRENT and outcome.reused is False`. Persist `scores_updated` on `user_manual_runs`.
- **Rationale**:
  - Verified in `backend/app/services/user_interests.py` (`L66-L130`) and `backend/app/ai/repository.py` (`L312-L394, L777-L813`):
    - Every interest mutation (`create_interest`, `update_interest`, `delete_interest`) calls `invalidate_user_relevance(session, user_id)`, marking `analysis_metadata.relevance.last_good.status = "stale"` and clearing `relevance_score = None`.
    - `UserRelevanceService.score_user_content_unit(...)` delegates to `ContentUnitAnalysisUseCase.run(..., operation=AnalysisOperation.RELEVANCE, user_id=user_id, interests=interests)`, which compares `interests_input_fingerprint(interests)` and `summary_lineage_fingerprint` against `last_good`.
    - When a score is missing (e.g., user subscribed to an already-collected source) or stale (after interest changes), `score_user_content_unit` computes and persists the new score and returns `UserRelevanceOutcome(status=UserRelevanceStatus.CURRENT, reused=False)`.
    - When the score is already up to date, it skips the LLM call and returns `UserRelevanceOutcome(status=UserRelevanceStatus.CURRENT, reused=True)`.
  - Tracking `scores_updated` (alongside `items_collected` and `items_analyzed`) allows the API and frontend to deterministically distinguish *"feed updated with new materials or recomputed personal scores"* (`items_collected > 0 or items_analyzed > 0 or scores_updated > 0`) from *"no new publications and no updated scores"* (`FR-013`, US2 AC4-AC5) with zero extra queries or schema changes on `user_item_scores`.
- **Alternatives considered**:
  - *Adding a new `interest_hash` column to `user_item_scores`*: Unnecessary; `analysis_metadata` JSONB already stores `interests_fingerprint` and `status = "stale"`, and `InterestGuardedRepository` already enforces fingerprint guards under `users FOR UPDATE`.
  - *Calling `UserRelevanceService.recalculate_unviewed_for_user(user_id)`*: Confirmed no-op in `backend/app/services/user_relevance.py:L259-L265` because `viewed_status_provider` is `None` in default configuration, and it would not respect the 15-unit per-run cap or synchronous completion before `completed`.

---

## 5. Background Execution, Shared Lock Contention & Staleness Recovery

- **Decision**: Register a new on-demand Celery task `pipeline.run_manual_pipeline_run(user_id: int, run_id: int)` in `backend/app/workers/tasks.py` with **no Celery Beat registration**. Handle `PipelineLockBusy` via bounded exponential backoff (`manual_pipeline_run_lock_max_retries = 5`, base `15s`, max `120s`, recording `reason_code = "waiting_for_lock"` and incrementing `lock_retry_count`). Recover crashed/orphaned runs lazily on `GET` and `POST` via `manual_pipeline_run_queued_timeout_seconds = 180` and `manual_pipeline_run_running_timeout_seconds = 600` (`status = "failed"`, `reason_code = "stalled_timeout"`).
- **Rationale**:
  - Celery has no `result_backend` configured (`backend/app/workers/celery_app.py:L35-L39`); PostgreSQL (`user_manual_runs`) is the single source of truth for run status.
  - `build_beat_schedule()` returns `{}` whenever `SCHEDULED_PIPELINE_ENABLED=false`, satisfying `FR-010`.
  - Lazy staleness expiration on read/trigger guarantees stalled runs never leave infinite loaders and requires no background sweeper daemon.
- **Alternatives considered**:
  - *Running pipeline work in FastAPI `BackgroundTasks`*: Rejected because in-process tasks tie execution to web worker lifecycles, bypass the Celery worker pool, and lack bounded retry scheduling on `PipelineLockBusy`.
  - *Separate advisory lock key per user*: Rejected because `collect_for_user`, `_normalize_and_cluster`, and `run_common_analysis` mutate shared global tables (`sources`, `feed_items`, `content_clusters`) that are serialized by the existing `PostgresAdvisoryLock (0x55504956, 84)`.

---

## 6. HTTP Contract, Status Codes & Frontend Integration

- **Decision**:
  - Mount a new router `backend/app/api/pipeline.py` (`APIRouter(prefix="/pipeline", tags=["pipeline"])`) under `/api` in `backend/app/main.py`, exposing:
    - `GET /api/pipeline/manual-run` -> `200 OK` (`ManualRunStatusResponse`, read-only with respect to connectors/AI).
    - `POST /api/pipeline/manual-run` -> `202 Accepted` (enqueued), `200 OK` (broker `dispatch_failed`, honest `failed` state), `409 Conflict` (`active_run` or `no_active_sources`), `429 Too Many Requests` + `Retry-After` (`cooldown` or `daily_limit`).
  - Use visibility-aware `3000 ms` polling on `FeedPage.tsx` strictly while a manual run is active (`queued` / `running`), reusing the proven pattern from `006-onboarding-initial-run`.
  - Add a dedicated Redux slice `frontend/src/store/manualRunSlice.ts` + API module `frontend/src/api/manualRunApi.ts`.
  - Track the one-time away-from-feed terminal notice (`FR-013`) per authenticated user in `localStorage` under key `upivo_manual_run_last_seen_v1` (`Record<string, number>`, mapping `String(userId)` -> last seen terminal `run.id`).
  - Place the visible «Обновить ленту» button and compact cooldown/quota status indicator in a responsive action row directly below `SearchBar` on `FeedPage.tsx` using existing `Button` (`shadcn/ui` + Tailwind CSS, `min-h-11`, `>= 44x44px` tap target) and `InfoBanner` components, hidden completely in guest mode.
- **Rationale**:
  - `frontend/src/api/client.ts` already parses `429` responses with `Retry-After` headers and structured JSON error fields into `ApiError`, making `429` for `cooldown`/`daily_limit` idiomatic and immediately consumable.
  - Placing «Обновить ленту» in a compact flex-wrap row below `SearchBar` keeps the `TopBar` uncluttered on `320px` viewports while giving users an explicit, readable «Обновить ленту» label and local-time cooldown/quota text without horizontal overflow.
  - Storing `lastSeenRunId` per `userId` in `localStorage` prevents cross-account leakage on shared browsers and cleanly implements the one-time return notice: when a terminal run with `id > initialLastSeenRunId` is encountered on `FeedPage` mount (or on active->terminal transition), it is displayed for the current visit while immediately persisting `lastSeenRunId = run.id` so subsequent reloads or later visits do not repeat it.
- **Alternatives considered**:
  - *Server-Sent Events (SSE) / WebSockets for status updates*: Rejected under `Principle VI` (YAGNI); short-lived personal runs (typically 10-60s) are already handled cleanly by `3000 ms` visibility-aware polling with zero new backend infrastructure.
  - *Icon-only refresh button in `TopBar`*: Rejected because an icon without visible «Обновить ленту» text is less discoverable on mobile and leaves no natural anchor for cooldown/quota timing.

---

## 7. `docs/DESIGN.md` & ADR Assessment

- **Decision**:
  - Include updating `docs/DESIGN.md` (in Russian, adding the manual-refresh screen states, cooldown/quota copy, and coordination with the onboarding banner) within the implementation plan scope.
  - No existing `Accepted` ADR is conflicted (`docs/adr/0001-public-rate-limited-source-preview.md` applies exclusively to public `POST /api/sources/preview`).
  - Flag one **optional new ADR candidate** for Denis's decision: documenting the DB-backed per-user operational run table (`user_manual_runs`) + shared personal-pipeline runner + cross-table `users FOR UPDATE` quota/cooldown enforcement (as opposed to Redis-only rate limiting or extending `user_initial_runs`).
