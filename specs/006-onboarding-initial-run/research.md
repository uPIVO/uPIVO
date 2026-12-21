# Phase 0 Research: One-Time Initial Content Run After Onboarding

**Feature**: `006-onboarding-initial-run`
**Date**: 2026-12-21
**Spec**: [`spec.md`](./spec.md)

## Research Decisions

### 1. Atomic Per-Account One-Time Guard & Concurrency Control
- **Decision**: Persist one row per account in a dedicated `user_initial_runs` table with a database-level `UNIQUE(user_id)` constraint and a monotonically increasing `generation` integer column (`DEFAULT 1`). Serialize state transitions via `SELECT id FROM users WHERE id = :user_id FOR UPDATE` (matching `InterestGuardedRepository.save_relevance` in `backend/app/services/user_relevance_storage.py`) plus `IntegrityError` recovery for SQLite test engines. Every background worker status write includes `WHERE user_id = :user_id AND generation = :expected_generation`.
- **Rationale**:
  - Guarantees at most one automatic onboarding initial run per account even under simultaneous double-clicks, multi-tab submissions, or race conditions between registration guest-migration and onboarding completion (`FR-003`).
  - `generation` eliminates ABA / zombie-worker corruption: if attempt 1 stalls, times out to `failed`, and the user triggers manual retry (attempt 2, `generation = 2`), a late-finishing worker from `generation = 1` sees `rowcount == 0` and exits without overwriting `generation = 2`.
  - Pre-existing accounts registered before this feature have no row in `user_initial_runs`; `GET /api/onboarding/initial-run` returns a synthesized `status = "not_started"` without inserting any row or enqueuing work (`FR-009`, `Edge Cases`).
- **Alternatives considered**:
  - *Redis-only flag/lock (`SET NX`)*: Rejected because Redis state is volatile, can be evicted on restart, and would lose terminal run history (`completed`, `skipped`, `failed`, retry counts) across sessions (`FR-008`).
  - *Multi-row run history table without unique constraint*: Rejected under Constitution VI (YAGNI) because duplicate-prevention would require partial unique indexes and extra aggregation queries, whereas the product invariant is strictly one initial-run lifecycle per account with at most 2 bounded retries before first success.

### 2. Bounded Manual Retry & Lazy Staleness Recovery (Without Celery Beat)
- **Decision**:
  - Track `manual_retry_count` (capped at `ONBOARDING_INITIAL_RUN_MAX_MANUAL_RETRIES = 2`), `lock_retry_count` (capped at `ONBOARDING_INITIAL_RUN_LOCK_MAX_RETRIES = 5`), and heartbeat `updated_at`.
  - Detect orphaned/crashed runs lazily inside the status/trigger/retry service layer: if `status == "queued"` and `now - updated_at > ONBOARDING_INITIAL_RUN_QUEUED_TIMEOUT_SECONDS` (default `180s`), or `status == "running"` and `now - updated_at > ONBOARDING_INITIAL_RUN_RUNNING_TIMEOUT_SECONDS` (default `600s`), perform a conditional `UPDATE` transitioning the row to `status = "failed"`, `reason_code = "stalled_timeout"`, `completed_at = now`.
  - Refresh `updated_at` in short transactions between pipeline stages (`running` start, post-collect, post-normalize/cluster, post-common-AI, post-community-opinion) and on each lock-contention backoff requeue so healthy long runs or active backoff waits never trip the staleness timeout.
  - Allow `POST /api/onboarding/initial-run/retry` strictly when `status == "failed"` and `manual_retry_count < max_manual_retries` (never when `completed`, `completed_with_warnings`, `skipped`, `not_started`, or active `queued`/`running`).
- **Rationale**:
  - `SCHEDULED_PIPELINE_ENABLED=false` keeps Celery Beat's schedule completely empty (`FR-005`), so there is no periodic reaper process to clean up crashed workers.
  - Lazy staleness evaluation resolves stuck runs deterministically on the next status read without violating `FR-009` (no source collection or AI calls are ever started on `GET`).
  - If Redis/Celery dispatch fails synchronously inside `POST /api/onboarding/complete` or `POST /api/onboarding/initial-run/retry`, the service immediately transitions the committed row to `status = "failed"` (`reason_code = "dispatch_failed"`) rather than leaving it permanently stuck in `queued`.
- **Alternatives considered**:
  - *Celery Beat reaper task*: Rejected because `FR-005` / `SC-004` explicitly require `beat_schedule == {}` when `SCHEDULED_PIPELINE_ENABLED=false`.
  - *Frontend-only timeout*: Rejected because reloading the browser or opening another session would lose the timeout state and keep showing `running` (`FR-008`, `FR-013`).

### 3. Pipeline Composition, Shared Lock Contention, and 5/15 Spend Bounds
- **Decision**:
  - Add a dedicated orchestrator function `run_onboarding_initial_run(...)` in `backend/app/pipeline/onboarding_run.py` (invoked by Celery task `pipeline.run_onboarding_initial_run` in `backend/app/workers/tasks.py`, NOT registered in `build_beat_schedule`).
  - Acquire the existing shared `PostgresAdvisoryLock` (`LOCK_CLASSID`, `LOCK_OBJID` in `backend/app/pipeline/lock.py`) so an onboarding run never races with `run_pipeline` or `run_shared_pipeline`. On `PipelineLockBusy`, update `reason_code = "waiting_for_lock"`, increment `lock_retry_count`, refresh `updated_at`, and re-queue via `self.retry(countdown=min(max_backoff, base_backoff * 2**retries))` (defaults: `15s, 30s, 60s, 120s, 120s`, max 5 retries); on exhaustion, persist `status = "failed"`, `reason_code = "lock_busy_exhausted"`.
  - Reuse existing stages in order:
    1. **Collect**: `collect_for_user(str(user_id), session_factory=factory, limit=source_limit)` (default `5` publications per source) under `run_with_lock_watchdog`.
    2. **Normalize, Entities & Cluster**: reuse `_normalize_and_cluster(factory, limit=_normalize_limit(source_limit, len(collected.outcomes)), dry_run=False)`.
    3. **Common AI (Summary + General Importance)**: extend `run_common_analysis(...)` in `backend/app/pipeline/analysis.py` with an optional `source_ids: Collection[int] | None = None` filter (default `None` to preserve 100% existing behavior for `run_pipeline` and `run_shared_pipeline`). Pass `ai_limit=15` and `source_ids=active_source_ids`. Already-analyzed units with current fingerprints and dispatch receipts are skipped automatically (`0` redundant paid AI calls, and they do not consume the `ai_limit` budget). Supply a custom `dispatch` callback that forwards async relevance dispatch to *other* eligible users (`exclude_user_ids={user_id}`) so the triggering user does not race with its own synchronous relevance stage.
    4. **Community Opinion («Мнение общества»)**: select up to `ai_limit` (default `15`) freshest visible content units (clusters first, then standalone `feed_item`s) belonging to the user's active `source_ids`, and run `CommunityOpinionService(factory).refresh_for_cluster` / `refresh_for_feed_item` with bounded concurrency (`asyncio.Semaphore(4)`). Items below `community_opinion_min_comments` (`3`) or with unchanged comment fingerprints return `"skipped"` / `"noop"` with `0` LLM calls.
    5. **Synchronous Personal Relevance**: if `UserRelevanceService.load_user_interests(user_id)` is non-empty, score the same bounded set of up to `ai_limit` (default `15`) visible units with current summaries via `await relevance_service.score_user_content_unit(user_id, ref.kind, ref.unit_id)` under `asyncio.Semaphore(4)` BEFORE marking the run terminal. Already-scored units are reused automatically by `UserRelevanceService`.
- **Rationale**:
  - Scoping `_iter_candidates` to `source_ids` prevents a new user's 15-unit AI cap from being consumed by an unrelated global backlog from other users' sources while still writing to the shared global catalog (`FR-006`, `FR-007`).
  - Waiting for synchronous personal relevance satisfies `FR-007` without changing `score_content_unit_for_eligible_users_task`, `run_scheduled_pipeline_task`, or `comments.refresh_staged`.
  - Every LLM call executes outside open DB transactions (Constitution II).
- **Alternatives considered**:
  - *Calling `run_pipeline` as-is*: Rejected because `run_pipeline` runs unscoped global AI, does not run `CommunityOpinionService`, dispatches personal relevance asynchronously without awaiting completion, and does not persist `user_initial_runs` stage heartbeats or outcomes.
  - *Adding a separate per-user advisory lock*: Rejected because `_normalize_and_cluster` and `run_common_analysis` mutate shared global `content_clusters` and `feed_items`, requiring mutual exclusion with `run_shared_pipeline`.

### 4. Outcome Classification (Honest Failures & Warnings)
- **Decision**: Classify run outcomes deterministically:
  - `skipped` (`no_active_sources`): 0 enabled `user_sources` at trigger/execution time (0 connector/AI calls).
  - `failed`:
    - All enabled sources failed collection (`sources_total > 0 and sources_failed == sources_total`, `reason_code = "all_sources_failed"`).
    - 100% of selected common AI units failed (`analysis.selected > 0 and analysis.succeeded == 0 and analysis.failed > 0`, `reason_code = "ai_provider_failed"`).
    - Lock retries exhausted (`lock_busy_exhausted`), lock lost mid-run (`lock_lost`), broker dispatch failure (`dispatch_failed`), staleness timeout (`stalled_timeout`), or unhandled exception (`internal_error`).
  - `completed_with_warnings`: at least one healthy source / ready result, with any partial degradation:
    - Partial source failure (`0 < sources_failed < sources_total`, `reason_code = "partial_source_failure"`).
    - Partial normalize or common AI failure (`normalize.failed > 0` or `0 < analysis.failed` while `analysis.succeeded > 0`, `reason_code = "partial_ai_failure"`).
    - Partial Community Opinion or Personal Relevance failure (`opinion_failed > 0` or `relevance_failed > 0`, `reason_code = "partial_enrichment_failure"`).
  - `completed`: zero failures across all stages (including when all sources are healthy but return 0 new items or reuse existing items).
- **Rationale**: Directly implements `FR-007`, `FR-013`, `US4`, and Constitution V without ever masking failures as success or hiding ready cards on partial degradation.
- **Alternatives considered**:
  - *Marking partial relevance/opinion failure as `failed`*: Rejected by Clarification #5 (`FR-007`), which explicitly specifies `completed_with_warnings` so already-ready cards appear immediately.

### 5. Status Delivery Transport & Frontend Polling Lifecycle
- **Decision**: Use authenticated HTTP polling (`GET /api/onboarding/initial-run`) every `3000 ms` strictly while `run.is_active === true` on `FeedPage`, pausing ticks when `document.visibilityState === "hidden"`, firing an immediate refresh on `visibilitychange` back to `"visible"`, and stopping immediately once a terminal state is reached (`SC-003`). Manage state in a dedicated Redux Toolkit slice (`frontend/src/store/onboardingSlice.ts`). Persist dismissed terminal banners in `localStorage` under `upivo_initial_run_dismissed_v1` keyed by `"{userId}:{generation}:{status}"`.
- **Rationale**:
  - Requires zero new backend infrastructure (no WebSockets, SSE proxy tuning in Caddy, or Redis pub/sub fan-out), matching Constitution VI (YAGNI).
  - Survives browser reloads (`F5`), tab switches, and re-login from another browser because the authoritative state lives in PostgreSQL.
  - When `run.is_active` transitions from `true` → `false` (`completed`, `completed_with_warnings`, or `failed`), `FeedPage` automatically calls `reloadAuthFeed()` (`loadFeedPage({ reset: true })`), which reads existing `query`, `sourceTypes`, and `sourceIds` from Redux and therefore preserves active search/filter state (`Edge Cases`).
  - Keying dismissal by `{userId}:{generation}:{status}` ensures that once dismissed, a completed banner stays hidden across future sessions (`US2 AC-6`), while clicking «Повторить» increments `generation` and naturally reveals the new run's progress and outcome.
- **Alternatives considered**:
  - *Server-Sent Events (SSE) / WebSockets*: Rejected as unnecessary infrastructure complexity for a one-time ~15–60s onboarding pass behind Caddy.
  - *Storing status inside `feedSlice`*: Rejected because `OnboardingInterestsPage`, `RegisterPage`, and `FeedPage` all coordinate on onboarding run state, and separating `onboardingSlice` avoids tangling feed pagination/abort state with run polling.

### 6. Auth Endpoint Namespace & User Ownership Boundary
- **Decision**: Expose three session-scoped endpoints under `/api/onboarding/*` (`POST /api/onboarding/complete`, `GET /api/onboarding/initial-run`, `POST /api/onboarding/initial-run/retry`) authenticated via `Depends(get_current_user_id)` with no `user_id` parameter in path or body.
- **Rationale**:
  - Deriving `user_id` exclusively from the verified JWT cookie (fail-closed) or Bearer fallback prevents cross-user IDOR by construction (`FR-004`, Constitution III).
  - Matches newer user-scoped routes (`/api/auth/me`, `/api/favorites`) rather than legacy path-parameter routes.
- **Alternatives considered**:
  - `/api/users/{user_id}/onboarding/*`: Rejected because passing `user_id` in the URL adds redundant client plumbing without any benefit (users can never inspect or trigger another user's onboarding run).

### 7. Configuration Defaults & Production Deploy Compatibility
- **Decision**: Define all new `ONBOARDING_INITIAL_RUN_*` tuning fields directly in `Settings` (`backend/app/core/config.py`) with validated production-safe defaults (`5` items/source, `15` AI units, `2` manual retries, `5` lock retries, `180s` queued timeout, `600s` running timeout). Document the two primary limit knobs (`ONBOARDING_INITIAL_RUN_SOURCE_LIMIT=5`, `ONBOARDING_INITIAL_RUN_AI_LIMIT=15`) in `.env.prod.example` without making them mandatory in `deploy/deploy.py:validate_env()`.
- **Rationale**: Existing production `.env.prod` deployments continue to pass `deploy/deploy.py` validation and boot cleanly with zero manual environment edits, while `SCHEDULED_PIPELINE_ENABLED=false` stays untouched.
- **Alternatives considered**:
  - *Requiring new env vars in `deploy/deploy.py`*: Rejected because it would break existing `.env.prod` files and existing `test_deploy.py` fixtures unnecessarily.

### 8. Account Deletion & Guest Migration Edge Cases
- **Decision**:
  - Add `ON DELETE CASCADE` on `user_initial_runs.user_id` FK AND explicitly delete from `user_initial_runs` inside `delete_user_account()` (`backend/app/services/auth.py`) guarded by `has_table(session, "user_initial_runs")` (ensuring SQLite tests without FK pragma enabled also clean up cleanly).
  - On `RegisterPage.tsx`, after `registerThunk.fulfilled` with `migratedFromGuest === true` and `(migrationResult?.migratedSources ?? 0) >= 1`, dispatch `completeOnboardingThunk()` before navigating to `/feed` (ignoring transient errors so navigation is never blocked). If `migratedSources === 0` (e.g., all source migrations failed with 500), do NOT call `completeOnboarding` so the user is not permanently locked into `skipped` before fixing their sources.
  - On `OnboardingSourcesPage.tsx`, disable «Продолжить» whenever `items.length === 0 || submitting` (for both authenticated and guest modes) and update empty-state helper copy to state that at least one source is required to continue.
- **Rationale**: Covers `FR-012`, `Edge Cases`, and preserves safe cleanup on `DELETE /api/auth/me`.
