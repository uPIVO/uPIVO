# ADR-0003: Streaming feed delivery via SSE and background enrichment

- **Date:** 2026-12-22
- **Status:** Accepted

## Context

End-to-end profiling of the personal pipeline (`onboarding_initial_run`, live guest runs, and manual feed refresh) on 4 real sources (`Habr`, `r/localllama`, `Fireship`, `эйай ньюз`) measured `134.26 s` total runtime and `57.14 s` to the first committed `processed` unit in PostgreSQL, while the `/feed` UI waited for terminal completion (`134.26 s`) before reloading.

Two primary bottlenecks prevented achieving `< 10 s` time-to-first-card:
1. Strict stage barriers and synchronous media/comment/opinion work on the critical path (`collect` = `45.30 s`, of which Habr images alone were `21.34 s`; `community_opinion` = `26.20 s`).
2. Default hidden reasoning enabled on DeepSeek (`deepseek/deepseek-v4.1-flash-1214` via OpenRouter preset `@preset/deep-seek-v4-flash-via-direct-deep-seek-provider`): `2,071–5,102` reasoning tokens per item (`p50 = 22.63 s` vs `4.67 s` with `reasoning: {"enabled": false}`, `8/8` valid JSON, `3.5×` lower cost).

Additionally, `/feed` list cards (`FeedCard.tsx`) do not render `preview_image` or `deep_breakdown`; images and Community Opinion are only displayed on opened detail views (`BreakdownPage` / `ReaderPage`).

## Decision

1. **Streaming critical path (single-call summary, zero stage barriers):**
   - Collect source text in parallel without media or comments (`asyncio.to_thread` for synchronous connectors).
   - Serialize fast in-memory normalization/clustering (`~22.6 ms` on small batches) and allocate AI slots via `SourceQuotaAllocator` (`floor(ai_limit / N)` base share per active source, redistributing unused slots from empty/failed sources).
   - Process units concurrently per item: transition claimed units to `ProcessingStatus.PROCESSING` (already excluded from feed visibility), generate the single-call summary (`title` + `feed_lead` + `deep_breakdown`) with `LLM_REASONING_ENABLED=false` and a `350`-char `feed_lead` guard (at most one cache-preserving follow-up shortening turn on overflow), run `importance` and `personal_relevance` in parallel with bounded timeouts and graceful degradation, then commit `PROCESSED`.
   - Attach late duplicates from slower sources to existing clusters without regenerating already published cluster summaries or scores (atomically migrating standalone `UserItemScore` rows to `cluster_id`).
2. **SSE delivery with polling fallback (zero new dependencies):**
   - Use FastAPI `0.142.2` native `EventSourceResponse` backed by `redis.asyncio` Pub/Sub on `GET /api/feed/stream` (active personal runs) and `GET /api/feed/{item_id}/events` (pending item enrichment), guarded by fail-closed `get_current_user` cookie auth and Caddy `flush_interval -1`.
   - Fall back automatically to visibility-aware polling if SSE disconnects or fails. On `/feed`, auto-insert ready cards while at the top or empty, and buffer behind `«Показать новые (N)»` when scrolled down.
3. **Background enrichment isolation:**
   - Dispatch media download, comment sync, and Community Opinion into a dedicated Celery task (`enrichment.enrich_content_unit`) after `PROCESSED` commit.
   - Store transient enrichment state in Redis (`upivo:enrichment:{kind}:{unit_id}`, `600 s` TTL) and expose it additively on `GET /api/feed/{item_id}` so `BreakdownPage` auto-hydrates images and Community Opinion with a subtle pending indicator. Enrichment failures never revert or downgrade the personal run status.

```mermaid
flowchart LR
    F["Parallel text-only fetch"] --> N["Normalize & cluster<br/>(serialized)"]
    N --> Q["SourceQuotaAllocator<br/>floor(ai_limit / N)"]
    Q --> S["Single-call summary<br/>(reasoning OFF)"]
    S --> SC["Parallel importance<br/>+ personal_relevance"]
    SC --> DB["Commit PROCESSED"]
    DB --> SSE["Redis Pub/Sub → SSE<br/>/api/feed/stream"]
    DB --> BG["Celery enrichment<br/>media → comments → opinion"]
    BG --> BGSSE["Redis state + SSE<br/>/api/feed/{id}/events"]
```

## Alternatives considered

- **Split `summary` into two LLM calls (fast card vs lazy `deep_breakdown`)** — rejected for now because disabling DeepSeek reasoning already brought single-call `summary` down to `2.94–4.14 s` on short posts (`p50 = 4.67 s`), avoiding extra orchestration complexity and second-call latency/prompt overhead.
- **Switch provider/model to OpenAI (`gpt-6-luna`) or third-party routing** — rejected because Russia is unsupported under OpenAI terms (account suspension risk under §16.12), and the existing DeepSeek preset already hits the `< 10 s` target once reasoning is disabled.
- **Polling-only without SSE** — rejected because `3 s` polling wastes budget on a `< 10 s` SLA and adds unnecessary request load during active runs and opened-card enrichment.
- **Temporary external image URLs / open image proxy** — rejected because Telegram exposes no public browser URLs (MTProto `file_reference` expires; Bot API URLs expose the bot token), unauthenticated proxying introduces SSRF risk, and hotlinking leaks reader IPs and triggers `Referer` blocks.

## Consequences

- **Benefits:** Zero database migrations and zero new Python/JS packages; expected `~4.8–6.8 s` time-to-first-card on fast sources; lower LLM spend (`~3.5×` cheaper on sampled posts); isolated enrichment failures; non-jumping reading UX.
- **Trade-offs & obligations:**
  - Disabling hidden reasoning slightly increases sensitivity to subtle prompt rules (e.g., promo-code leaks, longer `feed_lead`), mitigated via tightened prompt `content-summary-v6` and the single-turn `350`-char shortening guard.
  - Introduces transient Redis enrichment state (`600 s` TTL) and requires Caddy `flush_interval -1` to prevent proxy buffering.
  - Persistent `httpx.AsyncClient` reuse and `asyncio.to_thread` offloading become required invariants on the hot path.
  - Minor local overlap with unmerged branch `fix/parsers-dedup-retry-textless` (`6e513bd`) in `source_sync.py` must be reconciled cleanly on integration.

## Assumptions

- The configured OpenRouter DeepSeek preset continues to accept `"reasoning": {"enabled": false}` and respond within `~3–9 s` under normal load.
- Redis Pub/Sub is available in the same deployment perimeter as FastAPI and Celery workers; temporary Redis outages degrade gracefully to polling fallback rather than breaking feed reads.
- `FeedCard.tsx` remains text-only; if cover images are later added to `/feed` list cards, a resized single-cover fast-path thumbnail with reserved aspect ratio should be evaluated in a follow-up ADR.
