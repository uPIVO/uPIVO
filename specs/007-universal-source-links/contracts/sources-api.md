# Interface Contracts: Universal Source Links & Multi-Feed Support

**Feature**: `007-universal-source-links` | **Date**: 2026-12-21

All error messages shown to users MUST be written in Russian (`FR-003`, `SR-007`) and MUST NOT leak internal hostnames, IP addresses, proxy details, stack traces, or raw upstream payloads.

---

## 1. `POST /api/sources/preview`

Resolves, validates, and canonicalizes a public source link or shorthand across Telegram, Habr, Reddit, and YouTube. Performs live SSRF-hardened verification for Habr RSS feeds and YouTube `@handle`/`/c/`/`/user/` channels (cached 24h in Redis).

### Authentication & Privacy (Constitution Principle III `v1.3.0`)
- **Pure guest** (no `upivo_session` cookie AND no `Authorization` header): allowed. `existing_source_id` is **always `null`**; zero database queries to `sources` or `user_sources` are executed.
- **Authenticated user** (valid `upivo_session` cookie, or valid `Authorization: Bearer` when no cookie is present): allowed. Looks up matching shared `sources.id` and returns it in `existing_source_id` (`int | null`).
- **Invalid / expired credentials** (`upivo_session` cookie present and invalid/expired/deleted user, OR no cookie + invalid/expired `Authorization` header): **MUST fail closed with `401 Unauthorized`** (`{"detail": "Not authenticated"}`, `WWW-Authenticate: Bearer`). Never falls back to guest or from cookie to Bearer.

### Request
```json
{
  "url": "@durov"
}
```
- `url`: `string`, `min_length=1`, `max_length=4096`.

### Responses

#### `200 OK`
```json
{
  "platform": "youtube",
  "canonical_url": "https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx",
  "external_id": "UCxxxxxxxxxxxxxxxxxxxxxx",
  "name": "Veritasium",
  "existing_source_id": null
}
```
- For unauthenticated guests: `existing_source_id` is guaranteed `null`.
- For Telegram public channels: `canonical_url = "https://t.me/<username_lower>"`, `external_id = "<username_lower>"`, `name = "@<username_lower>"`.
- For Telegram private numeric channels (`-100<digits>` or `t.me/c/<digits>[/<post_id>]`): `canonical_url = "-100<digits>"`, `external_id = "-100<digits>"`, `name = "-100<digits>"`.
- For Habr feeds: `canonical_url = "https://habr.com/ru/rss/..."`, `external_id = "habr:articles" | "habr:hub:<slug>" | "habr:user:<login>" | "habr:company:<slug>" | "habr:flow:<slug>"`.
- For Reddit subreddits: `canonical_url = "https://www.reddit.com/r/<name_lower>/"`, `external_id = "<name_lower>"`, `name = "r/<name_lower>"`.

#### `401 Unauthorized`
Returned when an invalid/expired `upivo_session` cookie or invalid `Authorization` header is supplied.
```json
{
  "detail": "Not authenticated"
}
```

#### `422 Unprocessable Entity`
Returned on syntactic validation failure, disallowed URL/scheme/host/port/userinfo, or confirmed non-existent YouTube channel / Habr RSS feed (404/410/non-RSS HTML).
```json
{
  "detail": "Для YouTube поддерживаются только ссылки на каналы (например, youtube.com/@handle или youtube.com/channel/UC...)."
}
```

#### `429 Too Many Requests`
Headers: `Retry-After: <seconds>`
- Triggered when:
  - Authenticated user exceeds 15 uncached outbound checks / 60s.
  - Unauthenticated guest IP exceeds 8 uncached outbound checks / 60s OR 30 total preview requests / 60s.
```json
{
  "detail": "Слишком много проверок источников. Попробуйте снова через 42 сек.",
  "retry_after_seconds": 42
}
```

#### `503 Service Unavailable`
Returned when an outbound YouTube or Habr verification fails due to timeout (`> 10s`), upstream `5xx`/`429`, DNS/network failure, blocked redirect, or oversized response (`> 2 MB`).
```json
{
  "detail": "Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту."
}
```

---

## 2. `POST /api/users/{user_id}/sources`

Attaches a shared catalog source to the authenticated user (`require_same_user`: `401` unauthenticated, `403` cross-user). Applies the exact same parsing, canonicalization, SSRF-hardened live verification, 24h Redis cache, and per-user rate limiting (15 uncached/min) as `POST /api/sources/preview`.

### Request
```json
{
  "type": "habr",
  "url": "habr.com/ru/hubs/python/top/daily/",
  "name": null
}
```
- `type`: `"telegram" | "habr" | "reddit" | "youtube"` (must match the platform detected from `url`; mismatch returns `422`).
- `url`: `string` (`1..4096`). Accepts full URLs, scheme-less URLs, and platform shorthands (`@username`, `r/<name>`, `-100<digits>`).
- `name`: optional custom display name (`max_length=255`). If omitted/empty, uses the platform default name (or existing shared source's name).

### Responses

#### `201 Created`
Returns `SourceLinkResponse` (unchanged schema) when a new `user_sources` row is created (whether the shared `sources` row was newly inserted or already existed from another user).

#### `409 Conflict` — Active Duplicate (`FR-005`)
Returned when `user_sources(user_id, source_id)` already exists with `enabled = true`.
```json
{
  "detail": "Вы уже подписаны на этот источник",
  "code": "source_already_subscribed",
  "existing_source_id": 42,
  "existing_enabled": true
}
```

#### `409 Conflict` — Disabled Duplicate (`FR-005`)
Returned when `user_sources(user_id, source_id)` already exists with `enabled = false`.
```json
{
  "detail": "Этот источник уже добавлен, но отключён. Включите его повторно.",
  "code": "source_already_exists_disabled",
  "existing_source_id": 42,
  "existing_enabled": false
}
```

#### `404 Not Found` / `422 Unprocessable Entity` / `429 Too Many Requests` (+ `Retry-After`) / `503 Service Unavailable`
Same error schemas and Russian messages as `POST /api/sources/preview`, plus `422` when `payload.type` does not match the platform of `payload.url`.

---

## 3. `PATCH /api/users/{user_id}/sources/{source_id}`

Updates `enabled`, replaces `url`, and/or renames `name` (`require_same_user`).

### Request (`SourceUpdateRequest`)
```json
{
  "enabled": true
}
```
or URL replacement:
```json
{
  "url": "https://www.youtube.com/@veritasium/videos",
  "name": "Veritasium"
}
```
- When `url` is provided, applies the exact same universal parser, live Habr/YouTube SSRF-hardened verification, 24h Redis cache, and per-user rate limit (15 uncached/min) as `preview` and `POST`.
- If the resolved `target_source.id` differs from `source_id` and the user already has a `user_sources` row for `target_source.id`, returns **`409 Conflict`** with the exact same structured body (`source_already_subscribed` when `enabled=true` or `source_already_exists_disabled` when `enabled=false` + `existing_source_id` + `existing_enabled`).

### Responses
- `200 OK`: updated `SourceLinkResponse`.
- `404 Not Found`: unknown user or user source link.
- `409 Conflict`: structured active or disabled duplicate payload (same as Section 2).
- `422 Unprocessable Entity` / `429 Too Many Requests` (+ `Retry-After`) / `503 Service Unavailable`.

---

## 4. Canonical Russian User-Facing Error Messages

Both backend validation and frontend `sourceUrl.ts` MUST use consistent, specific Russian messages:

| Scenario | HTTP | Russian `detail` |
|---|---|---|
| Empty input | 422 | `"Укажите ссылку на источник."` |
| Too long (`> 4096`) / control chars / invalid URL syntax / bad scheme / userinfo / non-standard port | 422 | `"Некорректный формат ссылки. Укажите публичную ссылку Telegram, Habr, Reddit или YouTube."` |
| Unknown/unsupported domain | 422 | `"Неподдерживаемая ссылка. Поддерживаются только Telegram, Habr, Reddit и YouTube."` |
| Platform mismatch on `POST` (`type` vs `url`) | 422 | `"Ссылка не соответствует выбранной платформе."` |
| Bare word without `@` in auto-detect | 422 | `"Чтобы добавить Telegram-канал по имени, укажите его через @ (например, @durov) или ссылку https://t.me/durov."` |
| Telegram invite link (`/+`, `/joinchat/`) | 422 | `"Пригласительные ссылки Telegram не поддерживаются. Укажите публичный канал вида @username или https://t.me/username."` |
| Telegram invalid username / service path / extra non-numeric tail | 422 | `"Некорректная ссылка на канал Telegram. Укажите публичный канал вида @username или https://t.me/username (5–32 символа, начинается с латинской буквы)."` |
| Habr standalone article (`/articles/<id>/`, `/post/<id>/`) | 422 | `"Отдельные статьи Habr нельзя отслеживать как источник. Укажите общую ленту, хаб (/hubs/...), автора (/users/...), блог компании (/companies/...) или поток (/flows/...)."` |
| Habr news (`/news/`, `/rss/news/`, `/companies/.../news/`) | 422 | `"Лента новостей Habr не поддерживается. Укажите общую ленту статей, хаб, автора, блог компании или поток."` |
| Habr other unsupported path (comments, search, sandbox, settings) | 422 | `"Эта страница Habr не поддерживается как лента. Поддерживаются общая лента, хабы, авторы, блоги компаний и потоки."` |
| Habr RSS live check 404 / HTML / invalid XML | 422 | `"Лента Habr не найдена или недоступна по этой ссылке. Проверьте название хаба, автора, компании или потока."` |
| Reddit `redd.it` short link | 422 | `"Короткие ссылки redd.it не содержат названия сабреддита. Откройте пост и скопируйте ссылку вида https://www.reddit.com/r/name/."` |
| Reddit non-subreddit (`/u/`, `/user/`, homepage, search, invalid name) | 422 | `"Некорректная ссылка Reddit. Укажите сабреддит вида r/name или ссылку https://www.reddit.com/r/name/."` |
| YouTube video / Shorts / live watch / playlist / `youtu.be` / search / homepage | 422 | `"Для YouTube поддерживаются только ссылки на каналы (например, youtube.com/@handle или youtube.com/channel/UC...)." ` |
| YouTube channel not found (404/410/no `UC...` ID in HTML) | 422 | `"YouTube-канал не найден. Проверьте ссылку на канал."` |
| Active duplicate subscription | 409 | `"Вы уже подписаны на этот источник"` |
| Disabled duplicate subscription | 409 | `"Этот источник уже добавлен, но отключён. Включите его повторно."` |
| Rate limit exceeded | 429 | `"Слишком много проверок источников. Попробуйте снова через <N> сек."` |
| Upstream timeout / 5xx / blocked redirect / body > 2 MB / network failure | 503 | `"Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту."` |

---

## 5. Frontend UI Contracts

### 5.1 `frontend/src/api/client.ts` & `frontend/src/store/sourcesSlice.ts`
- `ApiError` carries optional `code?: string`, `existingSourceId?: number`, `existingEnabled?: boolean` parsed from error response JSON alongside `status`, `detail`, `rawDetail`, `retryAfterSeconds`.
- `addSourceThunk` and `updateSourceThunk` reject with structured `SourceActionError` (`{ message, status?, code?, existingSourceId?, existingEnabled?, retryAfterSeconds? }`) while continuing to store `message` in `state.error`.

### 5.2 `OnboardingSourcesPage.tsx`
- Input element uses `type="text"` + `inputMode="url"` + `autoComplete="off"` + `autoCapitalize="none"` + `spellCheck={false}` inside `<form noValidate>`.
- Updated placeholder (`"@channel, t.me/..., habr.com/..., r/..., youtube.com/@..."`) and helper copy explaining supported platforms and `@username` / `r/name` shorthands.
- Both **guest** and **authenticated** modes run fast local pre-validation (`parseLocalSourceUrl`) to reject clearly invalid URLs immediately without network calls, then call `previewSource({ url: trimmed }, signal)` on the server so guests receive live YouTube `UC...` resolution and live Habr RSS verification.
- Removes the hardcoded `if (err.status === 422) setError('Поддерживаются ссылки...')` override — always shows the specific Russian `err.detail`.
- On `409` with `existingEnabled === false` (or matching disabled guest source): shows the Russian message with an inline **"Включить источник"** button calling `updateSourceThunk` (`{ enabled: true }`) or `updateGuestSourceLink` (`{ enabled: true }`).

### 5.3 `AddSourceSheet.tsx` (`mode: 'add' | 'replace'`)
- Input element uses `type="text"` + `inputMode="url"` + `autoComplete="off"` + `autoCapitalize="none"` + `spellCheck={false}` with updated Russian placeholder and helper copy.
- Both **guest** and **authenticated** modes call `previewSource` on the server after local pre-validation.
- On the `'preview'` confirmation step: displays the detected platform as a **read-only badge** (no interactive `<PlatformPicker>` allowing mismatched `platform` + `canonicalUrl` submission per `FR-004`), with a "Назад" button to edit the link.
- On `409` with `existingEnabled === false` (or matching disabled guest source): renders an inline **"Включить снова"** button to re-enable the existing subscription and close the sheet.
- In guest `replace` mode, updates `type`, `url`, and `name` in `guestStorage`.

### 5.4 `guestMigration.ts` & `RegisterPage.tsx`
- `GuestMigrationResult` includes `failedSourceDetails: Array<{ name: string; url: string; reason: string; status: number }>`.
- `409` responses (active or disabled) are silently deduplicated and removed from `remainingSources`.
- `422` / `429` / `503` / `500` / network (`0`) responses preserve the source in `remainingSources`, capture the Russian `reason` (`err.detail`), and continue migrating all remaining sources.
- `RegisterPage.tsx` displays clear Russian feedback naming any unmigrated source(s) and their Russian reason(s).
