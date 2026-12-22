# Data Model: Immediate Live Initial Run for Guests & Explicit Demo Mode

**Feature**: `008-guest-live-pipeline` | **Date**: 2026-12-21 | **Spec**: [`spec.md`](./spec.md)

---

## 1. PostgreSQL Schema Evolution (Alembic Revision `0020_guest_workspaces`)

**Revision chain**:
- `revision = "0020_guest_workspaces"`
- `down_revision = "0019_user_initial_runs"` (verified current Alembic head in `backend/alembic/versions/0019_user_initial_runs.py`)

### 1.1 `users` Table Changes (`backend/app/models/user.py`)

No new database tables are created. The existing `users` table is evolved forward to represent both permanent registered accounts (`is_guest = false`) and temporary Live Guest workspaces (`is_guest = true`).

| Column | Type | Nullable | Default | Constraints / Notes |
|---|---|---|---|---|
| `id` | `BigInteger` | `NOT NULL` | `Identity(always=True)` | Existing PK |
| `email` | `String(320)` | **`NULL`** *(was `NOT NULL`)* | `NULL` | Existing `UNIQUE` (multiple `NULL`s allowed in PostgreSQL & SQLite; duplicate non-null emails rejected) |
| `password_hash` | `String(255)` | **`NULL`** *(was `NOT NULL`)* | `NULL` | `scrypt` hash for registered users; `NULL` for guests |
| **`is_guest`** *(NEW)* | `Boolean` | `NOT NULL` | `server_default=text("false")` | Backfills all existing rows as `false` |
| **`last_active_at`** *(NEW)* | `DateTime(timezone=False)` | `NULL` | `NULL` | UTC naive timestamp; mandatory non-null when `is_guest = true`; throttled updates on authenticated guest requests |
| **`guest_client_key_hash`** *(NEW)* | `String(64)` | `NULL` | `NULL` | Lowercase hex `sha256(client_key)` for 60s concurrent-completion idempotency; `UNIQUE` (`uq_users_guest_client_key_hash`); cleared to `NULL` on upgrade |
| `created_at` | `DateTime(timezone=False)` | `NOT NULL` | `CURRENT_TIMESTAMP` | Existing |
| `updated_at` | `DateTime(timezone=False)` | `NULL` | `NULL` | Existing; updated on guest-to-registered upgrade |

#### Table Constraints & Indexes Added in `0020_guest_workspaces`

1. **`ck_users_guest_credentials`** (`CheckConstraint`):
   ```sql
   (is_guest = true AND email IS NULL AND password_hash IS NULL AND last_active_at IS NOT NULL)
   OR
   (is_guest = false AND email IS NOT NULL AND password_hash IS NOT NULL AND guest_client_key_hash IS NULL)
   ```
   - Enforces at the database engine level that:
     - A guest row can **never** carry an email or password hash and **always** has a `last_active_at` retention anchor.
     - A registered user row **always** has both `email` and `password_hash` and **never** retains a stale `guest_client_key_hash`.
   - Compatible with both PostgreSQL 16 and SQLite 3.45+ (Python 3.12 test suite).

2. **`uq_users_guest_client_key_hash`** (`UniqueConstraint` on `guest_client_key_hash`):
   - Allows arbitrary `NULL` rows (all registered users + any future non-keyed rows), while atomically preventing duplicate guest creation when two tabs submit the same `client_key` simultaneously.

3. **`ix_users_guest_last_active_at`** (`Index` on `("is_guest", "last_active_at")`):
   - Supports bounded-batch expired guest discovery (`WHERE is_guest = true AND last_active_at < :cutoff ORDER BY last_active_at ASC LIMIT :batch_size`) without full-table scans on registered users.

#### Migration Upgrade & Downgrade Safety

- **Upgrade (`0020_guest_workspaces.upgrade`)**:
  1. Add `is_guest` (`Boolean`, `nullable=False`, `server_default=sa.text("false")`), `last_active_at` (`DateTime(timezone=False)`, `nullable=True`), `guest_client_key_hash` (`String(64)`, `nullable=True`).
  2. Alter `email` and `password_hash` to `nullable=True`.
  3. Create unique constraint `uq_users_guest_client_key_hash`, check constraint `ck_users_guest_credentials`, and index `ix_users_guest_last_active_at`.
  - All pre-existing rows have `is_guest = false`, non-null `email`, non-null `password_hash`, and `guest_client_key_hash = NULL`, so `ck_users_guest_credentials` validates cleanly with zero data loss.
- **Downgrade (`0020_guest_workspaces.downgrade`)**:
  - Manually reviewed destructive note: if unclaimed guest rows (`is_guest = true`) exist at downgrade time, downgrade MUST first delete personal records of `is_guest = true` users (same safe table order as `delete_user_account`, resetting `folders.parent_id = NULL` first) and delete `users WHERE is_guest = true` before restoring `NOT NULL` on `email` and `password_hash`, dropping the check/unique/index constraints and new columns. Shared catalog tables (`sources`, `feed_items`, `content_clusters`, `community_opinion_summaries`) are untouched.

---

## 2. Personal-Layer vs Shared-Catalog Relationship Map

Live Guest workspaces participate in the exact existing relational model with **zero** table duplication:

```text
Shared Global Catalog (NEVER deleted on guest exit/cleanup; reused across all guests & users)
├── sources (id, type, name, canonical_url, external_id, sync_status, ...)
├── feed_items (id, source_id, external_id, title, body_text, raw_payload, summary, ...)
├── content_clusters (id, summary, importance, ...)
├── cluster_items (cluster_id, feed_item_id)
└── community_opinion_summaries (target_type, target_id, ...)

Personal Layer (scoped to users.id; 100% preserved on in-place upgrade; 100% deleted on guest exit/expiry)
users (id, is_guest, email, password_hash, last_active_at, guest_client_key_hash)
├── user_sources (user_id -> users.id, source_id -> sources.id, enabled, display_name)
├── user_interests (user_id -> users.id, text)
├── user_initial_runs (user_id -> users.id UNIQUE, status, generation, manual_retry_count, ...)
├── user_item_scores (user_id -> users.id, kind, unit_id, relevance_score, ...)
├── feedback (user_id -> users.id, kind, unit_id, reaction)
├── favorites (user_id -> users.id, target_type, target_id, folder_id)
├── folders (user_id -> users.id, parent_id -> folders.id, name, description)
│   └── feed_item_folders (folder_id -> folders.id, feed_item_id -> feed_items.id)
├── digests (user_id -> users.id, folder_id, items_snapshot, ...)
│   └── digest_items (digest_id -> digests.id, ...)
└── user_digest_settings (user_id -> users.id, default_type, period_hours, max_items, ...)
```

---

## 3. Lifecycle State Machines

### 3.1 Guest Workspace Lifecycle

```text
[Browser Local Draft] (0 DB rows; localStorage only)
   │
   ├── User taps "Открыть демо без настройки" ──► [Demo Mode] (client-only; 0 DB rows; 0 AI/collection)
   │                                                  ├── "Настроить источники" ──► [Browser Local Draft]
   │                                                  └── "Создать аккаунт" ──► Fresh Registered Account (0 demo items migrated)
   │
   ├── Blocked by pause (503) or rate limit (429) ──► [Blocked Local Draft] (0 DB rows; draft kept)
   │                                                  ├── "Создать аккаунт" ──► Fresh Account + Draft Migration + Initial Run
   │                                                  ├── "Войти" ──► Existing Registered Account (draft discarded)
   │                                                  └── "Открыть демо" ──► [Demo Mode]
   │
   └── POST /api/onboarding/guest-complete (202/200)
          │
          ▼
   [Active Live Guest] (users.is_guest = true, last_active_at fresh, HttpOnly JWT cookie)
       │
       ├── POST /api/auth/guest/upgrade (200) ──► [Registered Account]
       │       (SAME users.id; is_guest=false, email+password_hash set, guest_client_key_hash=NULL;
       │        all personal layer + user_initial_runs preserved; 0 duplicate runs)
       │
       ├── DELETE /api/auth/me (204) [Explicit Exit/Reset] ──► [Deleted]
       │       (delete_user_account removes personal layer + users row; cookie cleared; shared catalog intact)
       │
       ├── POST /api/auth/login (200) [Sign into existing account] ──► Browser switches to Existing Registered Account
       │       (guest cookie overwritten; local guest hint cleared; old unclaimed guest row left for TTL expiry)
       │
       └── Inactive > GUEST_RETENTION_DAYS ──► [Expired Live Guest]
               ├── Any API request ──► 401 Unauthorized (fail-closed; /api/auth/me clears stale cookie)
               └── Celery Beat guests.cleanup_expired ──► [Deleted] (batch delete_user_account; shared catalog intact)
```

### 3.2 `UserInitialRun` State Machine (Reused Unchanged from Spec 006)

- Live Guests use the exact same `UserInitialRun` statuses (`not_started` [virtual], `queued`, `running`, `completed`, `completed_with_warnings`, `skipped`, `failed`), monotonic `generation` fencing, `manual_retry_count <= 2`, lock backoff (`waiting_for_lock` → `lock_busy_exhausted`), and lazy staleness timeout (`queued > 180s`, `running > 600s` → `stalled_timeout`).
- Direct API call to `POST /api/onboarding/guest-complete` with `sources: []` atomically creates `UserInitialRun(status="skipped", reason_code="no_active_sources")` with 0 Celery dispatches (FR-012).
- Manual retry (`POST /api/onboarding/initial-run/retry`) on an active Live Guest enforces `guest_policy` (pause toggle + optional per-IP rate limit) before advancing `generation` or incrementing `manual_retry_count`.

---

## 4. Configuration Settings (`backend/app/core/config.py`)

All new settings have safe backward-compatible defaults (zero mandatory `.env.prod` changes):

| Env Variable | Python Field | Type & Validation | Default | Purpose |
|---|---|---|---|---|
| `GUEST_LIVE_RUNS_ENABLED` | `guest_live_runs_enabled` | `bool` | `True` | Global kill switch for guest live completions & guest manual retries (`false` → `503`) |
| `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW` | `guest_live_run_ip_rate_limit_per_window` | `int` (`ge=0`) | `0` | Optional per-IP quota (`0` = disabled for closed defense; `> 0` enables fixed-window `429`) |
| `GUEST_LIVE_RUN_IP_RATE_WINDOW_SECONDS` | `guest_live_run_ip_rate_window_seconds` | `int` (`gt=0`) | `3600` | Window length in seconds for per-IP guest live-run limiter |
| `GUEST_RETENTION_DAYS` | `guest_retention_days` | `int` (`gt=0`) | `7` | Inactivity TTL (days) for unclaimed Live Guest workspaces (also used as guest JWT TTL) |
| `GUEST_ACTIVITY_TOUCH_INTERVAL_SECONDS` | `guest_activity_touch_interval_seconds` | `int` (`gt=0`) | `900` | Minimum interval (15 min) between `users.last_active_at` updates for active guests |
| `GUEST_CLEANUP_ENABLED` | `guest_cleanup_enabled` | `bool` | `True` | Enables maintenance-only `guests.cleanup_expired` entry in Celery Beat (independent of `SCHEDULED_PIPELINE_ENABLED`) |
| `GUEST_CLEANUP_INTERVAL_SECONDS` | `guest_cleanup_interval_seconds` | `int` (`gt=0`) | `3600` | Cadence (seconds) for expired unclaimed guest cleanup task |
| `GUEST_CLEANUP_BATCH_SIZE` | `guest_cleanup_batch_size` | `int` (`gt=0, le=1000`) | `100` | Maximum expired guest workspaces deleted per cleanup task execution |

---

## 5. Redis Key Spaces

| Key Pattern | TTL | Producer / Consumer | Notes |
|---|---|---|---|
| `upivo:rl:guest_live_run:ip:{client_ip}` | `guest_live_run_ip_rate_window_seconds` (default `3600s`) | `app/services/guest_policy.py` via `app/core/rate_limit.py` | Only written when `guest_live_run_ip_rate_limit_per_window > 0`; bounded in-memory `OrderedDict` fallback when Redis unavailable; honors `TRUSTED_PROXY_CIDRS` |
| `upivo:rl:src_preview:ip:{client_ip}` | `60s` | Existing `source_verification.py` (Spec 007) | Unchanged |
| `upivo:rl:src_verify:ip:{client_ip}` | `60s` | Existing `source_verification.py` (Spec 007) | Unchanged; reused during `guest-complete` for uncached URLs |
| `upivo:src_verify:cache:*` | `86400s` | Existing `source_verification.py` (Spec 007) | Unchanged; previewed links hit cache during `guest-complete` |

---

## 6. Frontend State & Browser Storage Model

### 6.1 Redux `authSlice` (`frontend/src/store/authSlice.ts`)

```ts
export interface UserSession {
  userId: number;
  email: string | null;
  isGuest: boolean;
}

export type AuthMode =
  | 'idle'
  | 'loading'
  | 'authenticated'   // Registered permanent user (session !== null && !session.isGuest)
  | 'guest_live'      // Active Live Guest workspace (session !== null && session.isGuest)
  | 'demo'            // Explicit client-side static Demo Mode (session === null)
  | 'unauthenticated'; // Fresh visitor / signed out / expired (session === null)
```

Additional `AuthState` field:
- `guestExpiredNotice: string | null` — set to `'Гостевая сессия истекла — настройте источники заново или войдите в аккаунт'` when a returning or active Live Guest encounters `401`; displayed on `WelcomePage` and cleared on dismiss or entering onboarding/login/register.

### 6.2 Browser `localStorage` Keys (`frontend/src/guest/guestStorage.ts`)

| Key | Schema / Value | Written When | Cleared When |
|---|---|---|---|
| `upivo_guest_v1` | `GuestSandboxState`: `{ demoMode: boolean, draftClientKey: string, sources: GuestSource[], interests: GuestInterest[], reactions, hiddenKeys, folders, bookmarks, digestSettings, deletedDigestIds }` | Adding/removing onboarding draft sources/interests; entering or interacting inside Demo Mode | Live Guest completion succeeds; guest upgrades/registers; login into existing account; explicit Demo exit |
| `upivo_live_guest_hint_v1` | `"1"` | `completeGuestOnboardingThunk.fulfilled` or `checkSessionThunk.fulfilled` with `is_guest === true` | `upgradeGuestThunk.fulfilled`, `loginThunk.fulfilled`, `logoutThunk.fulfilled`, `deleteAccountThunk.fulfilled`, or boot/mid-use `401` guest-expiry handling |
| `upivo_initial_run_dismissed_v1` | `"${userId}:${generation}:${status}"` | User clicks «Скрыть» on terminal initial-run banner | `deleteAccountThunk.fulfilled` (unchanged from Spec 006; persists across in-place guest upgrade because `userId` is preserved!) |
| `upivo_feed_cache_v1` | `OfflineFeedCache` | Live feed load succeeds | Login, logout, delete account, exit demo, session expired |

> **Migration note for existing `upivo_guest_v1` in browsers**: Legacy stored objects containing `"onboarded": true` without `"demoMode"` MUST NOT auto-enter Demo Mode or block the new Welcome/Live Guest flow (`demoMode` defaults to `false` unless `"demoMode": true` is explicitly present).
