# Data Model: Figma Frontend Transfer & Backend Gaps

**Feature**: `005-figma-frontend-transfer` | **Date**: 2026-12-20

## 1. Backend Database Schema Evolution (`0018_frontend_mvp_gaps`)

Base revision: `0017_cards_caption_folder`

### 1.1 `digests` (existing table — add folder assignment)
| Column | Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `folder_id` | `BigInteger` | `True` | `NULL` | FK → `folders.id` (`ON DELETE SET NULL`), indexed (`ix_digests_folder_id`). Allows saved digests to live in custom folders; deleting a folder moves digests back to `Без папки` (`folder_id = NULL`). |

### 1.2 `user_digest_settings` (existing table — extend settings)
| Column | Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `default_type` | `String(16)` | `False` | `'general'` | Allowed values: `'general'`, `'topic'`. |
| `schedule_time` | `String(5)` | `False` | `'20:00'` | 24-hour `HH:MM` string (validated `00:00`..`23:59`). |
| `source_ids` | `JSON` | `True` | `NULL` | Optional JSON list of `int` (`sources.id`); `NULL` or `[]` means all enabled user sources. |

### 1.3 `sources` & `user_sources` (existing tables — health, manual re-check & personal display name)
| Table.Column | Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `sources.sync_status` | `String(16)` | `False` | `'active'` | Allowed values: `'active'`, `'syncing'`, `'error'`. Combined with `user_sources.enabled`: if `enabled == False`, API exposes `status = 'disabled'`. |
| `sources.last_error` | `Text` | `True` | `NULL` | Human-readable failure reason (redacted of internal secrets/stacktraces) when `sync_status == 'error'`. |
| `sources.last_manual_check_at` | `DateTime(tz=False)` | `True` | `NULL` | Timestamp of last manual check via `POST /api/users/{user_id}/sources/{source_id}/check`, used to enforce atomic 60-second cooldown (`429 Retry-After`). |
| `user_sources.display_name` | `String(255)` | `True` | `NULL` | Per-user custom source display name so renaming a source never mutates shared `sources.name` across users. |

### 1.4 Cascade & Deletion Invariants
- **Deleting a folder (`DELETE /api/users/{user_id}/topics/{topic_id}`):**
  - `feed_item_folders` rows for `folder_id` are deleted.
  - `favorites.folder_id` and `digests.folder_id` are set to `NULL` (`ON DELETE SET NULL`), preserving all bookmarked posts and digests under `Без папки`.
- **Deleting a user (`DELETE /api/auth/me`):**
  - Removes all user-owned personal records (`user_sources`, `user_interests`, `feedback`, `user_item_scores`, `favorites`, `folders`, `feed_item_folders`, `digests`, `digest_items`, `user_digest_settings`, and `users` row) while leaving shared `sources`, `feed_items`, and `content_clusters` untouched (Constitution Principle I).

---

## 2. Frontend State Model

### 2.1 Redux Toolkit Store (`frontend/src/store/`)
- `auth`: `{ status: 'idle'|'loading'|'authenticated'|'guest'|'unauthenticated', user: { id, email } | null, sessionExpired: boolean, error: string | null }`
- `feed`: `{ items, total, limit, offset, loading, error, query: string, sourceTypes: SourceType[], sourceIds: number[], hiddenIds: Record<string, boolean>, detailById, offlineCached: boolean }`
- `digests`: `{ items, settings, activeDigest, generating: boolean, generateError: string | null, loading: boolean }`
- `favorites`: `{ items, folders, loading: boolean, error: string | null }`
- `sources`: `{ items, loading: boolean, checkCooldownUntil: Record<number, number> }`
- `interests`: `{ items, loading: boolean }`
- `ui`: `{ toast: { id, message, tone, undoAction? } | null, fontSizePx: number }`

### 2.2 Guest Sandbox (`localStorage` key `upivo_guest_v1`)
```ts
interface GuestSandboxState {
  onboarded: boolean;
  sources: Array<{
    id: number; // negative local IDs (-1, -2, ...)
    type: 'telegram' | 'habr' | 'reddit' | 'youtube';
    url: string;
    name: string;
    enabled: boolean;
    status: 'active';
    createdAt: string;
  }>;
  interests: Array<{ id: number; text: string }>;
  reactions: Record<string, 'interested' | 'not_interested'>;
  hiddenKeys: string[];
  folders: Array<{ id: number; name: string; description: string | null }>;
  bookmarks: Array<{
    targetType: 'feed_item' | 'cluster' | 'digest';
    targetId: number;
    folderId: number | null;
    createdAt: string;
  }>;
  digestSettings: {
    defaultType: 'general' | 'topic';
    periodHours: number;
    maxItems: number;
    scheduleTime: string;
    sourceIds: number[] | null;
  };
  deletedDigestIds: number[];
}
```
- **Reopen behavior:** If `auth` is unauthenticated and `upivo_guest_v1.onboarded === true`, initial route `/` redirects straight to `/feed`.
- **Registration from guest mode:** Only step 1 (email, password, confirm password, 2 checkboxes) is shown; on success, auto-login runs, `sources` and `interests` are posted to backend (ignoring `409`/duplicate responses), `upivo_guest_v1` is cleared, and user navigates straight to `/feed`.
- **Login into existing account:** `upivo_guest_v1` is cleared without migrating draft data.
