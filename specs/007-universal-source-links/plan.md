# Implementation Plan: Universal Source Links & Multi-Feed Support

**Branch**: `feat/007-universal-source-links` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/007-universal-source-links/spec.md`

## Summary

Unify source link parsing, canonicalization, deduplication, and Russian error reporting across all four supported platforms (Telegram, Habr, Reddit, YouTube) and all entry flows (onboarding, Add Source, Replace Broken Source, and guest mode + post-registration migration):

1. **SSRF-hardened outbound verifier (`backend/app/core/safe_http.py`, `backend/app/services/source_verification.py`)**: Immediately resolve YouTube `@handle`/`/c/`/`/user/` URLs to canonical 24-char `UC...` channel IDs and live-verify Habr RSS endpoints using `httpx` + a custom `httpcore.NetworkBackend` that pins TCP connections to DNS-validated public IPs while preserving TLS SNI, certificate hostname verification, and `Host` headers (`SR-001`–`SR-005`, `SR-007`).
2. **Redis 24h cache, rate limiting & guest preview privacy (`backend/app/core/redis.py`, `backend/app/core/rate_limit.py`, `backend/app/core/client_ip.py`, `backend/app/core/auth.py`)**: Expose `POST /api/sources/preview` to pure unauthenticated guests under Constitution Principle III `v1.3.0` (`existing_source_id: null`, zero DB queries, fail-closed `401` on invalid/expired cookies or Bearer tokens), backed by 24-hour Redis caching of successful lookups, atomic Redis rate limiting with bounded in-memory fallback (`15/min` per user, `8/min` uncached + `30/min` total per guest IP), and trusted-proxy right-to-left IP extraction (`SR-006`).
3. **Habr 5-feed support & dedicated sync (`backend/app/services/source_parsing.py`, `backend/app/connectors/habr/client.py`, `backend/app/services/habr.py`, `backend/app/services/source_sync.py`)**: Support general feed, hubs, authors, company blogs, and flows normalized to `/ru/...` with distinct `external_id`s (`habr:articles`, `habr:hub:<slug>`, `habr:user:<login>`, `habr:company:<slug>`, `habr:flow:<slug>`) and dedicated RSS sync — requiring **zero Alembic migrations**.
4. **Unified duplicates & frontend flows (`backend/app/services/user_sources.py`, `backend/app/api/users.py`, `frontend/src/**`)**: Return structured `409 Conflict` for active and disabled duplicate subscriptions (`code`, `existing_source_id`, `existing_enabled`) with one-click re-enable in UI, silently deduplicate `409` during guest migration while retaining and explaining `422`/`429`/`503` failures, align `sourceUrl.ts`, switch guest onboarding/AddSourceSheet to live server `previewSource`, lock detected platform on preview, and show specific Russian error `detail` everywhere.

## Technical Context

**Language/Version**: Backend: Python 3.12 (`>=3.12,<3.13`); Frontend: TypeScript `~5.8.3` / React `^19.1.0` / Node.js + Vite `^6.2.6`
**Primary Dependencies**:
- Backend (zero new packages): `fastapi==0.142.2`, `pydantic==2.13.5`, `sqlalchemy==2.0.54`, `alembic==1.20.0`, `httpx==0.28.1`, `httpcore==1.0.9`, `redis==7.4.1`, `pyjwt`, `beautifulsoup4==4.15.0`, stdlib `ipaddress`/`socket`/`xml.etree.ElementTree` (Expat-hardened)
- Frontend (zero new packages): `react`, `react-router-dom`, `@reduxjs/toolkit`, `axios`, `tailwindcss` v4 + `shadcn/ui` (`new-york`)
**Storage**: PostgreSQL (existing `sources`, `user_sources`, `feed_items` — **no schema changes / no Alembic migration**), Redis DB 0 (24h lookup cache + rate-limit counters under isolated `upivo:src:*` / `upivo:rl:*` prefixes), browser `localStorage` (guest sandbox)
**Testing**: Backend: `uv run ruff check .`, `uv run alembic check`, `uv run pytest` (`pytest==9.1.1`); Frontend: `npm run lint`, `npm run typecheck` (`tsc --noEmit`), `npm run test` (`vitest run`)
**Target Platform**: Linux / macOS server (Docker Compose / Uvicorn) + responsive Web SPA (`390px` mobile-first & desktop browsers)
**Project Type**: Full-stack web application (`backend/` FastAPI + `frontend/` React SPA)
**Performance Goals**:
- Local syntactic validation & Redis-cached checks (`preview -> attach`): `< 200 ms` (`SC-007`)
- Uncached outbound YouTube resolution / Habr RSS verification: hard wall-clock deadline `<= 10 s` (`SR-005`, `SC-007`)
**Constraints**:
- Strict SSRF boundaries (`SR-001`–`SR-007`): exact host allowlists, `https://` port 443 only, no userinfo, DNS-pinned public IP connect (mitigating DNS rebinding), manual redirects (`<= 5` hops), `trust_env=False`, streaming body cap `<= 2 MB`, XML DTD/entity forbidden, zero internal leakage
- Rate limits (`SR-006`): `15` uncached checks/min per authenticated user; `8` uncached checks/min + `30` total preview requests/min per guest IP; `24h` Redis cache of successful checks
- No open DB write transactions across outbound HTTP calls
- Russian user-facing copy and error messages; English Spec Kit artifacts
**Scale/Scope**: 4 platforms (Telegram, Habr with 5 feed kinds, Reddit, YouTube channels only); 3 API endpoints updated (`POST /api/sources/preview`, `POST /api/users/{user_id}/sources`, `PATCH /api/users/{user_id}/sources/{source_id}`); 1 sync pipeline updated (Habr multi-feed); 3 primary frontend entry surfaces (`OnboardingSourcesPage`, `AddSourceSheet`, `guestMigration` + `RegisterPage`).

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-checked after Phase 1 design.*

| Principle | Pre-Research Gate | Post-Design Gate | Justification / Compliance Evidence |
|---|---|---|---|
| **I. Shared Data Model & Layer Boundaries** | PASS | PASS | All 4 platforms and all 5 Habr feed varieties deduplicate in shared `sources` and link via `user_sources`. Read-facing endpoints (`/api/feed`, `/api/digests`, `/api/favorites`) are untouched. Outbound HTTP checks execute outside open DB write transactions. |
| **II. Provider-Neutral Connectors & AI Adapters** | PASS | PASS | Platform parsing stays in connectors (`telegram/client.py`, `youtube/urls.py`, `habr/client.py`) and shared source parsing/verification services. No AI adapter changes. |
| **III. Security, Auth & Secret Hygiene (`v1.3.0`)** | PASS | PASS | `POST /api/sources/preview` uses the narrow ratified `v1.3.0` public exception: pure guests get `existing_source_id: null` with zero DB queries, strict per-IP rate limits (`8/min` uncached, `30/min` total), 24h Redis cache, and full `SR-001`–`SR-007` SSRF defenses. Present-but-invalid/expired `upivo_session` cookies or `Authorization` headers fail closed with `401`. User-scoped routes keep `require_same_user`. Zero secrets/IPs/internals in errors. |
| **IV. Migration-Driven Schema Evolution** | PASS | PASS | Verified existing `sources` (`external_id VARCHAR(512)`, `uq_sources_habr_external_id`, `ck_sources_youtube_habr_external_id_required`), `feed_items` (`uq_feed_items_source_external`), and `user_sources` (`UNIQUE(user_id, source_id)`, `enabled`, `display_name`) require **no Alembic migration**. Verified via `uv run alembic check`. |
| **V. Verifiable Quality & Honest Failures** | PASS | PASS | Plan locks critical SSRF, auth fail-closed, rate-limit, and privacy invariants with negative tests before implementation, and covers full backend (`ruff`, `alembic check`, `pytest`) and frontend (`lint`, `typecheck`, `vitest`) suites. |
| **VI. Spec-First Simplicity (YAGNI)** | PASS | PASS | Zero new Python or npm dependencies introduced; reuses installed `httpx`, `httpcore`, `redis`, stdlib Expat XML hardening, and existing React/Redux/axios stack inside documented module boundaries. |

**Result**: All gates **PASS** with zero violations.

## Project Structure

### Documentation (this feature)

```text
specs/007-universal-source-links/
├── plan.md                  # This file
├── research.md              # Phase 0 architecture & security decisions
├── data-model.md            # Phase 1 canonical identity matrix, Redis model & state transitions
├── quickstart.md            # Phase 1 end-to-end validation guide
├── contracts/
│   └── sources-api.md       # Phase 1 HTTP API, Russian error catalog & frontend UI contracts
└── tasks.md                 # Phase 2 output (/speckit-tasks — not created in this stage)
```

### Source Code (repository root)

```text
backend/
├── app/
│   ├── core/
│   │   ├── config.py                     # Modify: add SSRF/cache/rate-limit & TRUSTED_PROXY_CIDRS settings
│   │   ├── auth.py                       # Modify: add fail-closed get_optional_current_user_id
│   │   ├── client_ip.py                  # New: trusted-proxy right-to-left client IP extractor
│   │   ├── redis.py                      # New: lazy Redis client singleton + test override hook
│   │   ├── rate_limit.py                 # New: Redis Lua fixed-window limiter + bounded in-memory fallback
│   │   └── safe_http.py                  # New: SSRF-hardened httpx transport (PinnedPublicIPNetworkBackend), manual redirects, 2MB/10s streaming, safe XML parser
│   ├── connectors/
│   │   ├── telegram/client.py            # Modify: post-link stripping, /c/<id>/<post>, reserved paths denylist, allow_bare_username flag
│   │   ├── youtube/urls.py               # Modify: strict scheme/port/userinfo, /posts tab, reject /live/<id> & extra tails, allowlisted RSS check
│   │   └── habr/client.py                # Modify: add fetch_rss_feed(rss_url, limit=...) using safe XML parser
│   ├── services/
│   │   ├── source_parsing.py             # New: unified syntactic parser & canonicalizer for Telegram, Habr (5 kinds), Reddit, YouTube
│   │   ├── source_verification.py        # New: Redis 24h cache + rate limit + SSRF-hardened YouTube resolver & Habr RSS verifier
│   │   ├── user_sources.py               # Modify: wire unified parsing/verification outside DB write tx, 409 structured duplicates, guest preview isolation
│   │   ├── habr.py                       # Modify: support sync_publications(..., source_id=..., rss_url=...)
│   │   └── source_sync.py                # Modify: dispatch all 5 canonical Habr RSS URLs to HabrService
│   └── api/
│       └── users.py                      # Modify: public+fail-closed optional auth on POST /sources/preview, structured 409/429/503 responses
└── tests/
    ├── test_safe_http_ssrf.py            # New (CRITICAL): SSRF, DNS rebinding, redirects, proxy isolation, 2MB/10s caps, XML DTD/entity negative tests
    ├── test_source_parsing.py            # New: exhaustive matrix for all 4 platforms, 5 Habr feeds, Telegram /c/ & -100, Reddit shares/posts, YouTube tabs/rejections
    ├── test_source_verification.py       # New: Redis 24h cache hits/misses, user & guest IP rate limits, Redis-down fallback, trusted-proxy IP extraction, error hygiene
    ├── test_sources_preview_auth.py      # New (CRITICAL): guest preview privacy (existing_source_id=null, 0 DB queries), fail-closed 401 on invalid cookie/Bearer, 409 active/disabled duplicates
    ├── test_habr_multifeed_sync.py       # New: HabrClient.fetch_rss_feed + HabrService + source_sync across all 5 Habr feed kinds
    ├── test_topics_sources_api.py        # Modify: update duplicate attach expectation (200 -> 409) & verify cross-user shared attach (201)
    ├── test_005_backend_gaps.py          # Modify: align preview/attach/replace assertions with new Russian messages & 409 behavior
    ├── test_source_sync.py               # Modify: add multi-feed Habr sync assertions
    └── test_youtube_connector.py         # Modify: cover new URL edge cases (/posts, /live/<id>, userinfo/port)

frontend/
├── src/
│   ├── api/
│   │   └── client.ts                     # Modify: parse code, existing_source_id, existing_enabled on ApiError
│   ├── types/
│   │   └── api.ts                        # Modify: add SourceActionError / structured duplicate types if shared
│   ├── utils/
│   │   └── sourceUrl.ts                  # Modify: full 1:1 alignment with backend 4-platform parser + canonicalSourceKey + Russian errors
│   ├── store/
│   │   └── sourcesSlice.ts               # Modify: return structured SourceActionError on addSourceThunk/updateSourceThunk rejection
│   ├── guest/
│   │   ├── guestSandboxHelpers.ts        # Modify: canonical dedup, disabled-source detection, update type on replace
│   │   └── guestMigration.ts             # Modify: silent 409 dedup, capture failedSourceDetails with Russian reasons on 422/429/503/500/0
│   └── pages/
│       ├── OnboardingSourcesPage/
│       │   └── OnboardingSourcesPage.tsx # Modify: live previewSource in guest+auth, show exact err.detail, type="text" inputMode="url", updated copy, disabled-source re-enable
│       ├── SourcesPage/
│       │   └── AddSourceSheet.tsx        # Modify: live previewSource in guest+auth, type="text" inputMode="url", read-only platform badge on preview, 409 active/disabled re-enable UI
│       └── RegisterPage/
│           └── RegisterPage.tsx          # Modify: surface Russian failedSourceDetails reasons when partial guest migration fails
└── src/**/__tests__/
    ├── utils/__tests__/sourceUrl.test.ts                          # New: 4-platform & 5-Habr-feed parser parity tests
    ├── pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx # Modify: test live guest previewSource, exact Russian errors, disabled re-enable
    ├── pages/SourcesPage/__tests__/SourcesFlows.test.tsx          # Modify: test platform lock, @username/r/name inputs, 409 active & disabled re-enable, guest AddSourceSheet
    └── guest/__tests__/guestSandbox.test.ts                       # Modify: test silent 409 dedup & 422/429/503 retention + Russian failure details
```

**Structure Decision**: Keep the existing two-root web application layout (`backend/` + `frontend/`) and place every new module inside established package boundaries (`app/core` for transport/Redis/rate-limiting/client-IP infrastructure, `app/services` for domain parsing and verification, `app/connectors` for platform adapters, `frontend/src/*` for UI/API/store/guest flows).

---

## Architecture & Component Design

### 1. Unified Parsing & Verification Pipeline (`backend/app/services/source_parsing.py`, `source_verification.py`)

Split syntactic parsing from networked verification so every entry point (`preview`, `attach`, `replace`, and `source_sync`) shares one source of truth:

- **`parse_source_input(raw_url: str, *, expected_platform: SourceType | None = None) -> ParsedSourceInput`** (pure function, zero I/O, zero DB):
  - Rejects empty, `> 4096` chars, control chars, backslashes, non-HTTP(S) schemes, userinfo, and non-standard ports.
  - Detects platform from shorthands (`@username` → Telegram, `-100<digits>` → Telegram, `r/<name>` / `/r/<name>` → Reddit) or allowlisted hosts (`t.me`/`telegram.me`, `habr.com`, `reddit.com` variants, `youtube.com` variants).
  - If `expected_platform` is provided (from `POST /api/users/{user_id}/sources`) and differs from detected platform → raises `InvalidSourceAttachError("Ссылка не соответствует выбранной платформе.")`.
  - Produces a typed `ParsedSourceInput` carrying `platform`, `canonical_url` (or `None` when YouTube needs lookup), `external_id` (or `None`), `default_name`, `verification_kind: Literal["none", "youtube_channel", "habr_rss"]`, and `lookup_url` / `cache_key`.
  - Detailed per-platform rules live in [`data-model.md`](./data-model.md).
- **`verify_and_resolve_source(parsed: ParsedSourceInput, *, actor: RateLimitActor) -> ResolvedSourceIdentity`**:
  - When `verification_kind == "none"` (Telegram, Reddit, direct YouTube `/channel/UC...` or `/feeds/videos.xml?channel_id=UC...`): returns immediately without touching Redis or the network (`< 1 ms`).
  - When `verification_kind in {"youtube_channel", "habr_rss"}`:
    1. **Cache lookup first**: query Redis (`upivo:src:yt:v1:*` or `upivo:src:habr:v1:*`). On hit → return immediately without incrementing rate-limit quota (`< 5 ms`).
    2. **Rate limit check on cache miss**: consume 1 unit from `user:<user_id>` (`15/60s`) or `ip:<client_ip>` (`8/60s`). On limit exceeded → raise `SourceRateLimitError(retry_after_seconds)` → HTTP `429` + `Retry-After`.
    3. **SSRF-hardened outbound fetch** (`backend/app/core/safe_http.py`):
       - **YouTube**: GET `lookup_url` against `YOUTUBE_HOSTS` with `Cookie: SOCS=CAI`, early-abort streaming as soon as `UC...` ID + title are extracted (`<= 2 MB`, `<= 10 s`). Extract channel ID (`extract_channel_id`) and HTML-unescaped title (`og:title` / `meta[name=title]` / `<title>` stripped of `" - YouTube"`). On `404`/`410` or missing `UC...` → `422`; on timeout/5xx/blocked redirect/body>2MB → `503`.
       - **Habr RSS**: GET `canonical_url` against `HABR_HOSTS` (`<= 2 MB`, `<= 10 s`). Verify HTTP `200`, non-HTML `Content-Type`, and safe Expat-hardened XML parse confirming `<rss><channel>` root. Extract clean `<channel><title>` (optional display hint for non-general feeds). On `404`/`410`/HTML/invalid XML → `422`; on timeout/5xx/blocked redirect/body>2MB → `503`.
    4. **Cache write**: store successful JSON result in Redis with `TTL = 86400s` (Redis write errors are logged and swallowed so availability is preserved).

### 2. SSRF-Hardened Transport (`backend/app/core/safe_http.py`)

Design highlights (full rationale in [`research.md`](./research.md#1-ssrf-hardened-outbound-http--dns-rebinding-protection-sr-001sr-005)):
- `validate_outbound_url(url: str, allowed_hosts: frozenset[str]) -> str`: enforces `https`, implicit or `:443` port, zero userinfo, zero backslashes, exact lowercase hostname match against `allowed_hosts`.
- `is_public_ip(raw_ip: str) -> bool`: parses IPv4/IPv6, unwraps `ipv4_mapped`, `sixtofour`, `teredo`, RFC 6052 NAT64 (`64:ff9b::/96`, `64:ff9b:1::/48`), and IPv4-translated (`::ffff:0:0/96`), and requires `is_global` and none of `is_private`, `is_loopback`, `is_link_local`, `is_multicast`, `is_reserved`, `is_unspecified`.
- `PinnedPublicIPNetworkBackend(httpcore.NetworkBackend)`:
  - Wraps `httpcore.SyncBackend` (and accepts injectable `dns_resolver` + `inner_backend` for zero-network unit/security tests).
  - Resolves all addresses for `(host, 443)`, fails closed if **any** resolved IP fails `is_public_ip`, then connects TCP directly to validated IPs while `httpcore` keeps the original `Origin.host` for `Host` header, TLS SNI, and cert hostname validation.
  - Refuses `connect_unix_socket` unconditionally.
- `SafeHTTPTransport(httpx.HTTPTransport)`: wires `httpcore.ConnectionPool(ssl_context=..., network_backend=PinnedPublicIPNetworkBackend(...))` with `trust_env=False`.
- `safe_fetch_bounded(...)`: runs manual redirect loop (`follow_redirects=False`, max 5 hops, full re-validation per hop), enforces shared monotonic deadline (`<= 10.0s`) and streaming byte cap (`<= 2 MB`, checking `Content-Length` upfront and every 16 KB chunk), supports early-stop predicate for YouTube HTML, and maps all low-level transport/SSRF/DNS/timeout exceptions into sanitized domain exceptions (`SR-007`).
- `parse_safe_xml(payload: bytes) -> ET.Element`: parses via `ET.XMLParser` whose underlying Expat parser raises `InvalidRssPayloadError` on any `StartDoctypeDeclHandler`, `EntityDeclHandler`, `UnparsedEntityDeclHandler`, or `ExternalEntityRefHandler` event.

### 3. Auth, Rate Limiting & Transaction Boundaries (`backend/app/core/auth.py`, `api/users.py`, `services/user_sources.py`)

- `POST /api/sources/preview`:
  - Uses `current_user_id: Annotated[int | None, Depends(get_optional_current_user_id)]`.
  - If `current_user_id is None` (pure guest):
    - Enforce coarse guest endpoint rate limit (`30/60s` per `client_ip` via `extract_client_ip(request, trusted_proxies)`).
    - Run `parse_source_input` + `verify_and_resolve_source(actor=GuestIP(client_ip))`.
    - Return `SourcePreviewResponse(..., existing_source_id=None)` **without querying PostgreSQL**.
  - If `current_user_id is not None` (authenticated):
    - Run `parse_source_input` + `verify_and_resolve_source(actor=AuthUser(current_user_id))` **before** querying `sources` (`_find_source`), keeping DB sessions idle during outbound HTTP.
- `POST /api/users/{user_id}/sources` & `PATCH /api/users/{user_id}/sources/{source_id}`:
  - End any read transaction (`session.rollback()`) before executing outbound `verify_and_resolve_source`, then perform `Source` upsert and `UserSource` link check/creation in a short atomic transaction.
  - On existing `UserSource(user_id, target_source.id)` (including race-condition `IntegrityError` fallback), raise `DuplicateSourceLinkError` carrying `existing_source_id` and `existing_enabled` → API returns structured `409 Conflict` JSON (`contracts/sources-api.md`).

### 4. Habr Multi-Feed Sync (`backend/app/connectors/habr/client.py`, `services/habr.py`, `services/source_sync.py`)

- `HabrClient.fetch_rss_feed(rss_url: str, *, limit: int | None = None)`: validates `rss_url` via `is_supported_habr_rss_url`, fetches with `?with_hubs=true&with_tags=true` (and `&limit=min(limit, 100)` when provided), parses with `parse_safe_xml`, extracts `articleIds` & `articleRefs` (matching `/articles/<id>/`, `/companies/<slug>/articles/<id>/`, and `/post/<id>/`).
- `HabrService.sync_publications(..., source_id: int | None = None, rss_url: str | None = None)`: when `source_id` + `rss_url` are given, skips the legacy `habr:articles` upsert and `/kek/v2/articles` request, fetching directly from `rss_url` via `fetch_rss_feed` and storing `FeedItem`s under `source_id`.
- `source_sync.py`: replaces `if url != HabrClient.RSS_URL` with `if not is_supported_habr_rss_url(url)` and passes `source_id=source_id, rss_url=url` to `HabrService(session).sync_publications(...)`.

### 5. Frontend Alignment & UI Flows (`frontend/src/**`)

- **`sourceUrl.ts`**: mirrors every rule in [`data-model.md`](./data-model.md) (4 platforms, 5 Habr feeds, Telegram `@username`/`t.me/s/...`/`/c/<digits>`/`-100<digits>`, Reddit 7 hosts + `r/` + `/comments/` + `/s/`, YouTube channel tabs + strict rejections) and exports `canonicalSourceKey` for consistent guest deduplication.
- **`OnboardingSourcesPage.tsx` & `AddSourceSheet.tsx`**:
  - Switch URL inputs to `type="text" inputMode="url" autoComplete="off" autoCapitalize="none" spellCheck={false}` (`FR-002`).
  - Run instant local pre-validation (`parseLocalSourceUrl`) to reject clearly invalid URLs locally (`< 5 ms`, zero network), then call server `previewSource` in **both guest and authenticated modes** (`FR-020`).
  - Surface exact Russian `err.detail` everywhere (removing onboarding's generic `422` override, `FR-003`).
  - Lock detected platform as read-only on `AddSourceSheet`'s `'preview'` step (`FR-004`).
  - Render inline **"Включить источник"** / **"Включить снова"** action on disabled-duplicate `409` (`existingEnabled === false`) and matching disabled guest source (`FR-005`).
- **`guestMigration.ts` & `RegisterPage.tsx`**: silently deduplicate `409` (active & disabled); retain `422`/`429`/`503`/`500`/network items in `remainingSources` with Russian per-source reasons surfaced to the user while continuing to migrate all remaining valid sources (`FR-021`).

---

## Testing & Critical Security Verification Strategy

Per project critical-risk policy, **security & access-control invariants MUST be locked with failing/explicit negative tests FIRST before implementing production logic**:

### Tier 1 — Critical Security & Access-Control Negative Tests (Lock First)
1. **SSRF & DNS Rebinding (`backend/tests/test_safe_http_ssrf.py`)**:
   - Disallowed host, subdomain (`evil.youtube.com`), trailing dot (`youtube.com.`), punycode lookalike, IP literal (`https://142.250.74.78/@x`), non-HTTPS (`http://`, `file://`, `ftp://`, `javascript:`), embedded credentials (`https://youtube.com@evil.example/@x`), non-standard port (`:8443`), backslash (`https://youtube.com\@evil.example/`).
   - DNS resolver returning loopback (`127.0.0.1`, `::1`), RFC 1918 (`10.0.0.1`, `172.16.0.5`, `192.168.1.1`), cloud metadata / link-local (`169.254.169.254`, `fe80::1`), CGNAT (`100.64.0.1`), unspecified (`0.0.0.0`, `::`), multicast, IPv4-mapped IPv6 (`::ffff:127.0.0.1`, `::ffff:169.254.169.254`), NAT64 (`64:ff9b::127.0.0.1`), and **mixed public + private DNS answer** → all blocked with zero socket `connect_tcp` calls to disallowed IPs.
   - Verify `PinnedPublicIPNetworkBackend` passes validated IP to inner TCP connect while preserving original hostname for TLS SNI / `Host` header, and blocks `connect_unix_socket`.
   - Redirect chains: hop to disallowed host (`consent.youtube.com`, `evil.example`), hop resolving to private IP, hop to `http://`, and redirect chain exceeding 5 hops → all fail closed (`503` safe Russian error, zero leak of target host/IP).
   - Proxy isolation: setting `HTTPS_PROXY`/`HTTP_PROXY` env vars does not redirect `SafeHTTPTransport` (`trust_env=False`).
   - Bounded memory & time: `Content-Length > 2 MB`, streaming body exceeding `2 MB` without `Content-Length`, and stalled/slow stream exceeding `10 s` deadline → abort cleanly with safe Russian `503`.
   - XML safety: Habr RSS response containing `<!DOCTYPE foo [<!ENTITY xxe ...>]>` or `200 text/html` → rejected cleanly with `422`, zero entity expansion.
2. **Auth Fail-Closed & Guest Privacy (`backend/tests/test_sources_preview_auth.py`)**:
   - `POST /api/sources/preview` with invalid/expired/empty `upivo_session` cookie (even alongside a valid `Authorization: Bearer`) → `401 Unauthorized` (never downgrades to guest, never falls back to Bearer).
   - `POST /api/sources/preview` with invalid `Authorization: Bearer` (no cookie) → `401 Unauthorized`.
   - Pure guest `POST /api/sources/preview` (no cookie, no Authorization) for a source that **already exists** in PostgreSQL `sources` → returns `200` with `existing_source_id: null` and executes zero DB queries.
   - Spoofed `X-Forwarded-For` header ignored when `TRUSTED_PROXY_CIDRS` is empty; right-to-left parsing enforced when trusted proxy CIDR matches peer.

### Tier 2 — Functional, Caching, Rate-Limit & Sync Tests (Backend)
- `backend/tests/test_source_parsing.py`: exhaustive table-driven tests across all valid/invalid variants for Telegram (`@username`, `t.me/s/.../123`, `t.me/c/<id>/<post>`, `-100<id>`, invites, reserved paths, bare words), Habr (all 5 varieties, `/en/` → `/ru/`, `/publications/all/` → `/publications/articles/`, legacy `/hub/` & `/company/`, company articles, rejected standalone articles/news/comments), Reddit (7 hosts, `r/`, `/comments/`, `/s/`, tabs, rejected `redd.it`/`/u/`), YouTube (all 14 tabs incl. `/posts`, `/channel/UC...`, RSS, `@handle`/`/c/`/`/user/`, rejected `/watch`/`youtu.be`/`/shorts/<id>`/`/live/<id>`/`/playlist`).
- `backend/tests/test_source_verification.py`: Redis 24h cache hit skips outbound HTTP & preserves quota (`preview -> attach`); per-user `15/min` and guest IP `8/min` uncached + `30/min` total return `429` + `Retry-After`; Redis-down falls back to bounded in-memory limiter (still returns `429`); sanitized Russian error text (`SR-007`).
- `backend/tests/test_sources_preview_auth.py` + `test_topics_sources_api.py` + `test_005_backend_gaps.py`: `409` active duplicate (`source_already_subscribed`), `409` disabled duplicate (`source_already_exists_disabled` + `existing_source_id` + `existing_enabled: false`), cross-user attach to shared `Source` (`201`, 1 `Source` row), platform mismatch on `POST` (`422`), `PATCH` URL replacement with unified rules and `409` handling.
- `backend/tests/test_habr_multifeed_sync.py` + `test_source_sync.py`: syncing each of the 5 Habr feed kinds hits its own RSS URL and stores `FeedItem`s under its own `source_id` without colliding on overlapping article IDs.

### Tier 3 — Frontend Unit & Integration Tests
- `frontend/src/utils/__tests__/sourceUrl.test.ts`: parity matrix with backend rules + `canonicalSourceKey` deduplication.
- `frontend/src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx`: guest calls `previewSource`, specific Russian `detail` rendered on `422` (never overwritten with generic text), disabled duplicate offers re-enable, `type="text"` accepts `@username` and `r/python`.
- `frontend/src/pages/SourcesPage/__tests__/SourcesFlows.test.tsx`: preview step locks platform (no mismatch), `409` active & disabled re-enable flow via `PATCH`, guest `AddSourceSheet` calls `previewSource` and updates `type` on replace.
- `frontend/src/guest/__tests__/guestSandbox.test.ts`: `migrateGuestDataToAccount` silently deduplicates `409` (active & disabled), retains `422`/`429`/`503` sources in `remainingSources` with Russian `failedSourceDetails`, and continues migrating valid sources.

## Complexity Tracking

No Constitution violations — table intentionally empty.
