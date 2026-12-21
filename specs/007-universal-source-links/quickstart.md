# Quickstart & Validation Guide: Universal Source Links & Multi-Feed Support

**Feature**: `007-universal-source-links` | **Branch**: `feat/007-universal-source-links`

This guide describes how to verify the feature end-to-end after implementation. Refer to [`data-model.md`](./data-model.md) for canonicalization rules and [`contracts/sources-api.md`](./contracts/sources-api.md) for exact request/response schemas.

---

## 1. Prerequisites & Local Environment

From the worktree root (`/Users/denis/workspace/uPIVO/.worktrees/007-universal-source-links`):

1. Start PostgreSQL and Redis and verify migrations are up to date (no new migration is required for this feature):
   ```bash
   uv run --no-project --python 3.12 start.py --setup
   ```
2. Verify zero schema drift in `backend/`:
   ```bash
   cd backend
   uv run alembic check
   ```
   Expected outcome: `No new upgrade operations detected.`

---

## 2. Automated Verification Suites

### Backend (from `backend/`)
```bash
uv run ruff check .
uv run pytest
```

Targeted suites covering this feature:
- **Critical security & SSRF negative suite (must be green first)**:
  - Disallowed hosts, non-HTTPS schemes, embedded credentials (`user:pass@host`), non-standard ports, backslashes, punycode lookalikes.
  - DNS resolution returning loopback (`127.0.0.1`, `::1`), RFC 1918 private (`10.0.0.1`, `172.16.0.1`, `192.168.1.1`), link-local / metadata (`169.254.169.254`, `fe80::1`), CGNAT (`100.64.0.1`), unspecified (`0.0.0.0`, `::`), and IPv4-mapped IPv6 (`::ffff:127.0.0.1`, `::ffff:169.254.169.254`) — including mixed public+private DNS responses.
  - Redirect chains: redirect to disallowed host, redirect to private IP, redirect loop exceeding 5 hops.
  - Proxy isolation (`trust_env=False` ignores `HTTPS_PROXY`/`HTTP_PROXY`).
  - Body size cap (`> 2 MB` via `Content-Length` or streaming) and wall-clock deadline (`> 10 s`).
  - XML DTD/entity rejection (`<!DOCTYPE`, `<!ENTITY`) and HTML-on-200 rejection for Habr RSS.
  - Auth fail-closed `401` on invalid/expired `upivo_session` cookie or Bearer on `POST /api/sources/preview`, and `existing_source_id === null` with zero DB queries for unauthenticated guests.
  - Spoofed `X-Forwarded-For` ignored when `TRUSTED_PROXY_CIDRS` is empty; right-to-left parsing when trusted proxy is configured.
- **Canonicalization, caching, rate-limiting & Habr multi-feed sync**:
  - All 4 platforms + all 5 Habr feed varieties + Telegram `t.me/c/<digits>/<post_id>` vs `-100<digits>`.
  - Redis 24h cache hit skips outbound HTTP and consumes 0 rate-limit quota (`preview -> attach`).
  - Rate limits enforce `429` + `Retry-After` (auth 15/min, guest IP 8/min uncached & 30/min total), including Redis-down in-memory fallback.
  - `POST`/`PATCH` duplicate returns `409` with structured `code`/`existing_source_id`/`existing_enabled` for active and disabled links; different user attaches to shared `Source` with `201`.
  - `source_sync.py` + `HabrService` syncs hub, author, company, flow, and general feeds strictly from their own RSS URLs.

### Frontend (from `frontend/`)
```bash
npm run lint
npm run typecheck
npm run test
```

Targeted frontend suites:
- `sourceUrl.ts` parser parity across all 4 platforms, shorthands, and Russian error messages.
- `OnboardingSourcesPage`: specific Russian `detail` displayed (not overwritten on `422`), guest mode calls `previewSource`, disabled duplicate re-enable action.
- `AddSourceSheet`: `type="text"` accepts `@username` and `r/python`, preview step locks platform (no mismatch possible), `409` active & disabled duplicate handling, guest replace flow.
- `guestMigration.ts`: silent dedup on `409`, partial failure retention & Russian error reporting on `422`/`429`/`503`.

---

## 3. Manual End-to-End Smoke Scenarios (Local Dev Stack)

Start backend (`uv run --no-project --python 3.12 start.py`) and frontend (`cd frontend && npm run dev`):

1. **Guest Preview Privacy & Fail-Closed Auth**:
   - Unauthenticated `POST /api/sources/preview` with `{"url": "@durov"}` → `200`, `canonical_url = "https://t.me/durov"`, `name = "@durov"`, `existing_source_id = null`.
   - Same request with `Cookie: upivo_session=invalid.jwt.token` → `401 Unauthorized` (fail-closed, never falls back to guest).
2. **Habr Multi-Feed & Live RSS Check**:
   - Preview `habr.com/ru/hubs/python/top/daily/` → `200`, `external_id = "habr:hub:python"`, `canonical_url = "https://habr.com/ru/rss/hubs/python/articles/"`.
   - Preview `habr.com/en/company/yandex/blog/` → `200`, `external_id = "habr:company:yandex"`, `canonical_url = "https://habr.com/ru/rss/companies/yandex/articles/"`.
   - Preview `habr.com/ru/articles/123456/` → `422` with Russian standalone-article message (0 outbound requests).
   - Preview `habr.com/ru/hubs/nonexistent_hub_xyz_999/` → `422` with Russian not-found message.
3. **YouTube Channel Resolution & Rejection**:
   - Preview `youtube.com/@veritasium/videos` → `200`, `canonical_url = "https://www.youtube.com/channel/UC..."`, prefilled title; immediate `POST /api/users/{id}/sources` hits 24h Redis cache (`< 200 ms`, 0 extra upstream call).
   - Preview `https://youtu.be/dQw4w9WgXcQ` or `youtube.com/shorts/abc123` → `422` with Russian channel-only message (0 outbound requests).
4. **Duplicate & Disabled Re-enable Flow**:
   - Attach `@durov` (`201`), then attach `https://t.me/s/durov/42?single` → `409` `"Вы уже подписаны на этот источник"` (`code: "source_already_subscribed"`).
   - Disable it (`PATCH {enabled: false}`), then attach `t.me/durov` → `409` (`code: "source_already_exists_disabled"`, `existing_enabled: false`); click **"Включить источник"** in UI → `PATCH {enabled: true}` → `200` active.
5. **Guest Onboarding & Registration Migration**:
   - In guest mode, add `@durov`, `r/python`, `habr.com/ru/hubs/python/`, and `youtube.com/@veritasium` → register new account → verify all sources appear in Sources list cleanly with zero false conflicts.
