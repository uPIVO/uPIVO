# API Contracts: Backend Gaps for Figma Frontend MVP

**Feature**: `005-figma-frontend-transfer` | **Date**: 2026-12-20

All routes below are mounted under `/api` and require authentication (`HttpOnly` JWT cookie or `Authorization: Bearer`) + owner isolation (`401` unauthenticated, `403` cross-user) unless noted otherwise. Existing routes/fields remain backward-compatible.

---

## 1. Auth & Account Lifecycle (`/api/auth`)

### `POST /api/auth/change-password`
- **Auth**: Required (`get_current_user_id`)
- **Request**: `{ "current_password": "string", "new_password": "string (8..128)" }`
- **Responses**:
  - `204 No Content` — password updated
  - `400 Bad Request` — invalid current password (`detail: "Текущий пароль указан неверно"`) or new password same as current
  - `422 Unprocessable Entity` — validation error (length `<8` or `>128`)

### `DELETE /api/auth/me`
- **Auth**: Required (`get_current_user_id`)
- **Responses**:
  - `204 No Content` — user and all personal records deleted; auth session cookie cleared (`Set-Cookie` max-age=0).

---

## 2. Feed Search & Multi-Filters (`/api/feed`)

### `GET /api/feed` (extended)
- **Query Params**:
  - `user_id: int` (required, owner-checked)
  - `q?: str` — case-insensitive substring search across title, summary, body_text, cluster title/summary, and source name
  - `source_type?: list[SourceType]` — repeatable query param (`?source_type=habr&source_type=telegram`); single value remains valid
  - `source_id?: list[int]` — repeatable query param (`?source_id=1&source_id=4`)
  - `topic?: str` — kept for backward compatibility
  - `limit: int = 20` (`1..100`), `offset: int = 0` (`>=0`)
- **Response**: Unchanged `FeedResponse` (`{ items, total, limit, offset }`).

---

## 3. Digests: Deletion, Settings & Folders (`/api/digests`)

### `DELETE /api/digests/{digest_id}`
- **Query Params**: `user_id: int` (owner-checked, matching existing digest routes)
- **Responses**:
  - `204 No Content` — digest deleted
  - `404 Not Found` — digest not found or not owned

### `GET /api/digests/settings` & `PUT /api/digests/settings` (extended)
- **Request (`PUT`)** (all fields optional):
  ```json
  {
    "period_hours": 24,
    "max_items": 15,
    "default_type": "general",
    "schedule_time": "20:00",
    "source_ids": [1, 2, 5]
  }
  ```
- **Response (`GET` / `PUT`)**:
  ```json
  {
    "user_id": 1,
    "period_hours": 24,
    "max_items": 15,
    "default_type": "general",
    "schedule_time": "20:00",
    "source_ids": [1, 2, 5],
    "updated_at": "2026-12-20T10:00:00"
  }
  ```
- **Validation**: `default_type in {"general", "topic"}`, `schedule_time` matches `^([01]\d|2[0-3]):[0-5]\d$`, `source_ids` (when non-null) must be positive ints.

### `POST /api/digests/generate` (extended)
- **Request**: adds optional `source_ids?: list[int] | null` (if omitted, falls back to user's saved `source_ids` setting or all enabled sources).
- **Response**: `DigestDetailResponse` extended with `folder_id: int | null`.

### `GET /api/digests` & `GET /api/digests/{digest_id}` (extended)
- `DigestListItem` and `DigestDetailResponse` include `folder_id: int | null`.

### `PATCH /api/digests/{digest_id}/favorite` (extended)
- **Request** (optional body — empty body preserves existing toggle behavior):
  ```json
  { "is_favorite": true, "folder_id": 3 }
  ```
  - If body is omitted: toggles `is_favorite` (and clears `folder_id` when un-favoriting).
  - If `folder_id` is passed: verifies folder belongs to user (`404` otherwise), sets `is_favorite = true` (unless `is_favorite: false` explicitly passed) and updates `folder_id`.
- **Response**: `{ "id": 10, "is_favorite": true, "folder_id": 3, "message": "..." }`

---

## 4. Favorites & Folders (`/api/favorites`, `/api/users/{user_id}/topics`)

### `GET /api/favorites` (extended)
- **Query Params**: `limit` (1..100, def 20), `offset` (def 0), `folder_id?: int`, `without_folder?: bool = false`.
- **Response**: Unchanged `FavoritesListResponse` (`{ items, total, limit, offset }`).

### `DELETE /api/users/{user_id}/topics/{topic_id}`
- **Auth**: `require_same_user`
- **Responses**:
  - `204 No Content` — folder deleted; linked `favorites.folder_id` and `digests.folder_id` set to `NULL` (`Без папки`).
  - `404 Not Found` — folder not found for this user.

---

## 5. Sources: Preview, Health, URL Replace & Manual Check

### `POST /api/sources/preview`
- **Auth**: Required (`get_current_user_id`)
- **Request**: `{ "url": "string (1..4096)" }`
- **Behavior**: Purely local URL parsing/normalization + DB lookup in shared `sources` (NO external HTTP scraping). Supports only `telegram`, `habr`, `reddit`, `youtube`.
- **Responses**:
  - `200 OK`:
    ```json
    {
      "platform": "telegram",
      "canonical_url": "https://t.me/habr_com",
      "external_id": "habr_com",
      "name": "habr_com",
      "existing_source_id": 42
    }
    ```
  - `422 Unprocessable Entity` — unsupported platform or invalid URL format (with clear Russian `detail`).

### `SourceLinkResponse` (extended)
Existing fields plus:
```json
{
  "status": "active",
  "last_synced_at": "2026-12-20T09:30:00",
  "error_reason": null
}
```
- `status`: `'disabled'` if `enabled == false`, else `source.sync_status` (`'active' | 'syncing' | 'error'`).

### `PATCH /api/users/{user_id}/sources/{source_id}` (extended)
- **Request** (at least one field required; all optional):
  ```json
  { "enabled": true, "url": "https://t.me/new_channel", "name": "Новое название" }
  ```
- When `url` is provided: validates/normalizes URL (`422` on invalid), resolves/creates target `Source`, updates user's link (or returns `409` if user already linked to that target source), resets `sync_status` to `'syncing'` if newly created.
- When `name` is provided: updates display name (`1..255` chars).
- **Response**: updated `SourceLinkResponse`.

### `POST /api/users/{user_id}/sources/{source_id}/check`
- **Auth**: `require_same_user`
- **Behavior**: Enforces 60-second cooldown using `source.last_manual_check_at`. If within cooldown, returns `429 Too Many Requests` with header `Retry-After: <seconds>` and `{ "detail": "...", "retry_after_seconds": <int> }`. Otherwise updates `last_manual_check_at = now`, transitions `sync_status` from `'error'` to `'syncing'` (or keeps `'active'`), clears `last_error`, triggers non-blocking sync notification, and returns `200 OK` with updated `SourceLinkResponse`.
