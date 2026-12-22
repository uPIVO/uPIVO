# Data Model: Manual Personal Feed Pipeline Run

**Feature**: `009-manual-pipeline-run`
**Date**: 2026-12-21
**Spec**: [`spec.md`](./spec.md)

---

## 1. New Persistent Entity: `UserManualRun` (`user_manual_runs`)

Persists every accepted manual personal feed refresh attempt per authenticated user. Completely separate from `user_initial_runs` (`006-onboarding-initial-run`), which remains read-only from the manual-run domain (`FR-008`).

**ORM Model**: `backend/app/models/user_manual_run.py` (exported in `backend/app/models/__init__.py`)
**Alembic Migration**: `backend/alembic/versions/0020_user_manual_runs.py` (`revision = "0020_user_manual_runs"`, `down_revision = "0019_user_initial_runs"`)

### Columns

| Column | Type | Nullable | Default | Description |
|---|---|---|---|---|
| `id` | `BIGINT` (`Identity`) | No | auto | Primary key (`pk_user_manual_runs`); monotonic run identifier used by worker guards and client `lastSeenRunId` |
| `user_id` | `BIGINT` | No | — | FK -> `users.id` (`ON DELETE CASCADE`) |
| `status` | `VARCHAR(32)` | No | — | Lifecycle state: `queued`, `running`, `completed`, `completed_with_warnings`, `failed` |
| `lock_retry_count` | `INTEGER` | No | `0` | Number of bounded `PipelineLockBusy` retries consumed by the Celery worker |
| `sources_total` | `INTEGER` | No | `0` | Count of active user sources captured at enqueue/run start |
| `sources_processed` | `INTEGER` | No | `0` | Active sources collected cleanly (with or without new posts) |
| `sources_failed` | `INTEGER` | No | `0` | Active sources that failed during collection |
| `items_collected` | `INTEGER` | No | `0` | Newly ingested shared publications saved from the user's active sources |
| `items_analyzed` | `INTEGER` | No | `0` | Content units newly analyzed by common AI (summary + general importance) in this run |
| `items_reused` | `INTEGER` | No | `0` | Already-analyzed shared content units reused without repeating unchanged base AI calls |
| `scores_updated` | `INTEGER` | No | `0` | Personal relevance scores newly computed or recomputed (`reused=False`) for this user in this run |
| `reason_code` | `VARCHAR(64)` | Yes | `NULL` | Allowlisted non-technical symbolic outcome/waiting reason; never raw exception/SQL text |
| `task_id` | `VARCHAR(128)` | Yes | `NULL` | Internal Celery task ID for diagnostics only; **never exposed in HTTP responses** |
| `queued_at` | `TIMESTAMP WITHOUT TIME ZONE` | No | — | UTC-naive timestamp when the run was queued |
| `started_at` | `TIMESTAMP WITHOUT TIME ZONE` | Yes | `NULL` | UTC-naive timestamp when the worker claimed `running` |
| `completed_at` | `TIMESTAMP WITHOUT TIME ZONE` | Yes | `NULL` | UTC-naive timestamp when the run reached a terminal state (anchor for 15-minute cooldown when `completed` / `completed_with_warnings`) |
| `created_at` | `TIMESTAMP WITHOUT TIME ZONE` | No | `CURRENT_TIMESTAMP` | UTC-naive row creation timestamp (anchor for UTC calendar-day quota count) |
| `updated_at` | `TIMESTAMP WITHOUT TIME ZONE` | No | `CURRENT_TIMESTAMP` | UTC-naive last transition/heartbeat timestamp (anchor for lazy staleness expiration) |

### Constraints & Indexes

- `pk_user_manual_runs`: Primary key on `(id)`.
- `fk_user_manual_runs_user_id_users`: Foreign key `(user_id)` -> `users(id)` `ON DELETE CASCADE`.
- `ck_user_manual_runs_status`: `status IN ('queued', 'running', 'completed', 'completed_with_warnings', 'failed')`.
- `ck_user_manual_runs_counters_non_negative`:
  `lock_retry_count >= 0 AND sources_total >= 0 AND sources_processed >= 0 AND sources_failed >= 0 AND items_collected >= 0 AND items_analyzed >= 0 AND items_reused >= 0 AND scores_updated >= 0`.
- `uq_user_manual_runs_one_active_per_user`: **Partial unique index** on `(user_id) WHERE status IN ('queued', 'running')` (`postgresql_where` and `sqlite_where`). Guarantees at most one active manual run per user at the database layer (`FR-007`).
- `ix_user_manual_runs_user_created_at`: Composite index on `(user_id, created_at, id)` for fast latest-run lookup, UTC-day quota count, and cooldown anchor query.
- `ix_user_manual_runs_status_updated_at`: Index on `(status, updated_at)` for staleness diagnostics.

---

## 2. Lifecycle State Machine & Transitions

```text
                       POST /api/pipeline/manual-run
                       (users FOR UPDATE + checks pass)
                                     │
                                     ▼
                              ┌────────────┐
        broker dispatch fail  │   queued   │◄─── PipelineLockBusy (bounded retry <= 5;
        ┌─────────────────────┤            │     reason_code="waiting_for_lock",
        │                     └─────┬──────┘     lock_retry_count += 1, updated_at=now)
        │                           │
        │   stale (> queued_timeout)│ worker acquires advisory lock & claims run_id
        │   ┌───────────────────────┼────────────────────────────┐
        │   │                       ▼                            │
        │   │                 ┌───────────┐                      │
        │   │                 │  running  │ (stage heartbeats    │
        │   │                 └─────┬─────┘  update updated_at)  │
        │   │                       │                            │
        │   │    stale (> running   │                            │
        │   │    timeout)           ├───────────────┬────────────┴──────────┐
        │   │                       ▼               ▼                       ▼
        ▼   ▼                 ┌──────────┐  ┌───────────────────────┐  ┌──────────┐
      ┌────────┐              │  failed  │  │completed_with_warnings│  │completed │
      │ failed │              └──────────┘  └───────────────────────┘  └──────────┘
      └────────┘
```

### Terminal Classification Rules (`FR-004`)

| Terminal Status | Condition | Cooldown Applied? | Counts Toward UTC Daily Quota? |
|---|---|---|---|
| `failed` | All active sources fail (`all_sources_failed`); OR base AI analysis fails for all selected new units (`ai_provider_failed`); OR user disabled all sources before worker execution (`no_active_sources`); OR lock retries exhausted (`lock_busy_exhausted`); OR advisory lock lost (`lock_lost`); OR staleness timeout expired (`stalled_timeout`); OR broker dispatch failed (`dispatch_failed`); OR unexpected worker error (`internal_error`). | **No (`0s`)** — immediate retry allowed if daily quota remains | **Yes** |
| `completed_with_warnings` | At least one active source succeeded AND base AI succeeded (or 0 new units needed base AI), AND at least one non-fatal partial failure occurred: subset of sources failed (`partial_source_failure`), partial normalization/base AI failure (`partial_ai_failure`), or optional «Мнение общества» / personal relevance failure (`partial_enrichment_failure`). | **Yes** (`15 min` default from `completed_at`) | **Yes** |
| `completed` | All active sources and applicable stages succeeded cleanly (including zero new publications and zero updated scores). | **Yes** (`15 min` default from `completed_at`) | **Yes** |

### Allowlisted `reason_code` Values (`ManualRunReasonCode`)

- Active waiting: `waiting_for_lock`
- Warnings: `partial_source_failure`, `partial_ai_failure`, `partial_enrichment_failure`
- Failures: `no_active_sources`, `all_sources_failed`, `ai_provider_failed`, `lock_busy_exhausted`, `lock_lost`, `stalled_timeout`, `dispatch_failed`, `internal_error`

---

## 3. Server-Computed Availability State (Derived, Non-Persisted)

Computed deterministically on every `GET /api/pipeline/manual-run` and `POST /api/pipeline/manual-run` by combining `user_manual_runs`, `user_sources` (enabled count), and a **read-only** lookup on `user_initial_runs`:

- **Active run check (`active_run`)**:
  - True if an active non-stale `user_manual_runs` row exists (`active_run_source = "manual"`), OR a `user_initial_runs` row exists with `status IN ('queued', 'running')` and `(now - updated_at) <= onboarding_timeout` (`active_run_source = "onboarding"`, evaluated in memory without mutating `user_initial_runs`).
- **Active sources check (`no_active_sources`)**:
  - `active_sources_count = COUNT(user_sources WHERE user_id = :uid AND enabled IS TRUE)`.
- **UTC Calendar-Day Quota (`daily_limit`)**:
  - `utc_day_start = datetime(now.year, now.month, now.day, 0, 0, 0)` (UTC-naive).
  - `daily_quota_resets_at = utc_day_start + timedelta(days=1)` (`00:00:00 UTC` next day).
  - `manual_runs_today = COUNT(user_manual_runs WHERE user_id = :uid AND created_at >= utc_day_start AND created_at < daily_quota_resets_at)`.
  - `onboarding_runs_today = 1` if `user_initial_runs` exists for `:uid` with `status != 'skipped'` and `utc_day_start <= COALESCE(queued_at, created_at) < daily_quota_resets_at`, else `0`.
  - `daily_runs_used = manual_runs_today + onboarding_runs_today`.
  - `daily_runs_remaining = max(0, daily_runs_limit - daily_runs_used)`.
- **Cooldown (`cooldown`)**:
  - `anchor = max(completed_at)` across:
    - latest `user_manual_runs` row for `:uid` with `status IN ('completed', 'completed_with_warnings')` and `completed_at IS NOT NULL`, AND
    - `user_initial_runs` row for `:uid` (read-only) with `status IN ('completed', 'completed_with_warnings')` and `completed_at IS NOT NULL`.
  - If `anchor is not None` and `anchor + cooldown_delta > now`:
    - `cooldown_until = anchor + cooldown_delta`
    - `cooldown_remaining_seconds = ceil((cooldown_until - now).total_seconds())`
  - Otherwise `cooldown_until = None`, `cooldown_remaining_seconds = 0`.
- **Blocking Reason Precedence**:
  1. `active_run` -> `can_run = False`
  2. `no_active_sources` (`active_sources_count == 0`) -> `can_run = False`
  3. `daily_limit` (`daily_runs_remaining == 0`) -> `can_run = False`
  4. `cooldown` (`cooldown_remaining_seconds > 0`) -> `can_run = False`
  5. Otherwise -> `block_reason = None`, `can_run = True`.

---

## 4. Existing Entities Read / Reused (No Schema Changes)

| Entity / Table | Interaction in `009-manual-pipeline-run` |
|---|---|
| `users` | Locked `FOR UPDATE` during `POST /api/pipeline/manual-run` to serialize concurrent triggers and onboarding runs. |
| `user_initial_runs` | **Strictly read-only** (`FR-008`) for active overlap, cooldown anchor, and UTC daily quota count. |
| `user_sources` | Read active subscriptions (`enabled IS TRUE`) to scope collection and detect `no_active_sources`. |
| `sources`, `feed_items`, `content_clusters`, `cluster_items` | Global shared content layer written by `collect_for_user`, `_normalize_and_cluster`, and `run_common_analysis`; existing summaries/importance reused without duplication. |
| `user_interests` | Read in deterministic `ORDER BY id` order to compute `interests_input_fingerprint` and decide whether personal relevance runs. |
| `user_item_scores` | Read/written via `UserRelevanceService` (`InterestGuardedRepository`); missing or stale (`status="stale"` / outdated `interests_fingerprint`) scores are computed/recomputed up to the `15`-unit cap, while current scores are reused with `0` LLM calls. |

---

## 5. Client-Side Storage Model (Frontend)

- **Key**: `upivo_manual_run_last_seen_v1` in `localStorage`.
- **Shape**: JSON object `Record<string, number>` mapping `String(user.id)` -> highest terminal `last_run.id` already surfaced to that user on `FeedPage`.
- **Lifecycle**:
  - Read on authenticated `FeedPage` mount to determine whether a terminal `last_run` (`completed`, `completed_with_warnings`, `failed`) finished while the user was away (`last_run.id > initialLastSeenRunId`).
  - Updated to `last_run.id` once surfaced or dismissed so it does not repeat on reload or subsequent visits (`FR-013`).
  - Entry for the deleted user is removed on `deleteAccountThunk.fulfilled` (preserving other users' entries on shared browsers).
