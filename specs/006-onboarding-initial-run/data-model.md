# Data Model: One-Time Initial Content Run After Onboarding

**Feature**: `006-onboarding-initial-run`
**Date**: 2026-12-21
**Spec**: [`spec.md`](./spec.md)

## 1. Backend Database Schema Evolution (`0019_user_initial_runs`)

- **Base revision**: `0018_frontend_mvp_gaps`
- **Target revision**: `0019_user_initial_runs`
- **ORM model**: `backend/app/models/user_initial_run.py` (`UserInitialRun`), exported from `backend/app/models/__init__.py`

### Table: `user_initial_runs`

Stores the authoritative per-account lifecycle state for the one-time onboarding initial collection and AI analysis pass.

| Column | Type | Nullable | Default | Constraints / Notes |
|---|---|---|---|---|
| `id` | `BigInteger` | No | `Identity(always=True)` | Primary key |
| `user_id` | `BigInteger` | No | — | `FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE`, `UNIQUE (uq_user_initial_runs_user_id)` |
| `status` | `String(32)` | No | — | `CHECK (status IN ('queued', 'running', 'completed', 'completed_with_warnings', 'skipped', 'failed'))` |
| `generation` | `Integer` | No | `1` | Monotonic attempt counter (`>= 1`); incremented on each manual retry so orphaned workers cannot overwrite newer attempts |
| `manual_retry_count` | `Integer` | No | `0` | Number of user-triggered retries used (`>= 0`, capped at `ONBOARDING_INITIAL_RUN_MAX_MANUAL_RETRIES`, default `2`) |
| `lock_retry_count` | `Integer` | No | `0` | Number of automatic `PipelineLockBusy` backoff retries in current generation (`>= 0`) |
| `sources_total` | `Integer` | No | `0` | Count of user's enabled sources snapshotted at run start/enqueue (`>= 0`) |
| `sources_processed` | `Integer` | No | `0` | Sources synced without failure (`collected` + `empty`, `>= 0`) |
| `sources_failed` | `Integer` | No | `0` | Sources that failed sync (`>= 0`) |
| `items_collected` | `Integer` | No | `0` | Total publications saved/upserted during collection (`>= 0`) |
| `items_analyzed` | `Integer` | No | `0` | Content units newly analyzed in common AI stage (`>= 0`) |
| `items_reused` | `Integer` | No | `0` | Content units reused from shared catalog without paid common AI (`>= 0`) |
| `reason_code` | `String(64)` | Yes | `NULL` | Enumerated safe symbolic reason code (never raw error text or stack traces) |
| `task_id` | `String(128)` | Yes | `NULL` | Internal Celery task ID for operator logs/diagnostics (not exposed in API responses) |
| `queued_at` | `DateTime(timezone=False)` | Yes | `NULL` | UTC timestamp when current generation was enqueued |
| `started_at` | `DateTime(timezone=False)` | Yes | `NULL` | UTC timestamp when worker acquired lock and began execution |
| `completed_at` | `DateTime(timezone=False)` | Yes | `NULL` | UTC timestamp when terminal state was recorded |
| `created_at` | `DateTime(timezone=False)` | No | `CURRENT_TIMESTAMP` | Row creation timestamp (UTC, naive matching repo convention) |
| `updated_at` | `DateTime(timezone=False)` | No | `CURRENT_TIMESTAMP` | Last transition / stage heartbeat timestamp (used for staleness timeout detection) |

#### Indexes & Constraints
- Primary key: `pk_user_initial_runs` on `(id)`
- Unique constraint: `uq_user_initial_runs_user_id` on `(user_id)` — enforces at most one initial-run record per account at the DB layer
- Check constraint: `ck_user_initial_runs_status` on `status IN ('queued', 'running', 'completed', 'completed_with_warnings', 'skipped', 'failed')`
- Check constraint: `ck_user_initial_runs_counters_non_negative` on `generation >= 1 AND manual_retry_count >= 0 AND lock_retry_count >= 0 AND sources_total >= 0 AND sources_processed >= 0 AND sources_failed >= 0 AND items_collected >= 0 AND items_analyzed >= 0 AND items_reused >= 0`
- Index: `ix_user_initial_runs_status_updated_at` on `(status, updated_at)` (diagnostic queries for active/stale runs)

#### Account Deletion & Downgrade Rules
- `ON DELETE CASCADE` on `user_id` ensures database-level cleanup when a user row is removed.
- `delete_user_account()` in `backend/app/services/auth.py` also deletes rows from `user_initial_runs` (guarded by `has_table(session, "user_initial_runs")`) so SQLite test runs without `PRAGMA foreign_keys = ON` remain consistent.
- `downgrade()` drops `ix_user_initial_runs_status_updated_at` and drops `user_initial_runs` cleanly without touching any shared content tables.

### Enumerated `reason_code` Values (Application-Level Allowlist)

| `reason_code` | Applicable `status` | Meaning |
|---|---|---|
| `null` | `not_started`, `queued`, `running`, `completed` | Normal state without warnings/errors |
| `no_active_sources` | `skipped` | Onboarding completed (or retried) with 0 enabled user sources |
| `waiting_for_lock` | `queued` | Re-queued with bounded backoff while another pipeline run holds `PostgresAdvisoryLock` |
| `partial_source_failure` | `completed_with_warnings` | One or more sources failed sync while at least one healthy source succeeded |
| `partial_ai_failure` | `completed_with_warnings` | Partial normalization or common AI failure while some units succeeded |
| `partial_enrichment_failure` | `completed_with_warnings` | Common cards ready, but Community Opinion or Personal Relevance partially failed |
| `all_sources_failed` | `failed` | Every enabled source failed during collection |
| `ai_provider_failed` | `failed` | All selected units failed common AI analysis |
| `lock_busy_exhausted` | `failed` | Pipeline lock remained busy across all automatic backoff retries |
| `lock_lost` | `failed` | `PostgresAdvisoryLock` was lost mid-run (`PipelineLockLost`) |
| `stalled_timeout` | `failed` | `queued` or `running` row exceeded server staleness timeout without heartbeat |
| `dispatch_failed` | `failed` | Broker enqueue failed immediately after persisting `queued` state |
| `internal_error` | `failed` | Unexpected non-retryable worker error (details logged server-side only) |

### State Machine & Allowed Transitions

```text
[no row: API reports "not_started"]
   │
   ├── POST /api/onboarding/complete (0 active sources) ──► skipped (terminal, no retry)
   │
   └── POST /api/onboarding/complete (>= 1 active source)
          │
          ├── broker enqueue fails ───────────────────────► failed (reason=dispatch_failed)
          │
          └── broker enqueue ok ──────────────────────────► queued (gen=1)
                                                               │
                    ┌── PipelineLockBusy (< max_lock_retries) ─┤ (stays queued, reason=waiting_for_lock,
                    │                                          │  lock_retry_count++, updated_at=now)
                    ├── queued timeout (> 180s) ───────────────┼──► failed (reason=stalled_timeout)
                    ├── PipelineLockBusy (exhausted) ──────────┼──► failed (reason=lock_busy_exhausted)
                    │
                    └── worker acquires lock ──────────────────► running (gen=N, started_at=now)
                                                                   │
                                 ├── running timeout (> 600s) ─────┼──► failed (reason=stalled_timeout)
                                 ├── all sources / all AI / crash ─┼──► failed (reason=...)
                                 ├── partial source / AI / enrich ─┼──► completed_with_warnings (terminal, no retry)
                                 └── all stages clean ─────────────┼──► completed (terminal, no retry)

failed (manual_retry_count < 2)
   │
   ├── POST /api/onboarding/initial-run/retry (0 active sources) ──► skipped (terminal, no retry)
   └── POST /api/onboarding/initial-run/retry (>= 1 active source) ─► queued (gen=N+1, manual_retry_count++)
```

**Terminal-state lock-in invariant**: Once a row reaches `completed`, `completed_with_warnings`, or `skipped`, NO endpoint and NO background worker may transition it back to `queued` or `running`.

---

## 2. Reused Shared & Personal Entities (No Schema Changes)

- **`sources` / `user_sources`**: Read to determine the triggering user's active (`enabled = True`) source IDs; shared `sources` rows are never duplicated per user.
- **`feed_items` / `content_clusters` / `cluster_items`**: Populated and reused in the shared global layer; `raw_payload` remains immutable after ingestion.
- **`source_comments` / `community_opinion_summaries`**: Populated via existing `source_sync` comment ingestion and `CommunityOpinionService` (reusing existing comment-count threshold and fingerprint dedup).
- **`user_interests` / `user_item_scores`**: Read/written via `UserRelevanceService` synchronously during the initial run when the user has interests.

---

## 3. Frontend State Model

### Redux Slice: `onboarding` (`frontend/src/store/onboardingSlice.ts`)

```ts
export type InitialRunStatus =
  | 'not_started'
  | 'queued'
  | 'running'
  | 'completed'
  | 'completed_with_warnings'
  | 'skipped'
  | 'failed';

export type InitialRunReasonCode =
  | 'no_active_sources'
  | 'waiting_for_lock'
  | 'partial_source_failure'
  | 'partial_ai_failure'
  | 'partial_enrichment_failure'
  | 'all_sources_failed'
  | 'ai_provider_failed'
  | 'lock_busy_exhausted'
  | 'lock_lost'
  | 'stalled_timeout'
  | 'dispatch_failed'
  | 'internal_error';

export interface InitialRunStatusResponse {
  status: InitialRunStatus;
  is_active: boolean;
  generation: number;
  sources_total: number;
  sources_processed: number;
  sources_failed: number;
  items_collected: number;
  items_analyzed: number;
  items_reused: number;
  reason_code: InitialRunReasonCode | null;
  message: string | null;
  can_retry: boolean;
  manual_retries_used: number;
  manual_retries_remaining: number;
  queued_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  updated_at: string | null;
}

export interface OnboardingState {
  run: InitialRunStatusResponse | null;
  fetchStatus: 'idle' | 'loading' | 'succeeded' | 'failed';
  activeFetchRequestId: string | null;
  completing: boolean;
  retrying: boolean;
  error: string | null;
  dismissedKey: string | null;
}
```

### Local Persistence (`localStorage`)
- **Key**: `upivo_initial_run_dismissed_v1`
- **Value**: string token `"{userId}:{generation}:{status}"` (e.g., `"42:1:completed"`).
- **Behavior**:
  - Written when the user dismisses a terminal initial-run banner on `FeedPage`.
  - Cleared on account deletion (`deleteAccountThunk.fulfilled`).
  - Because `generation` increments on manual retry (`1 -> 2`), a previously dismissed `failed` banner does not suppress a newly retried run's outcome.
  - Guest mode never reads or writes this key and never dispatches any `onboarding` API thunk.
