# API & UI Contracts: One-Time Initial Content Run After Onboarding

**Feature**: `006-onboarding-initial-run`
**Date**: 2026-12-21
**Spec**: [`spec.md`](./spec.md)

All endpoints below are mounted under `/api` via `backend/app/api/onboarding.py` (`APIRouter(prefix="/onboarding", tags=["onboarding"])`) and require dual-mode JWT authentication (`Depends(get_current_user_id)`: `HttpOnly` session cookie fail-closed primary, `Authorization: Bearer` fallback only when no session cookie is present). No endpoint accepts a client-supplied `user_id`; account ownership is derived exclusively from the verified JWT.

---

## 1. Shared Response Schema (`InitialRunStatusResponse`)

```json
{
  "status": "queued",
  "is_active": true,
  "generation": 1,
  "sources_total": 2,
  "sources_processed": 0,
  "sources_failed": 0,
  "items_collected": 0,
  "items_analyzed": 0,
  "items_reused": 0,
  "reason_code": null,
  "message": "Собираем свежие материалы и готовим выжимки по вашим источникам.",
  "can_retry": false,
  "manual_retries_used": 0,
  "manual_retries_remaining": 2,
  "queued_at": "2026-12-21T17:00:00Z",
  "started_at": null,
  "completed_at": null,
  "updated_at": "2026-12-21T17:00:00Z"
}
```

### Field Rules
- `status`: `"not_started" | "queued" | "running" | "completed" | "completed_with_warnings" | "skipped" | "failed"`.
- `is_active`: `true` iff `status` is `"queued"` or `"running"`.
- `generation`: `0` when `status == "not_started"`, otherwise integer `>= 1`.
- `reason_code`: `null` or one of the allowlisted symbolic values in [`data-model.md`](./data-model.md). Never contains raw exceptions, SQL messages, URLs, or secrets.
- `message`: server-mapped plain Russian user-facing text (`null` for `"not_started"` and `"skipped"`), aligned with `docs/DESIGN.md` glossary (no forbidden terms such as «кластер» or «ранжирование»).
- `can_retry`: `true` iff `status == "failed"` AND `manual_retries_used < ONBOARDING_INITIAL_RUN_MAX_MANUAL_RETRIES` (default `2`).
- `manual_retries_remaining`: `max(0, max_manual_retries - manual_retries_used)`.
- `task_id`: intentionally omitted from all HTTP responses (internal diagnostic field only).

### Canonical Russian `message` Mapping (`(status, reason_code)`)

| `status` | `reason_code` | `message` |
|---|---|---|
| `not_started` | `null` | `null` |
| `skipped` | `no_active_sources` | `null` |
| `queued` | `null` | `"Ставим первичную синхронизацию в очередь — скоро в ленте появятся материалы."` |
| `queued` | `waiting_for_lock` | `"Сейчас выполняется другое обновление — ваша синхронизация начнётся сразу после него."` |
| `running` | `null` | `"Собираем свежие публикации и готовим короткие выжимки по вашим источникам."` |
| `completed` | `null` | `"Первичная синхронизация завершена — лента обновлена по вашим источникам."` |
| `completed_with_warnings` | `partial_source_failure` | `"Материалы из доступных источников уже в ленте, но часть источников не удалось обновить."` |
| `completed_with_warnings` | `partial_ai_failure` | `"Часть материалов уже в ленте, но для некоторых публикаций не удалось подготовить выжимку."` |
| `completed_with_warnings` | `partial_enrichment_failure` | `"Основные материалы уже в ленте, но часть дополнительных оценок и мнений не удалось обновить."` |
| `failed` | `all_sources_failed` | `"Не удалось получить публикации ни из одного подключённого источника."` |
| `failed` | `ai_provider_failed` | `"Не удалось обработать собранные публикации. Попробуйте запустить синхронизацию снова."` |
| `failed` | `lock_busy_exhausted` | `"Сервис был занят другим обновлением, и синхронизация не успела запуститься."` |
| `failed` | `lock_lost` | `"Синхронизация прервалась во время выполнения. Попробуйте запустить её снова."` |
| `failed` | `stalled_timeout` | `"Синхронизация заняла слишком много времени и была остановлена."` |
| `failed` | `dispatch_failed` | `"Не удалось поставить синхронизацию в очередь. Попробуйте ещё раз."` |
| `failed` | `internal_error` (or fallback) | `"Во время первичной синхронизации произошла ошибка. Попробуйте ещё раз."` |

---

## 2. HTTP Endpoints

### `POST /api/onboarding/complete`

- **Purpose**: Atomically record onboarding completion for the authenticated user and enqueue the one-time background initial run if at least one active source exists and no initial run was previously recorded.
- **Auth**: Required (`401 Unauthorized` if unauthenticated, expired/invalid cookie, or deleted user).
- **Request Body**: None (empty body; extra fields ignored if empty JSON `{}` sent).
- **Responses**:
  - `202 Accepted` (`InitialRunStatusResponse`): Newly created `queued` run was committed and enqueued to Celery (`pipeline.run_onboarding_initial_run`).
  - `200 OK` (`InitialRunStatusResponse`):
    - **Idempotent repeat**: A `user_initial_runs` row already existed for this user (returns persisted state after lazy staleness check; does NOT enqueue a second run).
    - **Zero active sources**: Created `status = "skipped"`, `reason_code = "no_active_sources"` (0 connector/AI calls).
    - **Immediate broker dispatch failure**: Row transitioned to `status = "failed"`, `reason_code = "dispatch_failed"` so the client navigates smoothly to `/feed` and can use bounded retry.
  - `401 Unauthorized`: `{"detail": "Not authenticated"}`.

### `GET /api/onboarding/initial-run`

- **Purpose**: Return the authenticated user's persisted initial-run status. Strictly read-only with respect to content collection and AI analysis (never initiates collection or AI).
- **Auth**: Required (`401 Unauthorized` if unauthenticated).
- **Responses**:
  - `200 OK` (`InitialRunStatusResponse`):
    - Returns synthesized `status = "not_started"` if no row exists (pre-existing accounts or users who have not finished onboarding yet; does not create a row).
    - Applies lazy staleness timeout transition (`queued`/`running` → `failed` with `reason_code = "stalled_timeout"`) if `updated_at` exceeded the configured timeout.
    - Otherwise returns the current persisted row state.
  - `401 Unauthorized`: `{"detail": "Not authenticated"}`.

### `POST /api/onboarding/initial-run/retry`

- **Purpose**: Trigger a bounded manual retry of a failed initial run (`<= 2` retries per account, strictly before any successful completion).
- **Auth**: Required (`401 Unauthorized` if unauthenticated).
- **Request Body**: None.
- **Responses**:
  - `202 Accepted` (`InitialRunStatusResponse`): Row atomically transitioned `failed` → `queued` (`generation += 1`, `manual_retry_count += 1`) and enqueued to Celery.
  - `200 OK` (`InitialRunStatusResponse`):
    - User has 0 active sources at retry time → transitioned to `status = "skipped"`, `reason_code = "no_active_sources"` (0 AI calls).
    - Broker dispatch failed → transitioned back to `status = "failed"`, `reason_code = "dispatch_failed"`.
  - `401 Unauthorized`: `{"detail": "Not authenticated"}`.
  - `409 Conflict`:
    - Run is already `completed` or `completed_with_warnings` (`{"detail": "Первичная синхронизация уже завершена"}`).
    - Run is already active (`queued` or `running` and not stale) (`{"detail": "Первичная синхронизация уже выполняется"}`).
    - Run is `not_started` or `skipped` (`{"detail": "Повторный запуск недоступен для текущего статуса"}`).
    - Manual retry cap exhausted (`manual_retry_count >= max_manual_retries`) (`{"detail": "Исчерпан лимит повторных попыток первичной синхронизации"}`).

---

## 3. Celery Background Task Contract

### Task: `pipeline.run_onboarding_initial_run`

- **Module**: `backend/app/workers/tasks.py` (`run_onboarding_initial_run_task`)
- **Celery Beat registration**: **NONE** (`build_beat_schedule()` returns `{}` whenever `SCHEDULED_PIPELINE_ENABLED=false`).
- **Signature**: `(self, user_id: int, generation: int) -> dict[str, Any]`
- **Retry policy**:
  - Automatic retries ONLY on `PipelineLockBusy` up to `settings.onboarding_initial_run_lock_max_retries` (default `5`), with bounded exponential backoff `countdown = min(max_backoff, base_backoff * (2 ** self.request.retries))` (defaults: `15s, 30s, 60s, 120s, 120s`).
  - No automatic Celery retries on `PipelineLockLost`, provider failures, or internal exceptions (persisted honestly as `failed` so the user controls bounded manual retry).
- **Generation guard**: Before starting and on every status/heartbeat update, validates `(user_id, generation)` matches the active row; returns `{"status": "stale_generation"}` immediately without running connectors or AI if superseded.

---

## 4. Frontend UI & Routing Contracts

### `/onboarding/sources` (`OnboardingSourcesPage.tsx`)
- Primary CTA `Продолжить`: `disabled={items.length === 0 || submitting}` for BOTH authenticated and guest flows (`FR-012`).
- Empty-state text when `items.length === 0`: `"Пока ничего не добавлено. Добавьте хотя бы один источник, чтобы продолжить настройку ленты."`

### `/onboarding/interests` (`OnboardingInterestsPage.tsx`)
- **Guest mode**: Both `Перейти в ленту` and `Пропустить` mark guest `onboarded: true` locally, dispatch `enterGuestMode()`, and navigate to `/feed` with **0 backend requests** (`FR-004`).
- **Authenticated mode**: Both `Перейти в ленту` and `Пропустить` guard against double-clicks, dispatch `completeOnboardingThunk()` (fast non-blocking enqueue), and navigate to `/feed` in `finally` regardless of transient error (`FR-001`, `FR-002`).

### `/register` (`RegisterPage.tsx` — Guest Migration Flow)
- When `registerThunk.fulfilled` returns `migratedFromGuest === true` AND `(migrationResult?.migratedSources ?? 0) >= 1`:
  - Dispatch `completeOnboardingThunk()` before navigating to `/feed` (non-blocking on error).
- When `migratedFromGuest === true` AND `migratedSources === 0` (e.g., all source migrations failed):
  - Do NOT call `completeOnboardingThunk()`; navigate to `/feed` with the existing partial-migration warning toast.
- When `migratedFromGuest === false` (fresh email registration):
  - Navigate to `/onboarding/sources` as before (do NOT call `completeOnboardingThunk()`).

### `/feed` (`FeedPage.tsx`)
- **Guest mode**: Zero requests to `/api/onboarding/*`, zero polling, zero initial-run banner.
- **Authenticated mode**:
  - Mount effect dispatches `fetchInitialRunStatusThunk()` (aborted on unmount).
  - Polling effect runs `3000 ms` interval strictly while `run?.is_active === true` (pauses when `document.visibilityState === "hidden"`, immediately checks on return to `"visible"`, stops immediately on terminal status).
  - On active → terminal transition (`prevIsActive === true && !run.is_active`), dispatches `reloadAuthFeed()` (`loadFeedPage({ reset: true })`) preserving current `query`, `sourceTypes`, and `sourceIds`.
  - **Visual states**:
    - `queued` / `running`: Non-blocking `InfoBanner` (`tone="primary"`, spinning `Loader2`, title `"Первичная синхронизация"`, `description={run.message}`). If `displayedItems.length === 0 && !isSearchOrFiltered`, renders `<FeedSkeleton count={4} />` instead of `EmptyState variant="empty"`; if shared items exist, keeps cards readable below the banner.
    - `completed` (not dismissed): Dismissible `InfoBanner` (`tone="success"`, title `"Первичная синхронизация завершена"`, `description={run.message}`, action button `"Скрыть"`). If `status === 'succeeded' && displayedItems.length === 0 && !isSearchOrFiltered`, `EmptyState` renders `"Свежих публикаций пока нет"` + `"Мы проверили подключённые источники, но подходящих материалов пока не нашлось. Добавьте ещё источники или загляните позже."` + `"Добавить источник"`.
    - `completed_with_warnings` (not dismissed): Dismissible `InfoBanner` (`tone="warning"`, title `"Часть данных обновить не удалось"`, `description={run.message}`, action button `"Скрыть"`).
    - `failed` (not dismissed): `InfoBanner` (`tone="danger"`, title `"Не удалось завершить первичную синхронизацию"`, `description={run.message}`), with `"Повторить"` button when `run.can_retry` (disabled while `retrying`) and `"Скрыть"` button.
    - `skipped` / `not_started`: No initial-run banner, standard `FeedPage` empty/loaded rendering.
