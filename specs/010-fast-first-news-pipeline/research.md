# Phase 0 Research: Fast First Processed News Card (< 10 Seconds)

**Feature**: `010-fast-first-news-pipeline` | **Date**: 2026-12-22

This document consolidates verified empirical evidence (`bench-run.log`, `deepseek-reasoning-ab.md`, `fast-pipeline-research-facts.md`) and codebase architecture findings to resolve all technical decisions before Phase 1 design.

---

## 1. Summary Latency Root Cause & Non-Reasoning Single-Call Configuration

- **Decision**: Retain the existing OpenRouter DeepSeek preset (`@preset/deep-seek-v4-flash-via-direct-deep-seek-provider`, routed to `deepseek/deepseek-v4.1-flash-1214` via DeepSeek direct) and disable hidden reasoning via explicit request configuration (`reasoning: {"enabled": false}`, controlled by `LLM_REASONING_ENABLED=false` in `Settings`). Keep the standard path as a single call producing `{"title", "feed_lead", "deep_breakdown"}` with tightened `analysis_policy.toml` instructions (`content-summary-v6`), plus a guard ceiling of `350` characters on `feed_lead` allowing at most **one** cache-preserving follow-up shortening turn in the same message prefix (`[system, user, assistant, user_shorten]`).
- **Rationale**:
  - Live A/B testing (`deepseek-reasoning-ab.md`, 8 real `feed_items` across Habr, Reddit, YouTube, Telegram, alternating `A,B`/`B,A` on a single `httpx.AsyncClient`):
    - **Default (Arm A)**: `p50 22.63 s` (`min 11.31 s`, `max 36.09 s`), `p50 3077.5` reasoning tokens, `$0.0235` total (`$0.00294/item`), `8/8` valid JSON.
    - **Reasoning disabled (Arm B)**: `p50 4.67 s` (`min 2.94 s`, `max 9.12 s`), `0` reasoning tokens, `$0.0067` total (`$0.00084/item`, **3.5x cheaper**, **4.8x faster**), `8/8` valid JSON with all 3 required fields.
  - DeepSeek V4.1 Flash defaults to `reasoning.effort = "high"` (`64K` default `max_tokens`); setting `reasoning.exclude = true` only hides tokens without reducing latency/cost, and lowering `max_tokens` without disabling reasoning returns empty `content` with `finish_reason: "length"`.
  - DeepSeek `response_format: {"type": "json_object"}` has a known gotcha (invalid JSON can be replaced by spaces `U+0020` with `finish_reason: "stop"`), so `summary_parser.py` must continue validating non-empty parsed JSON and all 3 required fields.
  - Quality regressions observed in Arm B (promo code `FIRESHIPMCP` leak, longer `feed_lead` up to ~380 chars, minor typo/formatting drift) are addressed by tightening `content-summary-v6` instructions + the `350`-char `feed_lead` guard with at most 1 follow-up shortening turn (reusing the exact `[system, user]` prefix for automatic OpenRouter sticky prompt caching).
- **Alternatives considered**:
  - *Switching to OpenAI `gpt-6-luna` (`$0.10/$0.50`, TTFT ~1.3 s)*: Rejected — Russia is unsupported (`unsupported_country_region_territory`, ToS §16.12 suspension risk), and spec explicitly locks the existing OpenRouter DeepSeek preset.
  - *Two-stage summarization (`title`+`feed_lead` fast, `deep_breakdown` lazy)*: Rejected by spec clarification — breaks immediate full-breakdown readiness when opening a card and adds a second paid LLM call per item.
  - *Cerebras/Groq `gpt-oss-120b` or Gemini Flash-Lite*: Rejected — weak Russian quality (`75.8%` NurseBench on `gpt-oss-120b`) or Russia geo-restrictions on Gemini.

---

## 2. Critical-Path Latency Budget & Per-Item Streaming Pipeline

- **Decision**: Replace the sequential stage-barrier orchestration in `personal_run.py` / `source_sync.py` / `analysis.py` with a **per-item streaming pipeline** for personal runs (`006`, `008`, `009`):
  1. **Parallel text-only source fetch**: Fetch all active user sources concurrently (`asyncio.gather` / `asyncio.TaskGroup`) with `include_media_and_comments=False`. Offload synchronous connectors (`YouTubeConnector.fetch`, `sync_reddit`) via `asyncio.to_thread(...)` so the event loop and `run_with_lock_watchdog` remain responsive.
  2. **Incremental normalize & cluster**: As each source finishes fetching, immediately normalize and cluster its newly collected items under a short serialized `asyncio.Lock` (`normalize_cluster_lock`, ~5–25 ms per batch) so parallel sources never deadlock on `ContentCluster`/`FeedItem` row locks.
  3. **Fair per-source AI quota reservation**: Reserve `floor(ai_limit / N)` AI slots per active source (for `N` active sources, default `ai_limit=15`). Track per-source completion; whenever a source finishes with fewer items than its base share or fails, immediately release unused slots into a shared overflow pool for remaining active sources.
  4. **Per-item AI execution with immediate publication**: Push eligible items immediately into an `asyncio.Queue` consumed by `enrichment_concurrency` (default `4`) async workers:
     - Transition queued/claimed unit to `ProcessingStatus.PROCESSING` so `GET /api/feed` never exposes raw un-summarized or un-scored cards mid-run.
     - Run single-call `summary` (~3–5 s) using a **shared persistent `httpx.AsyncClient`** per run (eliminating per-request TLS handshake overhead).
     - Immediately after `summary`, run `importance` (Jev, ~0.55 s) and — if the user has active interests — `personal_relevance` (Jev, ~0.6–0.8 s typical) **in parallel** via `asyncio.gather`, using a shared persistent `httpx.AsyncClient` for Jev and a bounded timeout (`PERSONAL_RELEVANCE_TIMEOUT_SECONDS = 10.0`) with graceful degradation on timeout/error (publish card without hiding it; mark run `completed_with_warnings`).
     - Persist `summary`, `importance_score`, `ai_metadata`, `processing_status = PROCESSED`, and `UserItemScore` in a single short DB transaction (external AI calls stay strictly outside DB transactions per Constitution Principle II).
     - Publish `card_ready` event to Redis Pub/Sub immediately, and enqueue non-blocking Celery tasks for (a) background media + comments + Community Opinion enrichment and (b) relevance scoring for *other* eligible users.
- **Latency Budget Verification** (using measured `bench-run.log` + `deepseek-reasoning-ab.md` figures):
  - Fast source text-only fetch (Habr `1.16 s` / Telegram `1.23 s`) + incremental normalize/cluster (`~0.02 s`) + non-reasoning summary (`2.9–4.7 s` p50) + parallel `importance` & `personal_relevance` (`~0.6–0.8 s` typical) + DB commit & SSE emit (`~0.03 s`) = **`~4.8–6.8 s` typical (< 10 s target)**, down from `57.14 s` to first commit (`134.26 s` total).
- **Alternatives considered**:
  - *Keep stage barriers (`collect all` → `normalize all` → `analyze all`)*: Rejected — YouTube text fetch alone takes `6.08 s` (and slow/failing sources delay everything), making `< 10 s` unachievable.
  - *Drop `PostgresAdvisoryLock` entirely*: Rejected — breaks `006`/`008`/`009` lock-contention guarantees (FR-011) and risks concurrent scheduled/personal cluster races. Offloading sync IO to threads fixes lock watchdog responsiveness while preserving the existing lock contract.

---

## 3. Real-Time Incremental Delivery: FastAPI Native SSE + Redis Pub/Sub with Polling Fallback

- **Decision**: Add two narrow, authenticated Server-Sent Events (SSE) endpoints using FastAPI `0.142.2` native `from fastapi.sse import EventSourceResponse, ServerSentEvent` backed by `redis.asyncio` Pub/Sub, with automatic fallback to existing visibility-aware polling:
  - `GET /api/feed/stream`: Authenticated user stream (`upivo:events:user:{user_id}`), opened by `/feed` **only while a personal run is active**, delivering `card_ready` and `run_status` events and closing automatically upon terminal status.
  - `GET /api/feed/{item_id}/events`: Authenticated item stream (`upivo:events:item:{kind}:{unit_id}`), opened by `BreakdownPage` (`/item/:id`) **only while background enrichment (`media` or `opinion`) is `pending`**, delivering `item_enriched` events and closing upon terminal enrichment status.
  - Proxy configuration: Add `flush_interval -1` in `deploy/Caddyfile` for SSE routes and emit `Cache-Control: no-cache`, `X-Accel-Buffering: no`, and `: ping` keep-alive frames every `15 s`.
- **Rationale**:
  - FastAPI `0.142.2` (already locked in `uv.lock`) includes native `fastapi.sse.EventSourceResponse` (since `0.135.0`) — zero new Python dependencies.
  - `redis>=5,<8` (already installed) includes `redis.asyncio` for non-blocking Pub/Sub inside FastAPI's event loop.
  - Browser `EventSource(url, { withCredentials: true })` natively sends the primary `HttpOnly; SameSite=Lax` `upivo_session` cookie, preserving fail-closed dual-mode auth (Constitution Principle III).
  - Keeping SSE connections strictly scoped to active runs / pending enrichments avoids idle open connections and scales cleanly on single-node Docker Compose / Caddy deployments.
  - Automatic fallback to visibility-aware polling (`3000 ms` on `/feed`, `2500 ms` bounded to `60 s` on `BreakdownPage`) guarantees resilience if Redis is unavailable, a corporate proxy drops SSE, or an `EventSource` connection resets.
- **Alternatives considered**:
  - *Short polling only (1–2 s)*: Rejected as primary transport — adds up to 2 s wasted latency against a `< 10 s` SLA and creates unnecessary DB load on `GET /api/feed` when multiple items finish rapidly. Kept as automatic fallback.
  - *WebSockets*: Rejected (YAGNI) — bidirectional channel is unnecessary for server-to-client push, complicates auth/reconnect semantics, and adds operational overhead compared to standard HTTP/SSE.

---

## 4. Background Enrichment State & Zero-Migration Design

- **Decision**: Move image downloading (`media.py`), comment collection (`source_sync.py` / `comments.py`), and Community Opinion generation (`community_opinion.py`) into a dedicated Celery task (`enrichment.enrich_content_unit`) dispatched per ready card after `PROCESSED` commit. Track transient in-flight enrichment status (`media`: `idle|pending|completed|failed`, `opinion`: `idle|pending|completed|not_applicable|failed`) in Redis with a `600 s` TTL (`upivo:enrichment:{kind}:{unit_id}`), exposed as an additive `enrichment` object on `GET /api/feed/{item_id}`. **Zero database migrations are required.**
- **Rationale**:
  - `bench-run.log` confirmed media+comments (`36.37 s`: Habr images `21.34 s`, YouTube images+comments `10.72 s`, Telegram `2.10 s`) plus Community Opinion (`26.20 s`) accounted for `62.57 s` (`46.6%` of total run time). Removing them from the critical path yields `0 ms` critical-path cost.
  - Durable enriched artifacts (`feed_item_images`, `source_comments`, `community_opinion_summaries`, `feed_items.last_comments_synced_at`) remain stored in PostgreSQL exactly as today.
  - Using Redis with a `600 s` TTL for transient pending status avoids Alembic schema churn (no merge conflict with unmerged `fix/parsers-dedup-retry-textless`), handles both `feed_item` and `cluster` targets uniformly, guarantees legacy/existing items default to `idle` (never showing a stuck spinner), and guarantees a crashed worker cannot leave an infinite pending indicator on `BreakdownPage`.
  - Background enrichment failures are logged with full diagnostics, set Redis status to `failed` (so `BreakdownPage` clears the subtle loading indicator cleanly), publish `item_enriched`, and never mutate `UserInitialRun` / `UserManualRun` status.
- **Alternatives considered**:
  - *Adding `enrichment_status` columns to `feed_items` and `content_clusters` via Alembic*: Rejected — adds migration overhead, requires sweeper logic for crashed workers, and increases merge conflict surface with sibling branches while storing purely ephemeral task-lifecycle state.

---

## 5. Late-Attach Clustering & Visibility Invariants

- **Decision**:
  1. **Late-attach preservation in `clustering/persist.py`**: When `cluster_feed` runs incrementally for a late-arriving source and attaches a new `FeedItem` to an existing `ContentCluster` that already has a valid `summary` (or merges a late `FeedItem` with an already-`PROCESSED` standalone `FeedItem`):
     - If attaching to an already-summarized `ContentCluster`: append the `ClusterItem` link (`is_primary=False`) WITHOUT calling `repository.invalidate_target(session, kind="cluster", ...)` and WITHOUT changing `row.title` or clearing `summary`/`importance_score`/`UserItemScore`.
     - If forming a new `ContentCluster` from an already-`PROCESSED` standalone `FeedItem` (the fast-source card already visible in `/feed`) + a late un-processed `FeedItem`: promote the already-`PROCESSED` item as `is_primary=True`, copy its `title`, `summary`, `importance_score`, and `ai_metadata` onto the new `ContentCluster`, re-point existing `UserItemScore` rows from `feed_item_id` to `cluster_id` in the same transaction, and mark the late `FeedItem` `PROCESSED` (as a secondary member) without regenerating AI summary or scores.
  2. **In-flight visibility isolation without touching `visibility.py`**: Transition items selected for streaming AI analysis to `ProcessingStatus.PROCESSING` inside the normalize/cluster transaction. Because `VISIBLE_PROCESSING_STATUSES = (ProcessingStatus.NORMALIZED, ProcessingStatus.PROCESSED)` already excludes `PROCESSING`, `GET /api/feed` never shows un-summarized or un-scored in-flight cards during a run, legacy tests seeding `NORMALIZED` rows stay green, and `visibility.py` has **zero** diff (avoiding merge conflict with `fix/parsers-dedup-retry-textless`).
- **Rationale**: Directly enforces FR-003 (zero duplicate cards, zero redundant paid AI calls, stable card text while reading) and FR-006 (cards wait for summary + importance + personal relevance before appearing in `/feed`).

---

## 6. Persistent HTTP Clients & DB Pool Sizing

- **Decision**:
  - Support context-managed lifecycle (`__aenter__`/`__aexit__` or explicit `aclose()`) on `OpenRouterAdapter` and `JevImportanceAdapter`/`JevRelevanceAdapter` when instantiated for a pipeline run, reusing a single `httpx.AsyncClient` with HTTP/2/keep-alive pooling (`max_connections=20`, `max_keepalive_connections=10`).
  - Make SQLAlchemy pool limits configurable in `Settings` (`db_pool_size=10`, `db_max_overflow=20`) in `db/session.py` to accommodate concurrent source fetchers, AI commit sessions, FastAPI requests, and advisory lock connections safely.
  - Offload synchronous image downloads (`download_image_bytes`) and sync connectors (`YouTubeConnector.fetch`, `sync_reddit`, `fetch_youtube_comments`, `RedditClient.fetch_post_comments`) to threads via `asyncio.to_thread(...)` (or async `httpx.AsyncClient` for media).
- **Rationale**: Eliminates repeated TCP/TLS handshakes (~150–400 ms per call) and prevents event-loop starvation that previously broke `run_with_lock_watchdog`.
