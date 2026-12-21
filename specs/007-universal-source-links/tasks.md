---
description: "Dependency-ordered, security-first implementation tasks for 007-universal-source-links"
---

# Tasks: Universal Source Links & Multi-Feed Support

**Input**: Design documents from `/specs/007-universal-source-links/` (`plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/sources-api.md`, `quickstart.md`) and `docs/adr/0001-public-rate-limited-source-preview.md`

**Prerequisites**: Approved `plan.md` and `ADR-0001`; no Alembic migration required (existing `sources`, `user_sources`, `feed_items` constraints cover all requirements).

**Security-First Policy**: Critical negative tests for SSRF/DNS-rebinding (`T003`), fail-closed `401` / guest preview privacy / `X-Forwarded-For` anti-spoofing (`T004`), and Redis caching + rate-limiting (`T005`) MUST be written and confirmed failing BEFORE implementing the corresponding security-sensitive production modules (`T006`–`T011`, `T024`–`T025`).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (strictly non-overlapping files, no dependency on incomplete tasks)
- **[Story]**: User story label (`US1`–`US5`) — omitted in Setup, Foundational, and Polish phases
- All file paths are relative to repository root (`backend/...`, `frontend/...`)

---

## Phase 1: Setup (Shared Configuration & Error Contracts)

**Purpose**: Establish shared backend settings and frontend error-payload contracts so backend and frontend tracks share exact schemas without file contention.

- [ ] T001 [P] Add SSRF/verification settings (`source_verify_timeout_seconds`, `source_verify_max_bytes`, `source_verify_max_redirects`, `source_verify_cache_ttl_seconds`, `source_verify_user_rate_limit_per_min`, `source_verify_guest_ip_rate_limit_per_min`, `source_preview_guest_ip_rate_limit_per_min`, `source_verification_proxy_url`, `trusted_proxy_cidrs`) with parsed CIDR helper in `backend/app/core/config.py`
- [ ] T002 [P] Extend `ApiError` and shared error types to extract structured conflict fields (`code`, `existing_source_id`, `existing_enabled`) from JSON error responses per `contracts/sources-api.md` in `frontend/src/types/api.ts` and `frontend/src/api/client.ts`

**Checkpoint**: Shared settings and HTTP error contract types are in place.

---

## Phase 2: Foundational — Security-First Core Infrastructure (Blocking Prerequisites)

**Purpose**: Lock critical SSRF, DNS-rebinding, fail-closed auth, guest privacy, caching, and rate-limiting invariants with negative tests FIRST, then implement the core infrastructure modules blocking all user stories.

**⚠️ CRITICAL**: Write `T003`–`T005` first and confirm they fail before implementing `T006`–`T011`.

### Critical Security & Infrastructure Tests (Write First) ⚠️

- [ ] T003 [P] Write critical SSRF, DNS-rebinding (`PinnedPublicIPNetworkBackend` public-IP pinning + `connect_unix_socket` block), manual redirect (`<= 5` hops, disallowed host/private IP/`http://`), proxy isolation (`trust_env=False`), `2 MB` streaming / `10 s` deadline, and Expat XML DTD/entity + `200 text/html` negative tests in `backend/tests/test_safe_http_ssrf.py`
- [ ] T004 [P] Write critical fail-closed `401` tests (invalid/expired/empty `upivo_session` cookie even with valid Bearer, invalid Bearer without cookie), pure guest preview privacy tests (`existing_source_id: null` with 0 DB queries when matching row exists in `sources`), and `X-Forwarded-For` anti-spoofing vs. trusted-proxy right-to-left IP extraction tests in `backend/tests/test_sources_preview_auth.py`
- [ ] T005 [P] Write Redis 24h lookup caching tests (`preview -> attach` cache hit skips outbound HTTP and consumes 0 quota), rate-limit tests (`15/min` auth user, `8/min` guest uncached IP, `30/min` guest total IP returning `429` + `Retry-After`), Redis-down bounded in-memory fallback tests, and error-hygiene (`SR-007`) tests in `backend/tests/test_source_verification.py`

### Core Infrastructure Implementation

- [ ] T006 [P] Implement trusted-proxy right-to-left client IP extraction (`extract_client_ip`, ignoring `X-Forwarded-For`/`X-Real-IP` unless peer is in `TRUSTED_PROXY_CIDRS`) in `backend/app/core/client_ip.py` (depends on T001)
- [ ] T007 [P] Implement lazy Redis client singleton with short socket timeouts (`1.0s`) and test injection/override hook in `backend/app/core/redis.py` (depends on T001)
- [ ] T008 [P] Implement fail-closed `get_optional_current_user_id` (cookie-first fail-closed `401` without fallback to Bearer or guest; invalid Bearer -> `401`; absent credentials -> `None`) per `ADR-0001` in `backend/app/core/auth.py`
- [ ] T009 Implement atomic Redis Lua fixed-window rate limiter (`INCR` + `EXPIRE`) with thread-safe bounded in-memory fallback (`max 10,000 keys`) in `backend/app/core/rate_limit.py` (depends on T001, T007)
- [ ] T010 Implement SSRF-hardened `validate_outbound_url`, `is_public_ip` (blocking loopback, RFC 1918, link-local/metadata, CGNAT, unspecified, multicast, reserved, IPv4-mapped IPv6, 6to4, Teredo, NAT64), `PinnedPublicIPNetworkBackend(httpcore.NetworkBackend)`, `SafeHTTPTransport(httpx.HTTPTransport, trust_env=False)`, `safe_fetch_bounded` (`<= 5` manual redirects, `<= 2 MB` streaming, `<= 10 s` monotonic deadline), and Expat-hardened `parse_safe_xml` in `backend/app/core/safe_http.py` (depends on T001; satisfies T003)
- [ ] T011 Implement `verify_and_resolve_source` wiring cache-first 24h Redis lookups (`upivo:src:yt:v1:*`, `upivo:src:habr:v1:*` per `data-model.md` §3), rate-limit enforcement on cache miss, YouTube `@handle`/`/c/`/`/user/` resolution (`Cookie: SOCS=CAI`, streaming early abort, channel title extraction), and live Habr RSS XML verification with sanitized Russian errors (`contracts/sources-api.md` §4) in `backend/app/services/source_verification.py` (depends on T007, T009, T010; satisfies T005)

**Checkpoint**: Security foundation (`T003`, `T005`) green; SSRF transport, Redis cache/limiter, client IP extractor, and fail-closed optional auth ready.

---

## Phase 3: User Story 1 — Paste Any Public Source Link or Telegram `@username` Everywhere (Priority: P1) 🎯 MVP

**Goal**: Deliver one unified syntactic parsing, validation, and canonicalization engine across all four platforms (Telegram `@username`/post links/`/c/<digits>`/`-100<digits>`, Reddit `r/<name>`/7 hosts/posts/shares, Habr 5 feed kinds, YouTube channels) with 1:1 backend/frontend parity and specific Russian errors (`FR-001`, `FR-002`, `FR-006`–`FR-009`, `FR-015`–`FR-016`).

**Independent Test**: Run `backend/tests/test_source_parsing.py` and `frontend/src/utils/__tests__/sourceUrl.test.ts` verifying 100% of documented valid variants canonicalize identically and 100% of invalid variants return specific Russian reasons with zero outbound calls.

### Tests for User Story 1 ⚠️

- [ ] T012 [P] [US1] Write exhaustive table-driven syntactic parsing and canonicalization tests across Telegram, Reddit, Habr (all 5 feed kinds + locale normalization + rejections), YouTube (channels, 14 tabs, rejections), and malformed/overlong/control-char inputs in `backend/tests/test_source_parsing.py`
- [ ] T013 [P] [US1] Write frontend parser parity and `canonicalSourceKey` deduplication tests covering all 4 platforms, shorthands, and Russian error messages in `frontend/src/utils/__tests__/sourceUrl.test.ts`

### Implementation for User Story 1

- [ ] T014 [P] [US1] Update `normalize_channel_source` in `backend/app/connectors/telegram/client.py` to strip numeric `/<post_id>` on `/<username>`, `/s/<username>`, and `/c/<digits>`, reject invite links (`/+`, `/joinchat/`) and reserved service paths (`data-model.md` §2.1), enforce 5–32 char username rule, and add `allow_bare_username: bool = True` for backwards compatibility with internal callers
- [ ] T015 [P] [US1] Update `parse_channel_url` and `extract_channel_id` in `backend/app/connectors/youtube/urls.py` to reject userinfo, non-standard ports, non-HTTP(S) schemes, `/live/<id>`, `/shorts/<id>`, and unexpected extra path segments, add `/posts` to `CHANNEL_TABS`, and validate `/feeds/videos.xml?channel_id=UC...` strictly on `YOUTUBE_HOSTS` (`data-model.md` §2.4)
- [ ] T016 [US1] Implement `parse_source_input` and `is_supported_habr_rss_url` in `backend/app/services/source_parsing.py` enforcing canonical rules and field constraints for `Source.type`, `Source.canonical_url`, `Source.external_id`, `Source.name` (`data-model.md` §1–§2) and `SourcePreviewRequest.url` / `SourceAttachRequest.type` platform-match validation (`contracts/sources-api.md` §1–§2, §4) (depends on T014, T015; satisfies T012)
- [ ] T017 [P] [US1] Align `parseLocalSourceUrl` and export `canonicalSourceKey` in `frontend/src/utils/sourceUrl.ts` with 1:1 parity to `data-model.md` §2 (Telegram `@username`/`/c/`/`-100`, Habr 5 feeds `/ru/` normalization, Reddit 7 hosts + `r/` + `/comments/` + `/s/`, YouTube channels + rejections) and the Russian error catalog (`contracts/sources-api.md` §4) (satisfies T013)

**Checkpoint**: Unified backend and frontend syntactic parsers pass 100% of unit parity tests independently.

---

## Phase 4: User Story 2 — Subscribe to Distinct Habr Feeds: Hubs, Authors, Companies, Flows, and General Feed (Priority: P1)

**Goal**: Enable distinct shared Habr sources for general articles, hubs, authors, companies, and flows normalized to `/ru/...`, and synchronize each source exclusively from its own RSS endpoint (`FR-010`–`FR-014`, `SC-005`).

**Independent Test**: Run `backend/tests/test_habr_multifeed_sync.py` and `backend/tests/test_source_sync.py` confirming each of the 5 Habr feed varieties fetches exclusively from its own RSS URL and stores overlapping articles under distinct `FeedItem.source_id` rows without constraint collision.

### Tests for User Story 2 ⚠️

- [ ] T018 [P] [US2] Write multi-feed Habr RSS sync tests covering all 5 feed varieties (`habr:articles`, `habr:hub:<slug>`, `habr:user:<login>`, `habr:company:<slug>`, `habr:flow:<slug>`), company article link extraction, and overlapping article persistence across distinct `source_id` rows in `backend/tests/test_habr_multifeed_sync.py`

### Implementation for User Story 2

- [ ] T019 [US2] Add `fetch_rss_feed(self, rss_url: str, *, limit: int | None = None)` using `parse_safe_xml` (appending `?with_hubs=true&with_tags=true` and optional `&limit=min(limit, 100)`) and keeping `get_articles_page` backwards-compatible in `backend/app/connectors/habr/client.py` (depends on T010, T016)
- [ ] T020 [US2] Extend `HabrService.sync_publications` with optional `source_id: int | None = None, rss_url: str | None = None` to fetch directly from `rss_url` via `fetch_rss_feed` and persist `FeedItem` rows against `FeedItem.source_id` and `FeedItem.external_id` (`data-model.md` §1 `uq_feed_items_source_external`) without mutating `habr:articles` in `backend/app/services/habr.py` (depends on T019)
- [ ] T021 [US2] Update Habr branch in `backend/app/services/source_sync.py` to validate via `is_supported_habr_rss_url(url)` and invoke `HabrService(session).sync_publications(limit=limit, source_id=source_id, rss_url=url)` (depends on T016, T020; satisfies T018)
- [ ] T022 [US2] Add multi-feed Habr synchronization test cases (hub/author/company/flow accepted, non-RSS Habr URL still skipped) in `backend/tests/test_source_sync.py` (depends on T021)

**Checkpoint**: All 5 Habr feed varieties sync independently from their dedicated RSS URLs.

---

## Phase 5: User Story 3 — Add YouTube Channels via `@handle` or Custom URL with Immediate Safe Resolution & Unified Server Endpoints (Priority: P1)

**Goal**: Wire immediate SSRF-hardened YouTube `@handle`/`/c/`/`/user/` resolution, live Habr RSS verification, public+fail-closed guest preview, and transaction-safe attach/replace into `user_sources.py` and `api/users.py` (`FR-017`–`FR-020`, `SR-001`–`SR-007`).

**Independent Test**: Run `backend/tests/test_sources_preview_auth.py` and `backend/tests/test_youtube_connector.py` verifying immediate YouTube `UC...` resolution, Redis-cached `preview -> attach`, guest preview `existing_source_id: null` with 0 DB queries, fail-closed `401` on invalid cookies, and rate limiting.

### Tests for User Story 3 ⚠️

- [ ] T023 [P] [US3] Expand YouTube connector/URL unit tests for `/posts` tab, `/live/<id>` rejection, userinfo/non-standard port rejection, and allowlisted RSS host check in `backend/tests/test_youtube_connector.py` (depends on T015)

### Implementation for User Story 3

- [ ] T024 [US3] Refactor `preview_source`, `attach_source`, and `update_source` in `backend/app/services/user_sources.py` to execute `parse_source_input` + `verify_and_resolve_source` outside open DB write transactions, skip DB queries (`SourcePreviewResponse.existing_source_id = None` per `data-model.md` §1 & `contracts/sources-api.md` §1) for unauthenticated guests, validate `SourceAttachRequest.type` / `SourceAttachRequest.url` / `SourceAttachRequest.name` and `SourceUpdateRequest.enabled` / `SourceUpdateRequest.url` / `SourceUpdateRequest.name` (`data-model.md` §1–§2), preserve `Source.external_id` & `Source.canonical_url` uniqueness, and raise structured `DuplicateSourceLinkError(existing_source_id, existing_enabled)` checking `UserSource.enabled` and `UserSource.display_name` (`data-model.md` §1, §4.1) (depends on T011, T016)
- [ ] T025 [US3] Update `POST /api/sources/preview`, `POST /api/users/{user_id}/sources`, and `PATCH /api/users/{user_id}/sources/{source_id}` in `backend/app/api/users.py` to use `get_optional_current_user_id` on preview, enforce guest IP coarse rate limit (`30/60s` via `extract_client_ip`), and return structured `409 Conflict` (`detail`, `code`, `existing_source_id`, `existing_enabled`), `429` + `Retry-After` + `retry_after_seconds`, and sanitized `503` responses per `contracts/sources-api.md` §1–§3 (depends on T006, T008, T009, T024; satisfies T004)

**Checkpoint**: Backend API contract is complete and verified; all Tier 1 critical security negative tests (`T003`, `T004`, `T005`) are green. Backend test updates and Frontend UI implementation can now run in parallel.

---

## Phase 6: User Story 4 — Actionable Russian Errors, Preview Integrity & Consistent Deduplication (Priority: P2)

**Goal**: Deliver consistent `409` active & disabled duplicate flows with one-click re-enable, read-only locked platform on preview, non-blocking shorthand inputs (`type="text" inputMode="url"`), and exact Russian error messages across onboarding and Add/Replace Source (`FR-003`, `FR-004`, `FR-005`).

**Independent Test**: Run `backend/tests/test_topics_sources_api.py`, `backend/tests/test_005_backend_gaps.py`, and `frontend/src/pages/SourcesPage/__tests__/SourcesFlows.test.tsx` verifying `409` active/disabled re-enable, platform lock on preview, and exact Russian `detail` display.

### Backend API Test Updates (Parallel with Frontend)

- [ ] T026 [P] [US4] Update duplicate attach expectations (`200` -> `409` active & disabled with structured `code`/`existing_source_id`/`existing_enabled`) and add cross-user shared `Source` attach (`201`, single `Source` row) and platform-mismatch (`422`) assertions in `backend/tests/test_topics_sources_api.py` (depends on T025)
- [ ] T027 [P] [US4] Align preview/attach/replace assertions with new Russian error messages, Telegram default `@username` naming, and structured `409` duplicate responses in `backend/tests/test_005_backend_gaps.py` (depends on T025)

### Frontend Store, Guest Helpers & UI Implementation

- [ ] T028 [P] [US4] Update `addSourceThunk` and `updateSourceThunk` in `frontend/src/store/sourcesSlice.ts` to reject with structured `SourceActionError` (`message`, `status`, `code`, `existingSourceId`, `existingEnabled`, `retryAfterSeconds`) while storing `message` in `state.error` (depends on T002)
- [ ] T029 [P] [US4] Update `frontend/src/guest/guestSandboxHelpers.ts` to deduplicate guest sources via `canonicalSourceKey`, surface active vs. disabled guest duplicate status (supporting re-enable), and update `type` alongside `url`/`name` in `updateGuestSourceLink` for guest replace mode (depends on T017)
- [ ] T030 [P] [US4] Update `frontend/src/pages/SourcesPage/AddSourceSheet.tsx` to use `type="text" inputMode="url"` with updated Russian placeholder/hints (`@username`, `r/name`), run local pre-validation then server `previewSource` in both guest and authenticated modes, lock detected platform as a read-only badge on the `'preview'` step (`FR-004`), and render inline **"Включить снова"** action on disabled duplicates (`FR-005`) (depends on T017, T028, T029)
- [ ] T031 [P] [US4] Update `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx` to use `type="text" inputMode="url"` with updated Russian placeholder/hints, run local pre-validation then server `previewSource` in both guest and authenticated modes, remove the hardcoded generic `422` message override so exact Russian `err.detail` is shown (`FR-003`), and render inline **"Включить источник"** action on disabled duplicates (`FR-005`) (depends on T017, T028, T029)
- [ ] T032 [US4] Expand `AddSourceSheet` & `SourcesPage` tests covering `@username`/`r/name` inputs, locked platform badge (no mismatch), `409` active & disabled re-enable via `PATCH`, and guest `AddSourceSheet` live `previewSource` + replace flow in `frontend/src/pages/SourcesPage/__tests__/SourcesFlows.test.tsx` (depends on T030)

**Checkpoint**: Onboarding and Add/Replace Source enforce platform integrity, exact Russian error copy, and disabled-duplicate re-enable across auth and guest flows.

---

## Phase 7: User Story 5 — Seamless Guest Mode & Post-Signup Source Migration (Priority: P2)

**Goal**: Ensure guest sources added via live server preview migrate cleanly after signup — silently deduplicating `409` aliases (active or disabled) while retaining `422`/`429`/`503` failures in `remainingSources` with clear Russian per-source feedback on `RegisterPage` (`FR-020`, `FR-021`, `SC-006`).

**Independent Test**: Run `frontend/src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx` and `frontend/src/guest/__tests__/guestSandbox.test.ts` verifying guest server-backed preview, silent `409` dedup, partial failure retention with Russian reasons, and continuing migration of valid sources.

### Implementation & Tests for User Story 5

- [ ] T033 [P] [US5] Update `migrateGuestDataToAccount` in `frontend/src/guest/guestMigration.ts` to silently deduplicate `409` responses (active or disabled), capture `failedSourceDetails: Array<{ name, url, reason, status }>` for `422`/`429`/`503`/`500`/network failures while preserving them in `remainingSources`, and continue migrating all remaining guest sources (depends on T002)
- [ ] T034 [US5] Update `frontend/src/pages/RegisterPage/RegisterPage.tsx` to surface Russian per-source failure reasons from `migrationResult.failedSourceDetails` when partial guest migration leaves unmigrated sources (depends on T033)
- [ ] T035 [P] [US5] Update `frontend/src/pages/OnboardingSourcesPage/__tests__/GuestOnboarding.test.tsx` to verify guest mode calls `previewSource` (including YouTube `@handle` & Habr hub resolution), renders exact Russian `detail` on `422`, and supports disabled-source re-enable (depends on T031)
- [ ] T036 [P] [US5] Expand `frontend/src/guest/__tests__/guestSandbox.test.ts` to cover canonical alias deduplication, guest replace `type` update, silent `409` dedup (active and disabled), and `422`/`429`/`503` retention with Russian `failedSourceDetails` while valid sources still migrate (depends on T029, T033)

**Checkpoint**: Full guest preview + post-registration migration verified end-to-end.

---

## Phase 8: Polish & Cross-Cutting Verification

**Purpose**: Run complete backend and frontend quality gates, verify zero schema drift, and validate all `quickstart.md` scenarios.

- [ ] T037 Run full backend verification suite (`uv run ruff check .`, `uv run alembic check`, `uv run pytest`) from `backend/` and resolve any remaining regressions
- [ ] T038 [P] Run full frontend verification suite (`npm run lint`, `npm run typecheck`, `npm run test`) from `frontend/` and resolve any remaining lint, TypeScript, or test regressions
- [ ] T039 Validate end-to-end scenarios against `specs/007-universal-source-links/quickstart.md` (guest preview privacy, fail-closed `401`, SSRF boundary coverage, Habr 5-feed sync, cached YouTube `preview -> attach`, `409` re-enable, guest migration)

---

## Dependencies & Execution Order

### Phase Dependencies
- **Phase 1 (Setup, `T001`–`T002`)**: Starts immediately (`T001` and `T002` parallel — backend config vs. frontend client).
- **Phase 2 (Foundational Security Infrastructure, `T003`–`T011`)**: Depends on `T001`; BLOCKS all backend user-story phases (`US1`–`US3`). Security negative tests `T003`–`T005` MUST be authored and verified failing before `T006`–`T011`.
- **Phase 3 (US1 Parsing, `T012`–`T017`)**: Backend `T012`, `T014`–`T016` can start in parallel with Phase 2 (pure syntactic modules, zero file overlap!); frontend `T013`, `T017` have zero backend dependency and can run immediately.
- **Phase 4 (US2 Habr Multi-Feed Sync, `T018`–`T022`)**: Depends on `T010` (`parse_safe_xml`) and `T016` (`is_supported_habr_rss_url`).
- **Phase 5 (US3 YouTube Resolution & Unified Endpoints, `T023`–`T025`)**: Depends on `T006`, `T008`, `T009`, `T011`, `T016`. Completes backend HTTP contracts.
- **Phase 6 (US4 Duplicates & UI Integrity, `T026`–`T032`)**:
  - Backend test updates (`T026`–`T027`) depend on `T025`.
  - Frontend data layer (`T028`, `T029`) depends ONLY on `T002` + `T017` (can run in parallel with Backend Phases 2–5!).
  - Frontend UI (`T030`, `T031`) depends on `T017`, `T028`, `T029` (non-overlapping page files — parallel!).
- **Phase 7 (US5 Guest Migration, `T033`–`T036`)**: `T033` depends only on `T002`; `T034` depends on `T033`; `T035`–`T036` depend on `T029`/`T031`/`T033`.
- **Phase 8 (Polish & Verification, `T037`–`T039`)**: Depends on all previous phases.

### Parallel Execution Split Point (Backend vs. Frontend)
Because `contracts/sources-api.md` and `data-model.md` are locked in Phase 1:
- **Frontend track** (`T002` → `T013`+`T017` → `T028`+`T029`+`T033` → `T030`+`T031`+`T034` → `T032`+`T035`+`T036`) touches exclusively `frontend/**` and can execute in parallel with the entire **Backend track** (`T001` → `T003`–`T011` → `T012`+`T014`–`T016` → `T018`–`T025` → `T026`–`T027`).
- Both tracks converge in **Phase 8** (`T037`–`T039`) for full-stack integration verification.

---

## Suggested Implementation Batches (Non-Overlapping File Boundaries)

| Batch | Tasks | Touched Files (Exclusive to Batch) | Risk / Gate | Depends On |
|---|---|---|---|---|
| **Batch 1 — Critical Security Negative Tests (Lock First)** | `T001`, `T003`, `T004`, `T005` | `backend/app/core/config.py`, `backend/tests/test_safe_http_ssrf.py`, `backend/tests/test_sources_preview_auth.py`, `backend/tests/test_source_verification.py` | **CRITICAL** (locks SSRF, auth fail-closed, rate-limit invariants first) | — |
| **Batch 2 — Core Security & Verification Infrastructure** | `T006`, `T007`, `T008`, `T009`, `T010`, `T011` | `backend/app/core/{client_ip,redis,auth,rate_limit,safe_http}.py`, `backend/app/services/source_verification.py` | **CRITICAL** (SSRF/DNS pinning, fail-closed auth, rate limiter; requires fresh `reviewer`) | Batch 1 |
| **Batch 3 — Backend Syntactic Parsing (All 4 Platforms)** | `T012`, `T014`, `T015`, `T016`, `T023` | `backend/app/connectors/{telegram/client,youtube/urls}.py`, `backend/app/services/source_parsing.py`, `backend/tests/{test_source_parsing,test_youtube_connector}.py` | Normal (can run in parallel with Batch 2 — 0 overlapping files) | Batch 1 (`T001` not even needed) |
| **Batch 4 — Habr Multi-Feed Sync** | `T018`, `T019`, `T020`, `T021`, `T022` | `backend/app/connectors/habr/client.py`, `backend/app/services/{habr,source_sync}.py`, `backend/tests/{test_habr_multifeed_sync,test_source_sync}.py` | Normal | Batch 2 (`T010`), Batch 3 (`T016`) |
| **Batch 5 — Unified Backend Endpoints & Duplicates (`409`)** | `T024`, `T025`, `T026`, `T027` | `backend/app/services/user_sources.py`, `backend/app/api/users.py`, `backend/tests/{test_topics_sources_api,test_005_backend_gaps}.py` | **CRITICAL** (public guest preview boundary, fail-closed 401, tx hygiene, `409` contracts; requires fresh `reviewer`) | Batch 2, Batch 3 |
| **Batch 6 — Frontend Core (`client`, `sourceUrl`, `sourcesSlice`, `guest`)** | `T002`, `T013`, `T017`, `T028`, `T029`, `T033`, `T036` | `frontend/src/{types/api,api/client,utils/sourceUrl,store/sourcesSlice,guest/guestSandboxHelpers,guest/guestMigration}.ts`, `frontend/src/{utils/__tests__/sourceUrl,guest/__tests__/guestSandbox}.test.ts` | Normal (100% disjoint from Backend Batches 1–5; can run in parallel!) | — |
| **Batch 7 — Frontend Pages & UI Tests** | `T030`, `T031`, `T032`, `T034`, `T035` | `frontend/src/pages/{SourcesPage/AddSourceSheet,OnboardingSourcesPage/OnboardingSourcesPage,RegisterPage/RegisterPage}.tsx`, `frontend/src/pages/{SourcesPage/__tests__/SourcesFlows,OnboardingSourcesPage/__tests__/GuestOnboarding}.test.tsx` | Normal | Batch 6 |
| **Batch 8 — Final Full-Stack Verification** | `T037`, `T038`, `T039` | Verification only (`ruff`, `alembic check`, `pytest`, `eslint`, `tsc --noEmit`, `vitest`, `quickstart.md` checks) | Verification Gate | Batches 4, 5, 7 |

---

## Implementation Strategy

- **MVP Increment (P1)**: Complete Batches 1–5 + Batch 6 (`T002`, `T017`) to deliver SSRF-safe YouTube resolution, Habr 5-feed subscription & sync, Telegram/Reddit universal parsing, and fail-closed/guest preview API.
- **Full Feature Delivery (P1 + P2)**: Complete Batches 6–8 to deliver full frontend parity, locked preview platform, disabled-duplicate re-enable UI, and resilient guest migration with Russian failure details.
