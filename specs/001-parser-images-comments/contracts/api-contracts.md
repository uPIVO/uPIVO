# API & UI Contracts: Parser Images and Community Opinion Summaries

**Feature**: `001-parser-images-comments`
**Date**: 2026-12-02

All read-facing `/api/*` endpoints remain authenticated (Bearer token) and read strictly from persisted database state without triggering external fetches (Constitution Principles I & III).

---

## 1. Public Media Endpoint (Intentional Auth Exception)

### `GET /media/{storage_key}`

- **Auth**: None (public, unguessable UUIDv4 key; documented exception to Constitution Principle III).
- **Path parameter**: `storage_key` matching `^[0-9a-f]{32}\.(jpg|png|webp)$`.
- **Responses**:
  - `200 OK`: Binary image body with:
    - `Content-Type`: `image/jpeg`, `image/png`, or `image/webp`
    - `Cache-Control: public, max-age=31536000, immutable`
    - `X-Content-Type-Options: nosniff`
  - `404 Not Found`: Invalid key format or file missing in managed media storage (no internal paths leaked).

---

## 2. Shared Response Schemas (`backend/app/schemas/feed.py`)

### `FeedItemImageSchema`
```json
{
  "id": 101,
  "url": "/media/9f8c7b6a5d4e3f2a1b0c9d8e7f6a5b4c.jpg",
  "mime_type": "image/jpeg",
  "width": 1280,
  "height": 720,
  "is_primary": true,
  "position": 0
}
```
- `url` is always built from `MEDIA_PUBLIC_BASE_URL` + `storage_key` (never an external hotlink).

### `CommunityOpinionSchema`
```json
{
  "summary": "Читатели в целом положительно оценили обновление, но часть комментаторов выразила сомнения в стабильности...",
  "comment_count": 42,
  "generated_at": "2026-12-02T14:30:00Z"
}
```

### `SourceCommentSchema`
```json
{
  "id": 501,
  "external_id": "t1_abc123",
  "parent_external_id": null,
  "reply_depth": 0,
  "author_label": "alice_dev",
  "body_text": "We tested this in production and saw a 20% latency drop.",
  "score": 84,
  "selection_bucket": "top",
  "published_at": "2026-12-02T12:15:00Z"
}
```

---

## 3. Updated Feed Endpoints

### `GET /api/feed` (`FeedItemListItem`)
Also reused by `GET /api/digests/{digest_id}` and `GET /api/favorites`.

Adds one optional field to `FeedItemListItem`:
```json
{
  "id": 123,
  "title": "...",
  "summary": "...",
  "published_at": "2026-12-02T10:00:00Z",
  "source": { "id": 1, "name": "Habr", "type": "habr" },
  "original_url": "https://habr.com/...",
  "is_cluster": false,
  "cluster_id": null,
  "items_count": 1,
  "related_sources": [],
  "preview_image": {
    "id": 101,
    "url": "/media/9f8c7b6a5d4e3f2a1b0c9d8e7f6a5b4c.jpg",
    "mime_type": "image/jpeg",
    "width": 1280,
    "height": 720,
    "is_primary": true,
    "position": 0
  }
}
```
- `preview_image` is `null` when the item/cluster has no stored images.
- Collapsed feed cards MUST render at most this single `preview_image` (and omit the image slot when `null`).

### `GET /api/feed/{item_id}` (`FeedItemDetail`)
Adds three fields to `FeedItemDetail`:
```json
{
  "id": 123,
  "title": "...",
  "summary": "...",
  "body_text": "...",
  "author": "...",
  "published_at": "2026-12-02T10:00:00Z",
  "original_url": "https://habr.com/...",
  "source": { "id": 1, "name": "Habr", "type": "habr" },
  "tags": ["python"],
  "extracted_entities": {},
  "is_cluster": false,
  "cluster_id": null,
  "items_count": 1,
  "related_items": [],
  "images": [ ... ],
  "community_opinion": { ... },
  "comments": [ ... ]
}
```
- `images`: All collected images for the item (or deduplicated across all items in the cluster), primary first; `[]` if none.
- `community_opinion`: Shared `CommunityOpinionSchema` for the item (or cluster when `is_cluster=true`); `null` when comments are absent or below the minimum threshold.
- `comments`: Persisted raw comments for the item (or cluster), ordered by `selection_bucket` (`top` -> `latest` -> `recent`), `score DESC NULLS LAST`, `published_at DESC NULLS LAST`; `[]` if none.

---

## 4. UI Rendering Contract (for Upcoming Next.js Frontend)

1. **Collapsed feed card**: Render `preview_image` if non-null; render nothing (no placeholder) if `null`.
2. **Expanded item/cluster view**:
   - Render all `images` in a gallery/strip (omit if `images` is empty).
   - Render **"Мнение общества"** directly beneath the main news `summary` only when `community_opinion !== null` (omit completely when `null`).
   - Render an optional collapsible **"Комментарии ({comments.length})"** section directly beneath "Мнение общества" (collapsed by default, expandable on demand) only when `comments.length > 0`.
