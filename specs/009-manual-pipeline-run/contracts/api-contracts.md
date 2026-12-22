# API, Worker & UI Contracts: Manual Personal Feed Pipeline Run

**Feature**: `009-manual-pipeline-run`
**Date**: 2026-12-21
**Spec**: [`spec.md`](./spec.md) | **Data Model**: [`data-model.md`](./data-model.md)

All HTTP endpoints below are mounted under `/api` via `backend/app/api/pipeline.py` (`APIRouter(prefix="/pipeline", tags=["pipeline"])`) and require dual-mode JWT authentication (`Depends(get_current_user_id)`: fail-closed `HttpOnly` session cookie primary, `Authorization: Bearer` fallback only when no cookie is present). No endpoint accepts a client-supplied `user_id`; account ownership is derived exclusively from the verified JWT (`FR-009`).

---

## 1. Shared Response Schema (`ManualRunStatusResponse`)

Returned by `GET /api/pipeline/manual-run` (`200 OK`) and `POST /api/pipeline/manual-run` (`202 Accepted` or `200 OK` on `dispatch_failed`). Strict schema (`extra="forbid"`), all timestamps serialized as ISO-8601 UTC (`Z`).

```json
{
  "can_run": false,
  "block_reason": "cooldown",
  "active_run_source": null,
  "cooldown_seconds": 900,
  "cooldown_until": "2026-12-21T19:45:00Z",
  "cooldown_remaining_seconds": 742,
  "daily_runs_used": 2,
  "daily_runs_limit": 10,
  "daily_runs_remaining": 8,
  "daily_quota_resets_at": "2026-12-22T00:00:00Z",
  "last_run": {
    "id": 42,
    "status": "completed",
    "is_active": false,
    "has_updates": true,
    "sources_total": 3,
    "sources_processed": 3,
    "sources_failed": 0,
    "items_collected": 4,
    "items_analyzed": 4,
    "items_reused": 2,
    "scores_updated": 6,
    "reason_code": null,
    "message": "Лента обновлена — свежие материалы уже доступны.",
    "queued_at": "2026-12-21T19:29:10Z",
    "started_at": "2026-12-21T19:29:12Z",
    "completed_at": "2026-12-21T19:30:00Z",
    "updated_at": "2026-12-21T19:30:00Z"
  }
}
```

### Field Rules

- `can_run`: `true` iff `block_reason is None`.
- `block_reason`: `null | "active_run" | "no_active_sources" | "daily_limit" | "cooldown"`.
- `active_run_source`: `null | "manual" | "onboarding"` (non-null iff `block_reason == "active_run"`).
- `cooldown_seconds`: configured cooldown window in seconds (default `900`).
- `cooldown_until`: UTC timestamp when active cooldown expires, or `null` when no cooldown is active.
- `cooldown_remaining_seconds`: integer `>= 0` (`0` when no cooldown is active).
- `daily_runs_used`, `daily_runs_limit`, `daily_runs_remaining`: integers `>= 0`; includes both manual runs and any non-skipped onboarding initial run executed in the current UTC calendar day.
- `daily_quota_resets_at`: next `00:00:00Z` UTC timestamp.
- `last_run`: latest `user_manual_runs` record for the user, or `null` if the user has never triggered a manual run.
  - `last_run.is_active`: `true` iff `last_run.status` is `"queued"` or `"running"`.
  - `last_run.has_updates`: `true` iff `items_collected > 0 || items_analyzed > 0 || scores_updated > 0`.
  - `last_run.task_id`: **intentionally omitted** from all HTTP responses.
  - `last_run.reason_code`: `null` or one of the allowlisted values in [`data-model.md`](./data-model.md).
  - `last_run.message`: server-mapped plain Russian text following `docs/DESIGN.md` glossary (no forbidden terms such as «кластер» or «ранжирование», no raw exception/SQL details).

### Canonical Russian `last_run.message` Mapping

| `status` | `reason_code` / condition | `message` |
|---|---|---|
| `queued` | `null` | `"Ставим обновление ленты в очередь — скоро проверим ваши источники."` |
| `queued` | `waiting_for_lock` | `"Сейчас выполняется другое обновление — ваша лента начнёт обновляться сразу после него."` |
| `running` | `null` | `"Собираем свежие публикации и обновляем выжимки по вашим источникам."` |
| `completed` | `has_updates = true` | `"Лента обновлена — свежие материалы уже доступны."` |
| `completed` | `has_updates = false` | `"Новых публикаций в ваших источниках пока нет."` |
| `completed_with_warnings` | `partial_source_failure` | `"Материалы из доступных источников уже в ленте, но часть источников не удалось обновить."` |
| `completed_with_warnings` | `partial_ai_failure` | `"Часть материалов уже в ленте, но для некоторых публикаций не удалось подготовить выжимку."` |
| `completed_with_warnings` | `partial_enrichment_failure` | `"Основные материалы уже в ленте, но часть дополнительных оценок и мнений не удалось обновить."` |
| `failed` | `no_active_sources` | `"Нет активных источников для обновления. Добавьте или включите хотя бы один источник."` |
| `failed` | `all_sources_failed` | `"Не удалось получить публикации ни из одного подключённого источника. Попробуйте ещё раз."` |
| `failed` | `ai_provider_failed` | `"Не удалось обработать собранные публикации. Попробуйте обновить ленту снова."` |
| `failed` | `lock_busy_exhausted` | `"Сервис был занят другим обновлением, и запуск не успел начаться. Попробуйте ещё раз."` |
| `failed` | `lock_lost` | `"Обновление прервалось во время выполнения. Попробуйте запустить его снова."` |
| `failed` | `stalled_timeout` | `"Обновление заняло слишком много времени и было остановлено. Попробуйте ещё раз."` |
| `failed` | `dispatch_failed` | `"Не удалось поставить обновление в очередь. Попробуйте ещё раз."` |
| `failed` | `internal_error` (or fallback) | `"Во время обновления ленты произошла ошибка. Попробуйте ещё раз."` |

---

## 2. HTTP Endpoints

### `GET /api/pipeline/manual-run`

- **Purpose**: Return the authenticated user's latest manual-run status, cooldown window, and UTC daily quota availability. Strictly read-only with respect to connectors and AI (`FR-010`).
- **Auth**: Required (`401 Unauthorized` on missing, invalid, or expired token or deleted user).
- **Behavior**:
  - Lazily expires any stale `queued`/`running` `user_manual_runs` row to `failed` (`stalled_timeout`) before computing availability.
  - Reads `user_initial_runs` strictly read-only (never mutates it) for active overlap, cooldown anchor, and UTC daily quota count.
  - Returns `last_run = null` if the user has never triggered a manual run.
- **Responses**:
  - `200 OK`: `ManualRunStatusResponse`.
  - `401 Unauthorized`: `{"detail": "Not authenticated"}`.

### `POST /api/pipeline/manual-run`

- **Purpose**: Atomically validate eligibility and enqueue one background personal pipeline run scoped strictly to the authenticated user's active sources (`FR-001`, `FR-007`).
- **Auth**: Required (`401 Unauthorized` if unauthenticated).
- **Request Body**: None (empty body).
- **Responses**:
  - `202 Accepted` (`ManualRunStatusResponse`): New `user_manual_runs` row committed as `queued` and enqueued to Celery (`pipeline.run_manual_pipeline_run`).
  - `200 OK` (`ManualRunStatusResponse`): Broker dispatch failed after commit; row transitioned honestly to `status = "failed"`, `reason_code = "dispatch_failed"` (no cooldown applied; immediate retry available if daily quota remains).
  - `401 Unauthorized`: `{"detail": "Not authenticated"}`.
  - `409 Conflict` (JSON error payload with structured fields):
    - `block_reason = "active_run"`:
      - When `active_run_source == "onboarding"`: `detail = "Первичная синхронизация ещё выполняется. Дождитесь её завершения."`
      - When `active_run_source == "manual"`: `detail = "Обновление ленты уже выполняется."`
    - `block_reason = "no_active_sources"`:
      - `detail = "Добавьте или включите хотя бы один источник, чтобы обновить ленту."` (consumes neither cooldown nor daily quota).
  - `429 Too Many Requests` (with `Retry-After: <integer_seconds>` header + structured JSON error payload):
    - `block_reason = "daily_limit"`:
      - `detail = "Достигнут дневной лимит обновлений ленты. Новые запуски станут доступны после 00:00 UTC."`
      - `Retry-After`: integer seconds until `daily_quota_resets_at` (`>= 1`).
    - `block_reason = "cooldown"`:
      - `detail = "Лента недавно обновлялась. Повторный запуск будет доступен позже."`
      - `Retry-After`: integer `cooldown_remaining_seconds` (`>= 1`).

#### Structured Error Payload Shape (`409` and `429`)

Compatible with existing `frontend/src/api/client.ts` `ApiError` parsing (`detail`, `code`, `retry_after_seconds`) plus availability metadata:

```json
{
  "detail": "Лента недавно обновлялась. Повторный запуск будет доступен позже.",
  "code": "cooldown",
  "block_reason": "cooldown",
  "active_run_source": null,
  "retry_after_seconds": 742,
  "cooldown_until": "2026-12-21T19:45:00Z",
  "daily_runs_used": 2,
  "daily_runs_limit": 10,
  "daily_runs_remaining": 8,
  "daily_quota_resets_at": "2026-12-22T00:00:00Z"
}
```

---

## 3. Celery Background Task Contract

### Task: `pipeline.run_manual_pipeline_run`

- **Module**: `backend/app/workers/tasks.py` (`run_manual_pipeline_run_task`)
- **Celery Beat registration**: **NONE** (`SCHEDULED_PIPELINE_ENABLED` remains `false` by default; `build_beat_schedule()` returns `{}`).
- **Signature**: `(self, user_id: int, run_id: int) -> dict[str, Any]`
- **Bounds** (from `Settings`):
  - `manual_pipeline_run_source_limit` (default `5` items/source)
  - `manual_pipeline_run_ai_limit` (default `15` AI-analyzed units/run)
  - `manual_pipeline_run_enrichment_concurrency` (default `4`)
- **Retry policy**:
  - Automatic retries **ONLY** on `PipelineLockBusy` up to `manual_pipeline_run_lock_max_retries` (default `5`), with bounded exponential backoff `countdown = min(max_backoff, base_backoff * (2 ** self.request.retries))` (defaults: `15s, 30s, 60s, 120s, 120s`).
  - Before scheduling retry, updates `reason_code = "waiting_for_lock"`, `lock_retry_count += 1`, `updated_at = now`. When retries are exhausted, finalizes `status = "failed"`, `reason_code = "lock_busy_exhausted"`.
  - No automatic Celery retries on `PipelineLockLost`, provider failures, or internal exceptions (persisted honestly as `failed` with `0s` cooldown).
- **Run guard**: Every state mutation (`claim`, `touch`, `record_lock_retry`, `finalize`) filters by `(id = run_id, user_id = user_id)` and the expected source status (`queued` or `running`), ensuring stale or duplicate deliveries cannot mutate finalized rows.

---

## 4. Frontend UI Contract (`/feed` — `FeedPage.tsx`)

- **Guest mode**:
  - Zero requests to `/api/pipeline/*`.
  - Manual refresh button and status banners are not rendered.
- **Authenticated mode**:
  - **Mount effect**: Dispatches `fetchManualRunStatusThunk()` (aborted cleanly on unmount).
  - **Action row below `SearchBar`**:
    - Primary/outline button (`min-h-11`, `>= 44x44px` tap target, wraps cleanly at `320px` with 0 horizontal overflow):
      - Default ready: `<RefreshCw />` + `"Обновить ленту"` (`disabled={false}`).
      - Active (`queued` / `running` or `triggering`): spinning `<Loader2 />` + `"Обновляем ленту…"` (`disabled={true}`).
      - Blocked (`onboarding` active, `no_active_sources`, `cooldown`, `daily_limit`): `"Обновить ленту"` (`disabled={true}`) + concise inline Russian status text:
        - `onboarding` active: `"Идёт первичная синхронизация"`
        - `no_active_sources`: `"Нет активных источников"`
        - `cooldown`: `"Доступно в HH:MM"` (or `"Доступно через N мин"` rendered in the user's local browser timezone from `cooldown_until`)
        - `daily_limit`: `"Лимит на сегодня исчерпан (до HH:MM)"` (`daily_quota_resets_at` rendered in the user's local browser timezone)
  - **Polling effect**:
    - Runs `3000 ms` interval strictly while `last_run?.is_active === true`.
    - Pauses when `document.visibilityState === "hidden"`, triggers an immediate check on return to `"visible"`, and stops immediately upon reaching a terminal status or `401` session expiry.
  - **Auto-unlock timer**:
    - When `block_reason === "cooldown"` (with `cooldown_until`) or `block_reason === "daily_limit"` (with `daily_quota_resets_at`), schedules a client timer to dispatch `fetchManualRunStatusThunk()` once the deadline passes so the trigger re-enables without re-login (`US3 AC2`).
  - **Auto-refresh on completion**:
    - On active -> terminal transition (`prevIsActive === true && !isActive`):
      - If `last_run.status` is `completed` or `completed_with_warnings` and `last_run.has_updates === true` (or `completed_with_warnings` with partial results), calls `reloadAuthFeed()` preserving active `query`, `sourceTypes`, and `sourceIds`.
  - **Banners (`InfoBanner`) & Empty-Feed Placeholders**:
    - Active manual run (`queued` / `running`): Non-blocking `InfoBanner` (`tone="primary"`, spinning `Loader2`, title `"Обновление ленты"`, `description={last_run.message}`). If `displayedItems.length === 0 && !isSearchOrFiltered`, renders `<FeedSkeleton count={4} />` instead of `EmptyState`.
    - Active onboarding run: Existing onboarding banner takes precedence; no duplicate manual-run active banner.
    - Terminal notices (shown **once** per terminal `last_run.id`, tracked per `user.id` in `upivo_manual_run_last_seen_v1`):
      - `completed` + `has_updates === true`: `tone="success"`, title `"Лента обновлена"`, `description={last_run.message}`, action `"Скрыть"`.
      - `completed` + `has_updates === false`: `tone="info"`, title `"Новых публикаций нет"`, `description={last_run.message}`, action `"Скрыть"`.
      - `completed_with_warnings`: `tone="warning"`, title `"Лента обновлена частично"`, `description={last_run.message}`, action `"Скрыть"`.
      - `failed`: `tone="danger"`, title `"Не удалось обновить ленту"`, `description={last_run.message}`, actions: `"Повторить"` (when `can_run === true`, disabled while `triggering`) and `"Скрыть"`.
    - `no_active_sources` (on trigger attempt or when user has 0 active sources and clicks refresh / views notice): `InfoBanner` (`tone="info"`, title `"Нет активных источников"`, description `"Добавьте или включите хотя бы один источник, чтобы обновить ленту."`, action `"Мои источники"` navigating to `/sources`).
