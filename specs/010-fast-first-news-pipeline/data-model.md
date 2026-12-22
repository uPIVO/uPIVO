# Data Model: Fast First Processed News Card (< 10 Seconds)

**Feature**: `010-fast-first-news-pipeline` | **Date**: 2026-12-22

## Migration Summary

**Database migrations required: None (0 Alembic revisions).**

All durable entities (`feed_items`, `content_clusters`, `cluster_items`, `user_item_scores`, `feed_item_images`, `source_comments`, `community_opinion_summaries`, `user_initial_runs`, `user_manual_runs`) already exist with the required columns and indexes. Transient streaming events and background enrichment lifecycle indicators use Redis with explicit TTLs, preserving PostgreSQL as the single source of truth for durable content and run records.

---

## 1. Durable PostgreSQL Entities (Unchanged Schema, Refined State Transitions)

### 1.1 `FeedItem` (`feed_items`)

Existing `processing_status` enum (`ProcessingStatus`): `pending | processing | normalized | processed | failed`.

**Refined Streaming State Machine (Personal Runs)**:

```text
pending
  │  (source text-only fetch completes; incremental normalize + cluster under normalize_cluster_lock)
  ▼
processing  ◄── invisible in GET /api/feed (VISIBLE_PROCESSING_STATUSES = {NORMALIZED, PROCESSED})
  │
  ├── [AI summary + importance (+ parallel personal_relevance if interests exist) succeed]
  │     ▼
  │   processed  ──► immediately visible in GET /api/feed + SSE `card_ready` emitted
  │                  ──► background Celery task `enrichment.enrich_content_unit` dispatched
  │
  ├── [Late duplicate attached to already-processed standalone/cluster]
  │     ▼
  │   processed  (linked via ClusterItem with is_primary=False; existing summary/scores preserved)
  │
  └── [Base AI summary/importance fails permanently]
        ▼
      failed  (recorded in run failure counters; does not leak raw card)
```

**Invariants**:
- Items beyond the run's `ai_limit` (default `15`) remain `pending` (not flipped to `normalized` or `processing`), so they do not appear as raw un-summarized cards in `/feed` during the personal run.
- External AI calls (`summary`, `importance`, `relevance`) ALWAYS execute outside open DB transactions (Constitution Principle II).
- `last_comments_synced_at` is no longer populated on the critical path; it is written by the background enrichment task after comment/media processing completes.

### 1.2 `ContentCluster` (`content_clusters`) & `ClusterItem` (`cluster_items`)

**Late-Attach Preservation Invariants (FR-003)**:
- **Case A — Existing `ContentCluster` already has `summary IS NOT NULL`**:
  - Attaching a newly arrived `FeedItem` inserts a `ClusterItem(cluster_id, feed_item_id, is_primary=False)`.
  - `ContentCluster.title`, `summary`, `importance_score`, `ai_metadata`, and existing `UserItemScore` rows MUST NOT be invalidated or cleared.
  - The newly attached `FeedItem` is marked `ProcessingStatus.PROCESSED` without running AI analysis.
- **Case B — Existing standalone `FeedItem` (`A`) is already `PROCESSED` (`summary IS NOT NULL`), and late `FeedItem` (`B`) matches it**:
  - Create `ContentCluster` copying `A.title`, `A.summary`, `A.importance_score`, `A.ai_metadata` (preserving `summary_lineage_fingerprint`).
  - Insert `ClusterItem(cluster_id, A.id, is_primary=True)` and `ClusterItem(cluster_id, B.id, is_primary=False)`.
  - Migrate existing `UserItemScore` rows for `feed_item_id = A.id` to `cluster_id = cluster.id, feed_item_id = NULL` inside the same transaction (respecting the `CHECK` constraint that exactly one of `feed_item_id` or `cluster_id` is non-null).
  - Mark `B.processing_status = PROCESSED` without regenerating AI summary or scores.
- **Case C — Neither item is `PROCESSED` yet**:
  - Standard existing `cluster_feed` behavior applies (cluster created with `summary=None`, queued for AI analysis as a single cluster unit).

### 1.3 `UserInitialRun` (`user_initial_runs`) & `UserManualRun` (`user_manual_runs`)

No schema changes. Behavioral refinements:
- **Incremental counter updates**: After each ready card commits (and on each source completion), the run updates `sources_processed`, `sources_failed`, `items_collected`, `items_analyzed`, `items_reused`, and `updated_at` (heartbeat) via the existing `touch` adapter method. This ensures mid-run page reloads see live progress counters and prevents false staleness timeouts.
- **Terminal transition decoupled from background enrichment**: Both run tables transition to `completed` / `completed_with_warnings` / `failed` immediately after all active sources and eligible AI units finish — **never** waiting for image downloads, comment collection, or Community Opinion generation.
- **Stale-run & generation guards preserved**: `generation` check in `UserInitialRun` and `(id, user_id, status)` guard in `UserManualRun` remain authoritative for every heartbeat and finalization write.

---

## 2. Ephemeral Redis State & Pub/Sub Channels

### 2.1 Background Enrichment Status Key

- **Key**: `upivo:enrichment:{kind}:{unit_id}` where `kind ∈ {"feed_item", "cluster"}`, `unit_id: int`.
- **TTL**: `600` seconds (10 minutes). Auto-expires on worker crash so `BreakdownPage` can never show an infinite pending spinner.
- **Value** (JSON string):
  ```json
  {
    "media": "pending",
    "opinion": "pending",
    "updated_at": "2026-12-22T14:05:00Z"
  }
  ```
- **Allowed State Values**:
  - `media`: `"idle"` (default when key absent) | `"pending"` | `"completed"` | `"failed"`
  - `opinion`: `"idle"` (default when key absent) | `"pending"` | `"completed"` | `"not_applicable"` | `"failed"`
- **Lifecycle**:
  1. Written as `{"media": "pending", "opinion": "pending"}` right before dispatching Celery task `enrichment.enrich_content_unit`.
  2. Media stage completes (images downloaded or 0 images in source) → atomically updates `media` to `"completed"` (or `"failed"` on error) and publishes `item_enriched`.
  3. Comments + Community Opinion stage completes → atomically updates `opinion` to `"completed"` (opinion generated), `"not_applicable"` (`< 3` meaningful comments), or `"failed"` (fetch/LLM error), and publishes `item_enriched`.
  4. Missing key or Redis read error in `GET /api/feed/{item_id}` → degrades safely to `{"media": "idle", "opinion": "idle"}` (zero spinner, zero 500 errors).

### 2.2 Redis Pub/Sub Channels

| Channel Pattern | Publisher | Subscriber | Purpose |
|---|---|---|---|
| `upivo:events:user:{user_id}` | `personal_run.py` (streaming pipeline) | `GET /api/feed/stream` (FastAPI) | Real-time `card_ready` and `run_status` push during an active personal run |
| `upivo:events:item:{kind}:{unit_id}` | `workers/tasks.py` (`enrichment.enrich_content_unit`) | `GET /api/feed/{item_id}/events` (FastAPI) | Real-time `item_enriched` push to open `BreakdownPage` views |

---

## 3. In-Memory Pipeline Coordination Structures (Per Personal Run)

### 3.1 `SourceQuotaAllocator`

Coordinates fair AI-unit quota across `N` active sources in a single personal run (`ai_limit`, default `15`):
- **Initial allocation**: Each active `source_id` receives `base_quota = ai_limit // N` slots; remainder `ai_limit % N` goes immediately into `shared_overflow_pool`.
- **Reservation on source arrival**: When `source_id` yields `k` new candidate units, it immediately claims up to `min(k, remaining_base[source_id])` from its own share, plus any available slots from `shared_overflow_pool` if `k > remaining_base[source_id]` and all other sources either completed or already have their base share reserved.
- **Redistribution on completion/failure**: When `source_id` finishes with fewer than `base_quota` units (or fails), its unused `remaining_base[source_id]` moves to `shared_overflow_pool`, immediately unblocking queued overflow items from other active sources.
- **Hard cap invariant**: Total granted AI slots across the entire run NEVER exceeds `ai_limit`.

### 3.2 `FeedState` Additions (Frontend Redux — `frontend/src/store/feedSlice.ts`)

Additive client-side state for incremental `/feed` delivery without scroll jumps:
- `pendingNewItems: FeedItemListItem[]` — newly arrived `card_ready` cards buffered while user is scrolled down (`scrollY > 120`).
- `streamStatus: 'idle' | 'connecting' | 'connected' | 'fallback_polling'` — tracks SSE transport vs polling fallback for active runs.
- `enrichmentByItemId: Record<number, { media: EnrichmentStageStatus; opinion: EnrichmentStageStatus }>` — tracks background enrichment state on `BreakdownPage`.

---

## 4. Validation & Security Rules

- **Summary `feed_lead` guardrail**: Target `1–2` sentences (`220–260` chars); hard guard ceiling `350` chars (`SUMMARY_FEED_LEAD_MAX_CHARS = 350`). If initial JSON output has `len(feed_lead) > 350`, allow at most `1` follow-up shortening turn using the exact prior `[system, user, assistant]` messages plus a concise shortening user message; validate all 3 fields (`title`, `feed_lead`, `deep_breakdown`) are non-empty after parsing.
- **No cross-user leakage**: `GET /api/feed/stream` derives `user_id` strictly from the fail-closed JWT principal (`get_current_user`). `GET /api/feed/{item_id}/events` verifies `feed_item_visible(user_id)` before subscribing to the shared item channel.
- **Read-only HTTP invariant**: Neither SSE endpoint nor `GET /api/feed*` ever triggers source collection, AI calls, or background task dispatch.
