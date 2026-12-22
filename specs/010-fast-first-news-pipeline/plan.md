# Implementation Plan: Fast First Processed News Card (< 10 Seconds)

**Branch**: `feat/010-fast-first-news-pipeline` | **Date**: 2026-12-22 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/010-fast-first-news-pipeline/spec.md`

---

## Summary

Reduce time-to-first-fully-processed-news-card in `/feed` from `57.14 s` (total `134.26 s`) to **`< 10 seconds`** across all personal runs (`006` onboarding initial run, `008` live guest run, `009` manual feed refresh) by:
1. Collecting active sources in parallel (text + metadata only, offloading sync connectors via `asyncio.to_thread`, zero media/comments on the critical path) with fair per-source AI quota reservation (`floor(ai_limit / N)` + unused-slot redistribution).
2. Replacing stage barriers with a per-item streaming pipeline: incremental normalize/cluster under a short serialized `asyncio.Lock` (preserving existing summary/scores on late duplicate attach), single-call non-reasoning summary on the existing OpenRouter DeepSeek preset (`reasoning: {"enabled": false}`, tightened `content-summary-v6` prompt + `350`-char `feed_lead` overflow guard with max 1 cache-preserving follow-up turn), parallel `importance` + `personal_relevance` (bounded timeout + graceful degradation), persistent `httpx.AsyncClient` reuse, and immediate per-card commit + publication.
3. Streaming incremental updates via FastAPI `0.142.2` native SSE (`GET /api/feed/stream`, `GET /api/feed/{item_id}/events`) backed by `redis.asyncio` Pub/Sub with automatic visibility-aware polling fallback, auto-inserting cards at top/empty and queuing behind `«Показать новые (N)»` when scrolled down.
4. Moving image downloads, comment collection, and Community Opinion (`«Мнение общества»`) strictly to background Celery enrichment (`enrichment.enrich_content_unit`) with ephemeral Redis status (`600 s` TTL) and auto-hydration on opened `BreakdownPage` (`/item/:id`), requiring **zero database migrations**.

---

## Technical Context

**Language/Version**: Python `3.12` (`backend/`), TypeScript `~5.8.3` / React `19.1` (`frontend/`)

**Primary Dependencies**:
- Backend: FastAPI `0.142.2` (native `fastapi.sse.EventSourceResponse`), SQLAlchemy `2.x`, Alembic, Celery `5.4+`, `redis>=5,<8` (sync + `redis.asyncio`), `httpx>=0.27`, `telethon`, `pyjwt` — **zero new dependencies**.
- Frontend: React `19.1`, Redux Toolkit `2.6`, React Router `7.5`, `axios`, Tailwind CSS v4 + `shadcn/ui`, native browser `EventSource` — **zero new dependencies**.

**Storage**: PostgreSQL 16 (unchanged schema — **0 Alembic migrations**), Redis 7 (existing broker/cache + Pub/Sub channels + ephemeral `600 s` TTL enrichment status keys), local managed media storage.

**Testing**: Backend `uv run ruff check .` and `uv run pytest` (`backend/tests/`); Frontend `npm run lint`, `npm run typecheck`, `npm run test` (Vitest + Testing Library).

**Target Platform**: Linux server (Docker Compose with `postgres:16-alpine`, `redis:7-alpine`, `api`, `worker`, `beat`, Caddy reverse proxy `deploy/Caddyfile`) + mobile-first (`320px`/`390px`) and desktop web browsers.

**Project Type**: Full-stack web application (`backend/` + `frontend/` + `deploy/`).

**Performance Goals**:
- Time to first fully processed card in `/feed`: **`< 10 s`** under normal availability of ≥1 fast source and AI providers (`~4.8–6.8 s` expected typical: `1.2 s` fast fetch + `0.02 s` normalize/cluster + `3–4.7 s` non-reasoning summary + `0.6–0.8 s` parallel importance/relevance).
- Critical-path time spent on images, comments, or Community Opinion: **`0 ms`**.
- Zero scroll-position jumps during incremental card arrival when scrolled down.

**Constraints**:
- Retain exact OpenRouter DeepSeek preset (`@preset/deep-seek-v4-flash-via-direct-deep-seek-provider`, no provider switch, no OpenAI/GPT) and single-call summary path (`title` + `feed_lead` + `deep_breakdown`).
- External AI calls strictly outside open DB transactions; never share a SQLAlchemy `Session` across concurrent coroutines/threads.
- Preserve all `006`, `008`, `009` security/cost/quota/lock guarantees and `629e681` stage timing logs.
- No modifications to unmerged sibling branch `fix/parsers-dedup-retry-textless` (`6e513bd`).

**Scale/Scope**: Personal runs up to `5` publications/source, `15` AI-analyzed units/run, `enrichment_concurrency=4`, single-node Docker Compose + Caddy deployment.

---

## Constitution Check

*GATE: Evaluated before Phase 0 and re-verified after Phase 1 design.*

| Principle | Pre-Design | Post-Design | Verification Notes |
|---|---|---|---|
| **I. Shared Data Model & Layer Boundaries** | PASS | PASS | Global catalog (`feed_items`, `content_clusters`) stays shared; late-attach preserves existing cluster/card without duplication; `GET /api/feed*` and SSE endpoints are strictly read-only and never trigger collection/AI. |
| **II. Provider-Neutral Connectors & AI Adapters** | PASS | PASS | `llm_reasoning_enabled` and `summary_feed_lead_max_chars` are adapter-level config in `OpenRouterAdapter` behind `app/ai/base.py` & `factory.py`; all AI calls stay strictly outside DB transactions; shared catalog reuse skips redundant paid AI calls. |
| **III. Security, Auth & Secret Hygiene** | PASS | PASS | Both new SSE endpoints require fail-closed `get_current_user` (HS256 JWT, `HttpOnly; SameSite=Lax` cookie primary, Bearer fallback only when no cookie), derive `user_id` strictly from JWT principal, verify `feed_item_visible(user.id)` on item stream, and redact internal errors. No new public endpoints (ADRs `0001`/`0002` unaffected). |
| **IV. Migration-Driven Schema Evolution** | PASS | PASS | **0 Alembic migrations** required; existing schema reused intact; `alembic check` stays clean. |
| **V. Verifiable Quality & Honest Failures** | PASS | PASS | Unit + integration tests for streaming pipeline, late-attach clustering, SSE auth/disconnect, background enrichment isolation, and `006`/`008`/`009` regressions; partial/full failures surface honestly (`completed_with_warnings` / `failed`), background enrichment failures logged honestly without reverting completed runs. |
| **VI. Spec-First Simplicity (YAGNI)** | PASS | PASS | Zero new libraries/containers; uses built-in FastAPI `0.142.2` SSE, existing `redis.asyncio`, existing Celery worker, and existing `ProcessingStatus.PROCESSING` enum value. |
| **Language Policy** | PASS | PASS | All Spec Kit artifacts in English; UI copy/Russian strings (`«Показать новые (N)»`, `«Мнение общества»`, `docs/DESIGN.md` terms) preserved literally. |

**Gate Result**: **PASS** (zero violations, no Complexity Tracking exceptions required).

---

## Project Structure

### Documentation (this feature)

```text
specs/010-fast-first-news-pipeline/
├── spec.md                       # Clarified feature specification
├── plan.md                       # This file (/speckit-plan output)
├── research.md                   # Phase 0 empirical & architectural decisions
├── data-model.md                 # Phase 1 state machines, Redis keys, invariants
├── quickstart.md                 # Phase 1 runnable validation & test guide
├── contracts/
│   ├── sse-events.md             # SSE endpoints, payloads, proxy & fallback contract
│   └── api-extensions.md         # GET /api/feed/{id} enrichment block, AI config, Celery task
└── tasks.md                      # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
backend/
├── app/
│   ├── ai/
│   │   ├── analysis_policy.toml        # Tighten [summary] -> content-summary-v6 (promo/length rules)
│   │   ├── openrouter.py               # Configurable reasoning.enabled, feed_lead guard (max 1 follow-up), shared AsyncClient
│   │   ├── jev.py                      # Shared AsyncClient support for Jev importance & relevance adapters
│   │   └── factory.py                  # Pass reasoning/lead-guard/client config to adapters
│   ├── api/
│   │   └── feed.py                     # Add GET /api/feed/stream & GET /api/feed/{item_id}/events SSE + enrichment block on detail
│   ├── clustering/
│   │   └── persist.py                  # Late-attach preservation (attach without invalidating published summary/scores)
│   ├── core/
│   │   ├── config.py                   # Add llm_reasoning_enabled, summary_feed_lead_max_chars, personal_relevance_timeout_seconds, db_pool_*
│   │   └── redis.py                    # Add async Redis client helper + Pub/Sub & enrichment status helpers
│   ├── db/
│   │   └── session.py                  # Configurable pool_size / max_overflow from Settings
│   ├── pipeline/
│   │   ├── personal_run.py             # Streaming per-item orchestrator, SourceQuotaAllocator, parallel importance+relevance, SSE publish, first_card_ready_ms
│   │   ├── analysis.py                 # Support single-unit streaming execution + shared adapter clients
│   │   └── run.py                      # Incremental normalize/cluster helper scoped to newly collected source items
│   ├── schemas/
│   │   └── feed.py                     # Additive FeedItemEnrichmentStatus on FeedItemDetail
│   ├── services/
│   │   ├── source_sync.py              # Add parallel text-only fetch (include_media_and_comments=False) + asyncio.to_thread for sync connectors + per-item enrichment helper
│   │   ├── feed.py                     # Populate enrichment status from Redis in get_feed_item_detail; card serializer helper for card_ready SSE
│   │   └── media.py                    # Offload sync download_image_bytes off event loop (to_thread / async client)
│   └── workers/
│       └── tasks.py                    # Add enrichment.enrich_content_unit Celery task (media -> comments -> community opinion + Redis status + SSE)
└── tests/                              # Unit & integration tests for streaming, quota, late-attach, SSE, enrichment, 006/008/009 regressions

frontend/
└── src/
    ├── api/
    │   ├── feedApi.ts                  # SSE EventSource helpers (subscribeFeedStream, subscribeItemEnrichment) + FeedItemDetail enrichment typing
    │   └── client.ts                   # (Unchanged auth cookie semantics)
    ├── components/
    │   └── FeedCard/
    │       └── FeedCard.tsx            # Raise MAX_SUMMARY_LENGTH fallback to 360 so valid ~260–350 char feed_leads are not truncated mid-sentence
    ├── pages/
    │   ├── FeedPage/
    │   │   └── FeedPage.tsx            # SSE subscription during active runs, auto-insert at top/empty, «Показать новые (N)» when scrolled, polling fallback
    │   └── BreakdownPage/
    │       └── BreakdownPage.tsx       # Subtle pending indicator for media/opinion enrichment, SSE auto-hydration + bounded polling fallback, graceful error clear
    ├── store/
    │   └── feedSlice.ts                # pendingNewItems buffer, mergeCardReady, flushPendingNewItems, streamStatus, enrichmentByItemId
    └── types/
        └── api.ts                      # Additive FeedItemEnrichmentStatus on FeedItemDetail

deploy/
└── Caddyfile                           # Add flush_interval -1 for SSE routes (/api/feed/stream, /api/feed/*/events)
```

**Structure Decision**: Preserve the exact existing monorepo layout (`backend/app/*`, `frontend/src/*`, `deploy/`). No new packages, services, or top-level directories are introduced.

---

## Key Architectural Invariants

1. **DB Session & Concurrency Safety**:
   - Every concurrent coroutine (parallel source fetchers, `enrichment_concurrency=4` AI workers) opens and closes its own short-lived SQLAlchemy `Session` via `session_factory`. Never share a `Session` across coroutines or `asyncio.to_thread` workers.
   - All external HTTP/AI calls execute strictly outside open DB transactions (Constitution Principle II).
   - Incremental normalize/cluster runs under a per-run `asyncio.Lock` (`normalize_cluster_lock`, ~5–25 ms) to prevent PostgreSQL `FOR UPDATE` deadlocks between parallel source completions.
2. **Advisory Lock & Stale-Run Guards**:
   - `PostgresAdvisoryLock` (`0x55504956, 84`) and `run_with_lock_watchdog` remain intact; offloading sync connectors (`YouTubeConnector.fetch`, `sync_reddit`) via `asyncio.to_thread` restores event-loop responsiveness so watchdog cancellation works reliably.
   - `generation` (`UserInitialRun`) and `(id, user_id, status)` (`UserManualRun`) guards protect every incremental heartbeat and finalization write.
3. **In-Flight Visibility Isolation**:
   - Units claimed for streaming AI transition to `ProcessingStatus.PROCESSING` inside the normalize/cluster transaction (excluded from `VISIBLE_PROCESSING_STATUSES`), preventing un-summarized or un-scored cards from flashing in `GET /api/feed` on reload or polling fallback without modifying `visibility.py`.
4. **Late-Attach Clustering Preservation**:
   - Attaching a slower source's duplicate to an already-`PROCESSED` cluster or standalone card preserves the published `summary`, `importance_score`, `ai_metadata`, and `UserItemScore` (migrating standalone `UserItemScore.feed_item_id` → `cluster_id` atomically) with zero redundant paid AI calls.
5. **UI Terminology Note**:
   - `BreakdownPage.tsx` currently displays heading `«Мнение сообщества»` (covered by `BreakdownPage.cards.test.tsx`), while `docs/DESIGN.md` does not mandate a separate label and `spec.md` refers to `«Мнение общества»`. Preserve the existing `BreakdownPage` heading consistency during implementation unless Denis requests a copy rename, and strictly avoid forbidden terms (`«кластер»`, `«ранжирование»`).

---

## Overlap with Unmerged Sibling Branch (`fix/parsers-dedup-retry-textless`, `6e513bd`)

Sibling branch `6e513bd` modifies `backend/app/services/source_sync.py`, `backend/app/connectors/habr/client.py`, `backend/app/connectors/reddit/client.py`, `backend/app/services/telegram.py`, and `backend/app/services/visibility.py`.
- **Zero conflict** on `visibility.py`, `habr/client.py`, `reddit/client.py`, and `telegram.py`: this plan intentionally does **not** touch any of those four files.
- **Controlled overlap** on `backend/app/services/source_sync.py`: keep `010` changes strictly modular (add an `include_media_and_comments: bool = True` flag to `sync_source`, a new `sync_sources_parallel_text_only` entry point, and a standalone `enrich_feed_item_media_and_comments` helper) so merging `6e513bd` later is clean and localized.

---

## ADR Recommendation

- **Existing ADRs (`docs/adr/0001`, `0002`)**: **No conflict** — all public-route SSRF, rate-limiting, guest isolation, and fail-closed auth invariants remain untouched.
- **New ADR Recommended**: **Yes — `docs/adr/0003-streaming-feed-sse-and-background-enrichment.md`** (do not create until Denis approves). Rationale: this feature introduces two durable cross-cutting architectural patterns — (1) real-time SSE push via FastAPI native `EventSourceResponse` + Redis Pub/Sub with polling fallback, and (2) decoupling media/comments/Community Opinion into asynchronous background enrichment with ephemeral Redis status — that refine the synchronous `006`/`009` run lifecycle.

---

## Complexity Tracking

No Constitution Check violations; table intentionally empty.
