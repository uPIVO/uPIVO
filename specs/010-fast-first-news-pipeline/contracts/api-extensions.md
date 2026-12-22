# Contract: REST Extensions, AI Adapter Config, and Background Enrichment Task

**Feature**: `010-fast-first-news-pipeline` | **Date**: 2026-12-22

---

## 1. Additive REST Extension: `GET /api/feed/{item_id}`

Extends `FeedItemDetail` (`backend/app/schemas/feed.py` and `frontend/src/types/api.ts`) with a non-breaking optional `enrichment` object (defaults to `{"media": "idle", "opinion": "idle"}`). Existing fields (`images`, `community_opinion`, `comments`, `summary`, `deep_summary`, etc.) remain 100% unchanged.

```json
{
  "id": 104,
  "title": "...",
  "summary": "...",
  "deep_summary": "...",
  "images": [],
  "community_opinion": null,
  "comments": [],
  "enrichment": {
    "media": "pending",
    "opinion": "pending"
  }
}
```

### Field Semantics
- `enrichment.media`: `"idle" | "pending" | "completed" | "failed"`
- `enrichment.opinion`: `"idle" | "pending" | "completed" | "not_applicable" | "failed"`
- **Backward Compatibility**: Clients ignoring `enrichment` continue working without change. Items without an active Redis enrichment key return `{"media": "idle", "opinion": "idle"}`.

---

## 2. AI Adapter & Configuration Contract (`backend/app/core/config.py`, `backend/app/ai/`)

### New Environment / `Settings` Fields (All Optional with Safe Defaults)

| Setting | Env Var | Default | Purpose |
|---|---|---|---|
| `llm_reasoning_enabled` | `LLM_REASONING_ENABLED` | `False` | When `False` on `OpenRouterAdapter`, includes `"reasoning": {"enabled": False}` in chat completion payload |
| `summary_feed_lead_max_chars` | `SUMMARY_FEED_LEAD_MAX_CHARS` | `350` | Guard ceiling for `feed_lead`; triggers at most 1 cache-preserving follow-up shortening turn if exceeded |
| `personal_relevance_timeout_seconds` | `PERSONAL_RELEVANCE_TIMEOUT_SECONDS` | `10.0` | Bounded per-item timeout for parallel personal relevance scoring before graceful degradation |
| `enrichment_status_ttl_seconds` | `ENRICHMENT_STATUS_TTL_SECONDS` | `600` | TTL for Redis `upivo:enrichment:{kind}:{unit_id}` status keys |
| `db_pool_size` | `DB_POOL_SIZE` | `10` | SQLAlchemy connection pool base size |
| `db_max_overflow` | `DB_MAX_OVERFLOW` | `20` | SQLAlchemy connection pool overflow |

### `OpenRouterAdapter` Single-Call + Bounded Overflow Shortening Contract
- **Standard Path (1 call)**:
  - Payload:
    ```json
    {
      "model": "@preset/deep-seek-v4-flash-via-direct-deep-seek-provider",
      "reasoning": { "enabled": false },
      "messages": [
        { "role": "system", "content": "<content-summary-v6 system prompt>" },
        { "role": "user", "content": "<normalized content JSON>" }
      ]
    }
    ```
  - Note: Omit `"reasoning"` if `llm_reasoning_enabled=True`. Keep `system` + `user` prefix byte-identical for prompt caching.
- **Overflow Guard (at most 1 follow-up turn, only if `len(parsed.feed_lead) > summary_feed_lead_max_chars`)**:
  - Appends `{"role": "assistant", "content": raw_initial_response}` and a short Russian user instruction asking to shorten ONLY `feed_lead` to 1–2 sentences (`220–260` characters) while keeping `title` and `deep_breakdown` intact and returning valid JSON.
  - If the follow-up fails or is still slightly over ceiling, accept the best valid structured JSON rather than failing the item or hard-truncating mid-sentence.
- **Client Reuse**: `OpenRouterAdapter`, `JevImportanceAdapter`, and `JevRelevanceAdapter` support `async with adapter:` (or shared `httpx.AsyncClient`) so a personal run reuses TCP/TLS connections across all items.

---

## 3. Celery Background Enrichment Task Contract (`backend/app/workers/tasks.py`)

### Task: `enrichment.enrich_content_unit`
- **Arguments**: `kind: Literal["feed_item", "cluster"]`, `unit_id: int`
- **Trigger**: Dispatched via `.delay(kind, unit_id)` immediately after a ready card commits `processing_status = PROCESSED` (only when media/comments have not yet been synced, i.e., `last_comments_synced_at IS NULL` on member `FeedItem`s).
- **Execution Order (strictly off feed critical path)**:
  1. **Media Download**: For each member `FeedItem` of the unit, download and persist images via `ingest_item_images` (offloaded off event loop / using async `httpx` or threadpool). Update Redis `enrichment.media` → `"completed"` (or `"failed"`), publish `item_enriched`.
  2. **Comments Collection**: Fetch bounded comments per source type (`habr`, `reddit`, `youtube`, `telegram`), upsert into `source_comments`, set `last_comments_synced_at = now(UTC)`.
  3. **Community Opinion**: Run `CommunityOpinionService.refresh_for_feed_item` / `refresh_for_cluster` (outside DB transactions). Update Redis `enrichment.opinion` → `"completed"` (if opinion created/updated), `"not_applicable"` (if `< 3` meaningful comments), or `"failed"` (on error), publish `item_enriched`.
- **Failure Isolation Invariant (FR-010)**:
  - Bounded retries (`max_retries=2`, exponential backoff) on transient network/provider errors.
  - Exhausted failures log structured diagnostics, set Redis stage to `"failed"`, publish `item_enriched`, and **NEVER** modify `FeedItem.processing_status`, `ContentCluster`, `UserInitialRun`, or `UserManualRun`.

---

## 4. Stage Timing Observability Contract (`629e681` Preservation)

Preserve all existing Russian structured timing log lines from `629e681` (`app.services.source_sync`, `app.pipeline.run`, `app.pipeline.analysis`, `app.services.community_opinion`, `app.services.user_relevance`, `app.pipeline.personal_run`) and extend `app.pipeline.personal_run` summary log with:
- `first_card_ready_ms`: elapsed wall-clock milliseconds from run start (`claim`) to first `card_ready` commit + SSE publish (the primary `< 10000 ms` SLA metric).
- `background_enrichment_dispatched`: count of `enrichment.enrich_content_unit` tasks enqueued.
