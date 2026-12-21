# Phase 0 Research: Universal Source Links & Multi-Feed Support

**Feature**: `007-universal-source-links` | **Date**: 2026-12-21

This document resolves every technical decision and architectural constraint identified before Phase 1 design.

---

## 1. SSRF-Hardened Outbound HTTP & DNS-Rebinding Protection (`SR-001`–`SR-005`)

- **Decision**: Implement a shared synchronous SSRF-hardened HTTP module (`backend/app/core/safe_http.py`) built on `httpx==0.28.1` + `httpcore==1.0.9` using a custom `httpcore.NetworkBackend` (`PinnedPublicIPNetworkBackend`) injected into `httpcore.ConnectionPool(network_backend=...)` inside a subclass of `httpx.HTTPTransport`, paired with `trust_env=False`, `follow_redirects=False`, manual redirect validation (max 5 hops), streaming body cap (2 MB), and wall-clock deadline (`<= 10.0s`).
- **Rationale**:
  - Verified against `httpcore 1.0.9` source (`httpcore/_backends/base.py`, `httpcore/_sync/connection.py`, `httpcore/_sync/connection_pool.py`) and `httpx 0.28.1` (`httpx/_transports/default.py`):
    - `httpx.HTTPTransport.__init__` does not accept `network_backend`, while `httpcore.ConnectionPool.__init__` accepts `network_backend=` as a public argument.
    - Inside `PinnedPublicIPNetworkBackend.connect_tcp(host, port, ...)`: re-check `host` against the platform allowlist and `port == 443`, resolve DNS via an injectable `getaddrinfo` resolver, validate **every** returned IP (rejecting the entire host if *any* IP is non-public — including loopback, RFC 1918 private, link-local / cloud metadata `169.254.0.0/16` & `fe80::/10`, CGNAT `100.64.0.0/10`, multicast, reserved, unspecified, documentation ranges, IPv4-mapped IPv6 `::ffff:0:0/96`, 6to4, Teredo, and NAT64 `64:ff9b::/96` / `64:ff9b:1::/48`), and open the TCP socket directly to a validated bare IP string (IPv4 or IPv6 without brackets).
    - Because `httpcore` keeps the original allowlisted hostname in `Origin(b"https", host, 443)`, it automatically sends `Host: <host>`, passes `server_hostname=<host>` to `ssl_context.wrap_socket(...)` (proper TLS SNI + certificate hostname verification), and preserves per-hostname connection pool isolation.
    - `connect_unix_socket(...)` fails closed unconditionally (`SSRFBlockedError`).
    - Because `post_source_preview`, `post_source`, and `patch_source` in `backend/app/api/users.py` are synchronous FastAPI routes using synchronous SQLAlchemy `Session`, a synchronous `httpx.Client` transport integrates cleanly without bridging event loops or blocking async workers.
  - **Proxy isolation (`SR-004`)**: `trust_env=False` ignores `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY`. An optional explicit setting `SOURCE_VERIFICATION_PROXY_URL` (empty by default) lets operators route verification through an explicit corporate/egress proxy when required, while still enforcing pre-request and per-redirect scheme/host/port/userinfo allowlist checks and size/deadline caps.
  - **YouTube consent handling**: Outbound YouTube channel requests include `Cookie: SOCS=CAI` alongside standard browser `User-Agent` and `Accept-Language: ru-RU,ru;q=0.9,en;q=0.8` to avoid datacenter redirects to `consent.youtube.com`. If YouTube still redirects outside `YOUTUBE_HOSTS`, manual redirect validation rejects it cleanly (fail-closed) and returns a safe Russian `503` message.
  - **Early streaming abort (`SR-005`)**: Responses are streamed in 16 KB chunks; `Content-Length > 2 MB` aborts before reading, and chunks abort immediately once accumulated bytes exceed 2 MB or `time.monotonic() > deadline`. For YouTube HTML, streaming stops early as soon as both a valid `UC...` channel ID and channel title are found (or EOF within 2 MB).
- **Alternatives considered**:
  - **URL rewriting to `https://<ip>/...` + `extensions={"sni_hostname": host}`**: Verified supported in `httpcore 1.0.9` (expects `str`, not `bytes`), but rejected because rewriting `Origin.host` to an IP collapses keep-alive pool keys across different hostnames sharing an IP, requires manual `Host` header + IPv6 bracket handling, and is error-prone on redirects.
  - **Pre-flight DNS check followed by normal `httpx.get(url)`**: Rejected due to TOCTOU DNS rebinding window between validation lookup and TCP connect.
  - **Third-party SSRF wrapper packages (`ssrfguard`, `advocate`)**: Rejected per Constitution Principle VI (YAGNI) — `advocate` targets `requests`/`urllib3` (unmaintained), and a focused ~180-line module on existing `httpx`/`httpcore` has zero extra dependency risk and deterministic unit testability.

---

## 2. Safe Untrusted RSS/XML Validation (`FR-012`, `SR-005`)

- **Decision**: Validate Habr RSS responses (`HTTP 200`, non-HTML `Content-Type`, non-empty body `<= 2 MB`) using stdlib `xml.etree.ElementTree.XMLParser` wrapped with Expat security handlers (`StartDoctypeDeclHandler`, `EntityDeclHandler`, `UnparsedEntityDeclHandler`, `ExternalEntityRefHandler` all raising `InvalidRssPayloadError`) and verify root `<rss>` containing a `<channel>` child. Reuse the same safe XML helper in `HabrClient` RSS parsing.
- **Rationale**:
  - Rejects any `<!DOCTYPE` or `<!ENTITY` declaration outright before Expat expands entities — the exact same defense mechanism implemented by `defusedxml.ElementTree`, completely independent of the host OS's system `libexpat` version.
  - Adds **zero** new Python dependencies (Constitution Principle VI), works offline in worktrees/CI without needing PyPI lockfile changes, and pairs cleanly with the 2 MB streaming body cap and 10 s wall-clock deadline.
  - Explicitly rejects HTML error/login/empty pages served with HTTP 200 (e.g., Habr's `/publications/all/` bug returning `200 text/html`), returning a clear Russian `422` message.
- **Alternatives considered**:
  - **Adding `defusedxml` to `pyproject.toml`**: Clean, battle-tested library, but unnecessary when the identical Expat handler hook requires ~20 lines of stdlib code and avoids adding a package last released in 2021. Can be swapped in trivially later if static scanners require the import.
  - **Using `feedparser.parse` for verification**: Rejected for validation because `feedparser` is permissive (`bozo` mode) and can silently accept malformed HTML/non-RSS payloads unless strictly guarded.

---

## 3. Redis Client, 24-Hour Caching & Rate-Limiting Degradation (`SR-006`)

- **Decision**:
  1. Introduce a shared lazy Redis client helper in `backend/app/core/redis.py` (reusing installed `redis==7.4.1` and `settings.redis_url`, short 1.0 s connect/read timeouts, test injection hook).
  2. Cache **successful** YouTube `@handle`/`/c/`/`/user/` -> `UC...` (+ title) resolutions and **successful** Habr RSS verifications (+ feed title) in Redis for **24 hours (`86400s`)** under isolated key prefixes (`upivo:src:yt:v1:*`, `upivo:src:habr:v1:*`) so they never collide with Celery broker keys in Redis DB 0.
  3. Perform **cache lookup BEFORE consuming rate-limit quota**: cached hits (such as `preview -> attach` or repeated popular feeds) and purely local validations (Telegram, Reddit, direct YouTube `UC...`/RSS, and syntactically rejected URLs) consume **zero** outbound verification quota and respond in `< 200 ms`.
  4. Enforce fixed-window rate limits atomically via a Redis Lua script (`INCR` + `EXPIRE` on first increment, returning `{count, ttl}`) with a **thread-safe bounded in-memory fallback** (`threading.Lock`, max 10,000 keys with LRU/expired eviction) whenever Redis is unavailable:
     - Authenticated user uncached outbound checks (`preview`, `attach`, `replace`): **15 / 60s** per `user_id` (`upivo:rl:src_verify:user:<user_id>`).
     - Unauthenticated guest uncached outbound checks (`POST /api/sources/preview`): **8 / 60s** per client IP (`upivo:rl:src_verify:ip:<ip>`).
     - Unauthenticated guest total requests (`POST /api/sources/preview`, including cached/syntactic requests to prevent flooding): **30 / 60s** per client IP (`upivo:rl:src_preview:ip:<ip>`).
     - Exceeded quotas return HTTP `429 Too Many Requests` with `Retry-After` header and JSON `{"detail": "...", "retry_after_seconds": N}` matching the existing `post_source_check` convention (`backend/app/api/users.py:L205-L212`).
- **Rationale**:
  - Atomic Lua script avoids race conditions between `INCR` and `EXPIRE` (which could otherwise leave immortal keys if a crash occurs between commands).
  - Bounded in-memory fallback ensures rate limiting is **never silently disabled** during a Redis outage or in local dev/unit tests without a Redis container, while keeping the app available without unbounded memory growth.
  - All thresholds and TTL are configurable via `Settings` for operations/testing without hardcoded magic numbers.
- **Alternatives considered**:
  - **Fail-open on Redis error (skip rate limiting)**: Rejected — creates an abuse bypass on the public guest preview endpoint during Redis outages.
  - **Hard fail-closed (`503`) on Redis error**: Rejected as default because local dev/unit tests without Redis would fail; an optional setting (`SOURCE_RATE_LIMIT_FAIL_CLOSED_ON_REDIS_ERROR`, default `False`) can be enabled in multi-replica production if desired.
  - **Adding `slowapi` / `limits` dependency**: Rejected per YAGNI — our rate limit must apply conditionally *only* on cache-miss outbound checks (except the coarse guest endpoint cap), which is much cleaner in service code than a coarse ASGI middleware.

---

## 4. Client IP Extraction & Trusted Proxy Handling (`SR-006`)

- **Decision**: Add `TRUSTED_PROXY_CIDRS: str = ""` to `Settings` (parsed once into `tuple[IPv4Network | IPv6Network, ...]`) and implement right-to-left `X-Forwarded-For` extraction in `backend/app/core/client_ip.py`.
- **Rationale**:
  - When `TRUSTED_PROXY_CIDRS` is empty (default) or `request.client.host` is not within a trusted CIDR, `X-Forwarded-For` and `X-Real-IP` headers are **completely ignored**, and `request.client.host` is used directly. This prevents trivial header-spoofing bypasses of guest per-IP rate limits.
  - When deployed behind nginx/Caddy/load balancer with `TRUSTED_PROXY_CIDRS` configured, parsing `X-Forwarded-For` right-to-left selects the first hop outside the trusted proxy set, preventing client-injected leftmost spoofed IPs from poisoning the quota key.
- **Alternatives considered**:
  - **Blindly reading `X-Forwarded-For` first entry**: Rejected — trivially spoofed by any attacker.
  - **Enabling Uvicorn `--proxy-headers` with `*`**: Rejected — trusts headers from arbitrary peers.

---

## 5. Auth vs. Guest Handling on `POST /api/sources/preview` (Constitution Principle III)

- **Decision**: Add `get_optional_current_user_id` in `backend/app/core/auth.py` with **strict fail-closed semantics for presented credentials**:
  - Neither `upivo_session` cookie nor `Authorization` header present → return `None` (pure guest).
  - `upivo_session` cookie present (even if empty/expired/invalid) → validate JWT + DB user; if invalid → **raise HTTP `401`** (never downgrade to guest, never fall back to `Authorization: Bearer`).
  - No `upivo_session` cookie, `Authorization` header present → validate Bearer JWT + DB user; if invalid → **raise HTTP `401`**.
  - Valid credential → return `user.id`.
- **Rationale**:
  - Complies verbatim with Constitution Principle III `v1.3.0` (cookie-first fail-closed `401`, narrow public exception for `POST /api/sources/preview`).
  - When `current_user_id is None` (guest), `preview_source` skips all PostgreSQL queries and always returns `existing_source_id=None`, guaranteeing zero catalog or user state leakage.
  - On the frontend, an expired authenticated session still receives `401` on `previewSource` and triggers `onUnauthorized()` cleanly instead of silently behaving like a guest.
- **Alternatives considered**:
  - **Silently treating invalid cookies as guests**: Rejected — directly violates Constitution Principle III and hides expired sessions on the frontend.

---

## 6. Database Schema & Habr Multi-Feed Sync (`FR-010`–`FR-014`)

- **Decision**:
  - **No Alembic migration is required.** Verified against `backend/app/models/source.py`, `backend/app/models/feed_item.py`, and migrations `0005_source_uniqueness.py` / `0018_frontend_mvp_gaps.py`:
    - `sources.external_id` is `String(512)` (max Habr external ID is `<= 141` chars).
    - `ck_sources_youtube_habr_external_id_required` requires `external_id IS NOT NULL` for `habr` (satisfied by all 5 feed keys).
    - `uq_sources_habr_external_id` is a partial unique index on `(external_id) WHERE type = 'habr'` (supports unlimited distinct Habr feed keys alongside legacy `habr:articles`).
    - `feed_items` enforces `UniqueConstraint("source_id", "external_id", name="uq_feed_items_source_external")`, so the same Habr article appearing in both `habr:articles` and `habr:hub:python` stores cleanly under each `source_id` without conflict.
    - `user_sources` already has `UNIQUE (user_id, source_id)`, `enabled`, and `display_name VARCHAR(255)`.
  - **Habr sync architecture**:
    - Add `HabrClient.fetch_rss_feed(rss_url: str, *, limit: int | None = None) -> dict[str, Any]` fetching the specific canonical RSS URL with `?with_hubs=true&with_tags=true` (and `&limit=N` capped at 100 when provided) and parsing via the shared safe XML helper. Keep `get_articles_page` working for backwards compatibility (`POST /api/habr/sync` and existing unit tests).
    - Extend `HabrService.sync_publications(..., source_id: int | None = None, rss_url: str | None = None)`: when `source_id` and `rss_url` are provided (used by `source_sync.py`), fetch directly from `rss_url` via `fetch_rss_feed` and persist `FeedItem`s against that `source_id` without overwriting `habr:articles` or making a doomed `/kek/v2/articles` request.
    - Update `source_sync.py` to accept any canonical Habr RSS URL matching the 5 feed varieties (`is_supported_habr_rss_url(url)`) instead of rejecting everything except `HabrClient.RSS_URL`.
- **Rationale**: Cleanly solves `FR-014` with zero schema changes, zero disruption to existing `habr:articles` subscriptions, and direct RSS sync that avoids Habr's deprecated `/kek/v2/articles` 400 response.

---

## 7. Duplicate Subscriptions (`409 Conflict`) & Transaction Hygiene (`FR-005`, `FR-021`)

- **Decision**:
  - Unify duplicate handling across `POST /api/users/{user_id}/sources` and `PATCH /api/users/{user_id}/sources/{source_id}`: if `user_sources(user_id, target_source.id)` already exists, raise `DuplicateSourceLinkError` returning **`409 Conflict`** with structured JSON:
    - Active (`enabled=True`): `{"detail": "Вы уже подписаны на этот источник", "code": "source_already_subscribed", "existing_source_id": <id>, "existing_enabled": true}`
    - Disabled (`enabled=False`): `{"detail": "Этот источник уже добавлен, но отключён. Включите его повторно.", "code": "source_already_exists_disabled", "existing_source_id": <id>, "existing_enabled": false}`
  - Ensure all outbound network calls (YouTube resolution, Habr RSS verification) execute **outside open DB write transactions** (ending any implicit read transaction before HTTP I/O, then performing DB upsert/link in a short transaction after resolution completes).
  - On the frontend:
    - `OnboardingSourcesPage` and `AddSourceSheet` read `existingEnabled === false` + `existingSourceId` from `ApiError` to offer a one-click **"Включить источник"** button (`PATCH /api/users/{user_id}/sources/{existing_source_id}` with `{ enabled: true }`).
    - `guestMigration.ts` silently deduplicates `409` (both active and disabled) while preserving `422`/`429`/`503`/`500`/network failures in `remainingSources` with per-source Russian error reasons surfaced on `RegisterPage`.
- **Rationale**: Eliminates fragile regex matching on Russian strings, satisfies `FR-005` & `FR-021`, and respects Constitution Principle I/II transaction boundaries. Note: existing backend tests asserting `200` on duplicate `POST /api/users/{user_id}/sources` will be updated to expect `409` per clarified requirement `Q5`.
