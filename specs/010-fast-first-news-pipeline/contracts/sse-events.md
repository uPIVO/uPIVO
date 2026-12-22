# Contract: Server-Sent Events (SSE) Real-Time Delivery

**Feature**: `010-fast-first-news-pipeline` | **Transport**: HTTP/1.1 & HTTP/2 `text/event-stream` (`fastapi.sse.EventSourceResponse`, FastAPI `0.142.2`)

---

## 1. Common Security, Headers, and Proxy Contract

- **Authentication**: Both endpoints use the standard fail-closed `get_current_user` dependency (`backend/app/api/security.py`):
  - Primary: `HttpOnly; SameSite=Lax` cookie `upivo_session` (sent automatically by browser `EventSource(url, { withCredentials: true })`). If present and invalid/expired (including expired guest workspace), fail closed with `401 Unauthorized` without falling back to `Authorization: Bearer`.
  - Fallback: `Authorization: Bearer <jwt>` only when no `upivo_session` cookie is present.
  - Unauthenticated requests: `401 Unauthorized`.
- **Response Headers**:
  - `Content-Type: text/event-stream; charset=utf-8`
  - `Cache-Control: no-cache, no-transform`
  - `X-Accel-Buffering: no`
- **Keep-Alive**: Emit an SSE comment `: ping\n\n` every `15` seconds while idle so intermediate proxies and browsers do not close active streams prematurely.
- **Caddy Proxy (`deploy/Caddyfile`)**: Configure `flush_interval -1` on SSE proxy paths (`/api/feed/stream`, `/api/feed/*/events`) so Caddy streams chunks immediately without response buffering.
- **Redis Unavailable**: If Redis Pub/Sub cannot connect, return `503 Service Unavailable` with `{"detail": "Поток обновлений временно недоступен"}` — frontend immediately activates polling fallback without surfacing an error banner.
- **Client Disconnect Cleanup**: Detect `await request.is_disconnected()` / `asyncio.CancelledError` in the async generator `finally:` block, unsubscribe from Redis Pub/Sub, and close the subscriber cleanly so no Redis connections leak.

---

## 2. Endpoint: `GET /api/feed/stream`

Streams incremental card publication and run progress events for the authenticated user's active personal run (`onboarding` or `manual`).

### Request
- **Method & Path**: `GET /api/feed/stream`
- **Query Params**: None (`user_id` is derived strictly from the authenticated JWT principal — never accepted from client input).
- **Lifecycle**: Frontend opens this stream **only** when `isInitialRunActive || isManualRunActive` is `true`, and closes it upon receiving a terminal `run_status` event or navigating away from `/feed`.

### Events

#### Event `card_ready`
Emitted immediately after a unit commits `processing_status = PROCESSED` (with `summary`, `importance_score`, and `UserItemScore` when user interests exist, or graceful degradation on relevance timeout).

```json
{
  "run_kind": "onboarding",
  "run_id": 42,
  "generation": 1,
  "card": {
    "id": 104,
    "title": "Заголовок новости",
    "summary": "Короткий связный лид в 1–2 предложения.",
    "author": "Fireship",
    "published_at": "2026-12-22T12:00:00Z",
    "source": { "id": 3, "name": "Fireship", "type": "youtube" },
    "original_url": "https://youtube.com/watch?v=...",
    "is_cluster": false,
    "cluster_id": null,
    "items_count": 1,
    "related_sources": [{ "id": 3, "name": "Fireship", "type": "youtube" }],
    "preview_image": null
  },
  "progress": {
    "sources_total": 4,
    "sources_processed": 2,
    "sources_failed": 0,
    "items_collected": 9,
    "items_analyzed": 1,
    "items_reused": 0
  }
}
```

**Frontend Handling Rules**:
- Deduplicate by `card.id` (and `card.cluster_id` when `card.is_cluster === true`).
- If active search query (`query.trim() !== ''`) or filters (`sourceTypes.length > 0 || sourceIds.length > 0`) are applied: do **not** blind-insert `card`; instead trigger a debounced silent `GET /api/feed` refresh so server-side filtering remains authoritative.
- If no search/filters are active:
  - When `items.length === 0` or `window.scrollY <= 120`: auto-insert `card` at the top of `items` immediately (replacing `<FeedSkeleton />` on first card).
  - When `window.scrollY > 120`: append `card` to `pendingNewItems` (deduped) and render subtle `«Показать новые (N)»` control without shifting scroll position. Tapping it merges `pendingNewItems` into `items`, clears the buffer, and scrolls to top (`behavior: prefersReducedMotion ? 'auto' : 'smooth'`).

#### Event `run_status`
Emitted on source completion milestones and upon reaching a terminal state (`completed`, `completed_with_warnings`, `failed`, `skipped`).

```json
{
  "run_kind": "onboarding",
  "run_id": 42,
  "generation": 1,
  "status": "completed_with_warnings",
  "is_active": false,
  "reason_code": "partial_source_failure",
  "sources_total": 4,
  "sources_processed": 3,
  "sources_failed": 1,
  "items_collected": 14,
  "items_analyzed": 14,
  "items_reused": 0
}
```

**Frontend Handling Rules**:
- On non-terminal `run_status`: update `onboarding` / `manualRun` progress counters in Redux (respecting `generation` monotonicity).
- On terminal `run_status` (`is_active === false`): close `EventSource`, fetch authoritative final status (`GET /api/onboarding/initial-run` or `GET /api/pipeline/manual-run`) once to sync full metadata (`can_retry`, `cooldown_until`, Russian `message`), and perform a single silent `GET /api/feed` reconciliation if any cards were missed during reconnect.

---

## 3. Endpoint: `GET /api/feed/{item_id}/events`

Streams background enrichment completion events for a specific opened breakdown (`/item/:id`) while media download or Community Opinion generation is in progress.

### Request
- **Method & Path**: `GET /api/feed/{item_id}/events`
- **Authorization & Visibility**: Verifies `get_current_user` (`401` if invalid) AND `feed_item_visible(user.id)` (`404` if item does not exist or belongs to an unsubscribed/disabled source).
- **Subscribes to**: `upivo:events:item:feed_item:{item_id}` (and `upivo:events:item:cluster:{cluster_id}` if the item belongs to a cluster).
- **Lifecycle**: Frontend opens this stream **only** when `detail.enrichment.media === "pending" || detail.enrichment.opinion === "pending"`, and closes it as soon as both fields are non-pending or on unmount.

### Events

#### Event `item_enriched`
Emitted when background media downloading or background comments + Community Opinion generation finishes (or fails).

```json
{
  "kind": "feed_item",
  "unit_id": 104,
  "media": "completed",
  "opinion": "pending",
  "images_count": 3,
  "has_opinion": false,
  "updated_at": "2026-12-22T14:05:18Z"
}
```

**Frontend Handling Rules**:
- Update `enrichmentByItemId[itemId]` immediately.
- When `media === "completed"` (with `images_count > 0`) or `opinion === "completed"` (with `has_opinion === true`): silently re-fetch `GET /api/feed/{item_id}?user_id=...` in background to hydrate `images`, `comments`, and `community_opinion` into Redux without showing `<DetailSkeleton />` or resetting scroll position.
- When `media` and `opinion` are both terminal (`completed | not_applicable | failed | idle`): clear the subtle pending indicator and close `EventSource`.

---

## 4. Disconnect, Reconnect, and Polling Fallback Contract

1. **On `/feed`**:
   - If `EventSource` fires `onerror` while `isInitialRunActive || isManualRunActive`:
     - Set `streamStatus = 'fallback_polling'`.
     - Activate visibility-aware `3000 ms` polling calling both the run status endpoint AND `GET /api/feed` (silent merge respecting scroll position / `«Показать новые (N)»`).
     - Attempt `EventSource` reconnect with bounded exponential backoff (`3 s`, `6 s`, `12 s`, max `3` attempts); stop all polling and SSE immediately when run reaches terminal status.
2. **On `BreakdownPage` (`/item/:id`)**:
   - If `EventSource` fails while `enrichment.media === "pending" || enrichment.opinion === "pending"`:
     - Fall back to bounded visibility-aware polling of `GET /api/feed/{item_id}` every `2500 ms` (max `60 s` or until both `media` and `opinion` leave `"pending"`).
     - On timeout (`60 s`), gracefully clear the pending indicator without showing an error state.
