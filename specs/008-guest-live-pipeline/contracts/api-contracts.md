# Backend API & Worker Contracts: Guest Live Pipeline

**Feature**: `008-guest-live-pipeline` | **Date**: 2026-12-21 | **Spec**: [`spec.md`](../spec.md)

All routes live under `/api` (mounted in `backend/app/main.py`). Dual-mode authentication (`HttpOnly; SameSite=Lax` cookie `upivo_session` primary fail-closed, `Authorization: Bearer` fallback only when cookie is absent) applies across all endpoints.

---

## 1. `POST /api/onboarding/guest-complete` *(NEW — Narrow Public Endpoint, governed by ADR-0002 & Constitution Principle III `v1.4.0`)*

Atomically validates draft sources and interests, enforces pause/rate-limit policy, creates an isolated Live Guest workspace (`users.is_guest = true`), attaches sources/interests, records `UserInitialRun`, dispatches at most one bounded `pipeline.run_onboarding_initial_run` Celery task, and sets the `upivo_session` HttpOnly cookie.

### Request

- **Auth**: Optional (clean unauthenticated visitor, or active Live Guest for idempotent revisit; invalid/expired cookie or invalid `Authorization` header fails closed with `401`).
- **Body** (`GuestOnboardingCompleteRequest`, `extra="forbid"`):
  ```json
  {
    "client_key": "550e8400-e29b-41d4-a716-446655440000",
    "sources": [
      {
        "type": "telegram",
        "url": "https://t.me/pg_news",
        "name": "PostgreSQL News"
      }
    ],
    "interests": [
      { "text": "базы данных" }
    ]
  }
  ```
- **Validation rules**:
  - `client_key`: `str`, `min_length=16`, `max_length=128`, stripped ASCII token (browser UUID v4 / random base64url; hashed with `sha256` before DB lookup/storage; never logged).
  - `sources`: `list[SourceAttachRequest]`, `default=[]`, `max_length=50` (transport DoS bound, not a restrictive guest source cap). Each item validated with `parse_source_input` + `verify_and_resolve_source(..., actor=GuestIP(client_ip))` **outside** open DB write transactions, reusing Spec 007 SSRF protections and 24h Redis cache. Duplicates by resolved `(platform, external_id / canonical_url)` within the payload are deduplicated cleanly.
  - `interests`: `list[InterestCreateRequest]`, `default=[]`, `max_length=50`. Each item validated with `normalize_interest_text`; case-insensitive duplicates within the payload are deduplicated cleanly.

### Execution Order & Responses

| Condition | HTTP Status | Headers | Response Body | DB / Task Side Effects |
|---|---|---|---|---|
| Invalid/expired cookie or malformed/invalid `Authorization` header | `401 Unauthorized` | `WWW-Authenticate: Bearer` | `{"detail": "Not authenticated"}` | None (fail-closed) |
| Valid **registered** (`is_guest = false`) session | `409 Conflict` | — | `{"detail": "Для зарегистрированного аккаунта используйте /api/onboarding/complete"}` | None |
| Valid active **Live Guest** (`is_guest = true`) session (revisit / already completed) | `200 OK` | — | `GuestOnboardingCompleteResponse` (`user_id`, `is_guest: true`, `token`, `token_type: "bearer"`, `initial_run`) | Zero new user; zero new run; rate limit NOT charged |
| Unauthenticated replay matching existing `guest_client_key_hash` within `<= 60s` of `created_at` and `is_guest = true` | `200 OK` | `Set-Cookie: upivo_session=...; HttpOnly; SameSite=lax; Path=/` (+ `Secure` outside dev) | `GuestOnboardingCompleteResponse` with existing `initial_run` | Zero duplicate user; zero duplicate run; rate limit NOT charged |
| Unauthenticated replay matching existing `guest_client_key_hash` **outside** `60s` window (or already upgraded) | `409 Conflict` | — | `{"detail": "Сессия уже создана. Войдите в аккаунт или начните настройку заново."}` | None (prevents session takeover via leaked key) |
| `GUEST_LIVE_RUNS_ENABLED=false` | `503 Service Unavailable` | — | `{"detail": "Живой гостевой запуск временно приостановлен. Создайте аккаунт, войдите или откройте демо.", "code": "guest_live_runs_paused"}` | **0 DB writes, 0 verification, 0 Celery tasks** |
| `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW > 0` exceeded for `extract_client_ip(request, trusted_proxy_cidrs)` | `429 Too Many Requests` | `Retry-After: <seconds>` | `{"detail": "Превышен лимит гостевых запусков с вашей сети. Создайте аккаунт, войдите или откройте демо.", "code": "guest_live_run_rate_limited", "retry_after_seconds": <int>}` | **0 DB writes, 0 verification, 0 Celery tasks** |
| Invalid source URL / unreachable Habr or YouTube (`422` / `503`) or source verification rate-limited (`429`) | `422` / `503` / `429` | `Retry-After` on `429` | Existing Spec 007 structured error payload | **0 DB writes, 0 orphan guest rows, 0 Celery tasks** |
| Valid request with `sources: []` (direct API call, FR-012) | `200 OK` | `Set-Cookie: upivo_session=...` | `GuestOnboardingCompleteResponse` with `initial_run.status = "skipped"`, `reason_code = "no_active_sources"` | Creates guest `User` + `UserInitialRun(skipped)`; **0 Celery/collector/AI calls** |
| Valid request with `>= 1` source (dispatch succeeds) | `202 Accepted` | `Set-Cookie: upivo_session=...` | `GuestOnboardingCompleteResponse` with `initial_run.status = "queued"`, `generation = 1` | Atomically creates guest `User` + `UserSource`s + `UserInterest`s + `UserInitialRun(queued)`; dispatches `pipeline.run_onboarding_initial_run` **once** |
| Valid request with `>= 1` source, Redis broker dispatch fails | `200 OK` | `Set-Cookie: upivo_session=...` | `GuestOnboardingCompleteResponse` with `initial_run.status = "failed"`, `reason_code = "dispatch_failed"`, `can_retry = true` | Guest workspace persisted honestly; user lands on `/feed` with retryable failure banner |

### Success Response Schema (`GuestOnboardingCompleteResponse`)

```json
{
  "user_id": 42,
  "is_guest": true,
  "token": "<hs256-jwt>",
  "token_type": "bearer",
  "initial_run": {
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
    "message": "Ставим первичную синхронизацию в очередь — скоро в ленте появятся материалы.",
    "can_retry": false,
    "manual_retries_used": 0,
    "manual_retries_remaining": 2,
    "queued_at": "2026-12-21T19:00:00Z",
    "started_at": null,
    "completed_at": null,
    "updated_at": "2026-12-21T19:00:00Z"
  }
}
```

---

## 2. `POST /api/auth/guest/upgrade` *(NEW — Authenticated User-Scoped Endpoint)*

Atomically upgrades an active Live Guest workspace (`users.is_guest = true`) in place into a permanent registered account (`users.is_guest = false`), preserving `users.id`, every personal-layer record, and any active/completed `UserInitialRun` with zero duplicate initial runs.

### Request

- **Auth**: Required (`Depends(get_current_user)` — fail-closed `401` on missing/invalid/expired cookie or expired guest inactivity window).
- **Body**: `RegisterRequest` (`{ "email": "user@example.com", "password": "..." }`, same validation as `/api/auth/register`: normalized email, password length `8..128`).

### Responses

| Condition | HTTP Status | Headers | Response Body | Side Effects |
|---|---|---|---|---|
| Missing / invalid / expired guest session | `401 Unauthorized` | `WWW-Authenticate: Bearer` | `{"detail": "Not authenticated"}` | None (fail-closed) |
| Caller is already registered (`user.is_guest == False`) | `409 Conflict` | — | `{"detail": "Аккаунт уже зарегистрирован"}` | None |
| Invalid email or password length | `422 Unprocessable Entity` | — | Validation error detail | None |
| `email` already taken by another user (case-insensitive) | `409 Conflict` | — | `{"detail": "Email already registered"}` | None (guest workspace remains intact & active) |
| Success | `200 OK` | `Set-Cookie: upivo_session=<new-jwt>; HttpOnly; SameSite=lax; Path=/; Max-Age=<auth_token_ttl_seconds>` (+ `Secure` outside dev) | `LoginResponse`: `{"token": "...", "token_type": "bearer", "user_id": 42, "email": "user@example.com", "is_guest": false}` | Locks `users` row `FOR UPDATE`, sets `email`, `password_hash = scrypt(...)`, `is_guest = false`, `guest_client_key_hash = NULL`, `updated_at = now`; **0 changes to `user_initial_runs`**, **0 Celery tasks** |

---

## 3. Updates to Existing Auth & Onboarding Endpoints

### 3.1 `GET /api/auth/me` (`backend/app/api/auth.py`)

- **Response schema** (`CurrentUserResponse`):
  ```json
  { "user_id": 42, "email": null, "is_guest": true }
  ```
  (For registered users: `{"user_id": 7, "email": "person@example.com", "is_guest": false}`.)
- **Stale cookie cleanup on `401`**: If the request contained the `upivo_session` cookie and authentication fails (invalid token, deleted user, or expired guest inactivity window), return `401 Unauthorized` **and** include `delete_cookie(upivo_session)` on the `401` response so the browser clears the invalid `HttpOnly` cookie and avoids a fail-closed loop on subsequent public calls (`POST /api/sources/preview`, `POST /api/onboarding/guest-complete`).

### 3.2 `POST /api/auth/login` (`backend/app/api/auth.py`)

- **Guard**: `login_user` rejects `user.is_guest == True` or `user.password_hash is None` with `UnknownLoginError` (`401 {"detail": "Invalid email or password"}`) — guests can never authenticate via password login.
- **Response** (`LoginResponse`): adds `is_guest: bool = False`.
- **Cookie replacement**: Overwrites `upivo_session` cookie with the logged-in registered account's JWT (irreversibly clearing any prior guest cookie in the browser without touching the registered account's data).

### 3.3 `POST /api/auth/register` (`backend/app/api/auth.py`)

- **Unchanged contract**: Remains strictly for creating a brand-new registered account (`is_guest = false`, `201 Created`, no `Set-Cookie`). Used by fresh visitors from Welcome, Demo Mode users (0 demo items migrated), and visitors registering from a rate-limited/paused onboarding completion screen (draft migrated + `POST /api/onboarding/complete` triggered).

### 3.4 `POST /api/auth/change-password` (`backend/app/api/auth.py`)

- **Guard**: If `user.is_guest == True`, return **`403 Forbidden`** (`{"detail": "Смена пароля недоступна в гостевом режиме. Сначала создайте аккаунт."}`) before calling `verify_password`.

### 3.5 `DELETE /api/auth/me` (`backend/app/api/auth.py`)

- **Works identically for both Registered Users and Live Guests** (`204 No Content`): calls `delete_user_account(session, user.id)` (removes all personal-layer rows + `users` row, keeps shared catalog untouched) and clears `upivo_session` cookie. Used by Live Guest explicit exit/reset flow (FR-011).

### 3.6 `POST /api/onboarding/initial-run/retry` (`backend/app/api/onboarding.py`)

- Resolves full `User` via `Depends(get_current_user)` + `request: Request`.
- For **Live Guests (`user.is_guest == True`)**:
  1. First verifies `GUEST_LIVE_RUNS_ENABLED` — if `False`, returns `503 Service Unavailable` (`code: "guest_live_runs_paused"`) with zero DB mutation.
  2. Checks retry eligibility (non-`failed` or `manual_retry_count >= max_manual_retries` → `409 Conflict` without burning a rate-limit token).
  3. Enforces optional `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW` (`429 Too Many Requests` + `Retry-After` + `code: "guest_live_run_rate_limited"`) **before** incrementing `manual_retry_count` or dispatching Celery.
  4. Otherwise executes identical bounded retry (`generation + 1`, `manual_retry_count + 1`, max `2`) as registered users.
- For **Registered Users (`user.is_guest == False`)**: behavior unchanged from Spec 006.

### 3.7 Existing User-Scoped Endpoints (`/api/feed`, `/api/users/{user_id}/*`, `/api/favorites`, `/api/digests`, `/api/onboarding/complete`, `/api/onboarding/initial-run`)

- Automatically support active Live Guests (`session.is_guest == True`) via `get_current_user` / `get_current_user_id` / `require_same_user`:
  - Cross-workspace access (Guest A requesting `/api/users/{guest_b_id}/sources` or `/api/feed?user_id={user_b_id}`) → **`403 Forbidden`**.
  - Expired guest inactivity (`last_active_at < now - GUEST_RETENTION_DAYS`) → **`401 Unauthorized`** (fail-closed).
  - Read endpoints (`GET /api/feed`, `GET /api/onboarding/initial-run`, etc.) never initiate source collection or AI analysis (FR-008).
  - Adding/updating sources or interests post-initial-run in Live Guest Mode operates against already-ingested shared catalog rows and never re-triggers `pipeline.run_onboarding_initial_run` (FR-006).

---

## 4. Maintenance-Only Celery Task Contract (`guests.cleanup_expired`)

- **Task name**: `guests.cleanup_expired` (`backend/app/workers/tasks.py`)
- **Schedule key**: `guests-cleanup-expired` in `build_beat_schedule()` (`backend/app/workers/celery_app.py`)
- **Gating**: Scheduled when `settings.guest_cleanup_enabled == True` (default `True`, interval `3600.0s`) — **completely independent** of `SCHEDULED_PIPELINE_ENABLED` (default `False`).
- **Hard boundary**: MUST NEVER import or execute `run_shared_pipeline`, `collect_for_user`, `sync_sources`, `run_common_analysis`, or any connector/AI provider.
- **Algorithm**:
  1. If `not settings.guest_cleanup_enabled`: return `{"status": "skipped_disabled", "deleted": 0}`.
  2. Compute `cutoff = utc_now() - timedelta(days=settings.guest_retention_days)`.
  3. Select up to `settings.guest_cleanup_batch_size` candidate IDs: `SELECT id FROM users WHERE is_guest = true AND COALESCE(last_active_at, created_at) < :cutoff ORDER BY last_active_at ASC LIMIT :batch_size`.
  4. For each candidate `uid`: lock row (`SELECT id FROM users WHERE id = :uid AND is_guest = true AND COALESCE(last_active_at, created_at) < :cutoff FOR UPDATE SKIP LOCKED` on PostgreSQL; plain re-check on SQLite); if still matched, call `delete_user_account(session, uid)`.
  5. Return compact JSON summary: `{"status": "completed", "checked": <int>, "deleted": <int>}`.
