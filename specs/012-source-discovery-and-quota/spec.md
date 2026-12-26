# Feature Specification: Source Discovery, Platform Picker, Telegram Folder Import & Global Source Quota (Phase 1)

**Feature Branch**: `feat/012-source-discovery-and-quota`
**Created**: 2026-12-25
**Status**: Draft (Pending Approval)
**Phase**: 1 of 2 (followed by `013-account-subscription-import`)

## Intent & Why

Upivo currently requires users to copy and paste raw URLs (`t.me/...`, `habr.com/...`, `reddit.com/...`, `youtube.com/@...`) during onboarding and in the Sources screen (`007-universal-source-links`). While universal URL parsing reduced formatting errors, manual link collection remains the single biggest friction point for new and paying users: most people do not want to hunt for URLs across 4 apps just to try a news aggregator.

At the same time, allowing users to attach unlimited sources (e.g., 30–100 channels per user) makes background collection and AI summarization prohibitively slow and expensive.

This specification replaces link-pasting as the primary entry point with a **platform-first discovery and multi-select picker** across Telegram, YouTube, Habr, and Reddit — backed by a **unified `ImportCandidate` contract**, **Telegram folder link (`t.me/addlist/...`) import**, **batch attachment**, and a **configurable global per-user source quota (default: 20 active sources total across all platforms)**.

Phase 1 delivers the complete new UX and backend foundation immediately without waiting for external Google/Reddit OAuth app verification. Phase 2 (`013-account-subscription-import`) plugs Google OAuth, Reddit OAuth, and one-time Telegram MTProto subscription import directly into the exact same picker UI and `batch-sync` API with zero throwaway work.

## Approaches Considered

1. **Approach 1 — All-in-one single release (Discovery + OAuth + Telegram MTProto together)**:
   - *Trade-offs*: Delivers full account auto-import in one milestone, but creates a massive PR surface and blocks the entire UX upgrade on external Google Cloud OAuth verification (days/weeks) and Reddit API app review.
2. **Approach 2 — Unified architecture in 2 independent phases (Selected)**:
   - *Phase 1 (`012`, this spec)*: Platform-first UI, universal checkbox picker with global 20-source quota, `batch-sync` endpoint, curated starter packs + live search for all 4 platforms (Habr, Telegram, YouTube, Reddit), and Telegram shared folder (`t.me/addlist/...`) import via existing server Telethon.
   - *Phase 2 (`013`)*: Ephemeral account subscription import (Google OAuth for YouTube, Reddit OAuth, one-time Telegram MTProto login) feeding into the exact same `ImportCandidate` picker and `batch-sync` endpoint.
   - *Why selected*: Ships a commercial-ready, link-free onboarding immediately on its own git branch with clean rollback boundaries, while reusing 100% of Phase 1 backend contracts and frontend components in Phase 2.
3. **Approach 3 — Client-side OAuth / client-side scraping without backend gateway (Rejected)**:
   - *Why rejected*: Reddit, Telegram MTProto, and server-side quota enforcement all require backend secrets and atomic server-side validation; client-side flows would fragment security and violate Constitution Principle III.

## Goals, Non-Goals & Anti-Goals

### Goals
- Replace the link-paste-first onboarding (`OnboardingSourcesPage`) and Add Source flow (`AddSourceSheet` / `SourcesPage`) with a **4-platform selector** (Telegram, YouTube, Habr, Reddit) leading into a **multi-select checkbox picker**.
- Enforce a **global per-user active source quota** (default `MAX_ACTIVE_SOURCES_PER_USER=20`, configurable via env) across all 4 platforms combined, displayed live as `Выбрано X / 20` and enforced atomically on the backend.
- Provide **zero-copy-paste discovery** for every platform:
  - **Habr**: Curated hubs, flows, and top company blogs + live search (since Habr has no public OAuth API).
  - **Telegram**: Live public channel search via existing server Telethon + curated starter packs by topic + **shared folder link (`t.me/addlist/...`) import** (no Telegram bot required).
  - **YouTube**: Curated starter packs by topic + channel search (ready for Phase 2 Google OAuth tab/button inside the same picker).
  - **Reddit**: Curated starter packs by topic + subreddit search (ready for Phase 2 Reddit OAuth tab/button inside the same picker).
- Keep the existing universal link paste flow (`007-universal-source-links`) accessible as a quiet secondary option ("Добавить по ссылке") so power users and edge cases (e.g., niche Habr authors) still work.
- Keep guest mode (`isGuest` before registration) working smoothly with curated packs and search without requiring account login.

### Non-Goals
- OAuth login with Google/YouTube or Reddit (covered in Phase 2, `013`).
- Telegram phone/code/2FA login (covered in Phase 2, `013`).
- Creating or hosting a Telegram Bot on the server (explicitly excluded).
- Changing how existing scrapers (`Telegram`, `Reddit/Arctic Shift`, `YouTube RSS`, `Habr RSS`) or the AI pipeline process already-attached `Source` rows.
- Paid billing / Stripe / YooKassa subscription tiers (the quota env var prepares the hook, but billing is out of scope).

### Anti-Goals (Failure Conditions)
- Showing private Telegram chats, groups, or bots in search/folder import results (must respect `011-reject-non-channel-telegram` — public broadcast channels only).
- Allowing race conditions where concurrent `batch-sync` or single `attach` calls bypass the 20-source quota.
- Breaking existing `sources` / `user_sources` shared deduplication (`(type, external_id)`).
- Exposing server Telethon credentials or allowing unauthenticated abuse of Telethon search without strict rate limiting and Redis caching.

## User Flows & UX Design

### Flow 1: Onboarding ("Настроить интересы" → Sources → Interests → Feed)
1. User enters **Step 1: Sources** (`OnboardingSourcesPage`).
2. Top header displays live quota bar: `Выбрано X / 20 источников` (with remaining count).
3. Main body shows 4 platform cards:
   - **Telegram** — badge with count of currently selected Telegram channels (or "Выбрать каналы").
   - **YouTube** — badge with count of currently selected YouTube channels.
   - **Habr** — badge with count of currently selected Habr hubs/blogs.
   - **Reddit** — badge with count of currently selected subreddits.
4. Clicking any platform card opens the **Platform Source Picker** (bottom sheet / full-height drawer on 390px mobile shell):
   - Header: Platform name + `Осталось: N из 20`.
   - Search bar: live debounced search (400ms) for channels/subreddits/hubs on that platform.
   - Platform-specific helper (for **Telegram** only in Phase 1): collapsible / tabbed card **"Импорт из папки Telegram"** with a 3-step micro-guide ("1. Откройте папку в Telegram → 2. Нажмите «Поделиться папкой» → 3. Вставьте ссылку `t.me/addlist/...`"), which loads all public channels from that folder into the same checkbox list.
   - Category pills / curated starter packs (e.g., `IT и AI`, `Разработка`, `Бизнес`, `Дизайн`, `Наука`, `Новости`) displayed before typing a search query.
   - Checkbox list of `ImportCandidate` items: avatar/icon, title, handle/slug, subscriber count (when available), and checkbox.
   - If the user has already reached 20/20 total sources, unchecked items are disabled with a clear inline Russian hint: `"Достигнут лимит 20 источников. Снимите лишние галочки, чтобы добавить новые."`
   - Primary CTA: `"Готово (выбрано K)"` returns to the 4-platform overview.
5. Below the 4 platform cards: subtle secondary link `"Есть прямая ссылка? Добавить вручную"` opening the existing universal link sheet (`AddSourceSheet`).
6. Clicking `"Продолжить"` (enabled when `>= 1` source is selected) proceeds to **Step 2: Interests & Tags** (`OnboardingInterestsPage`), then triggers the existing initial pipeline run.

### Flow 2: Managing Sources After Onboarding (`SourcesPage`)
1. Existing `SourcesPage` displays the global quota indicator (`Активно X / 20`) at the top.
2. Clicking `"Добавить источник"` opens the same **4-platform selector → Platform Source Picker** flow (pre-marking already-attached active sources as checked/already added, and disabling new selections when active count reaches 20).
3. Re-enabling a previously disabled `UserSource` also respects the active quota (`active_count < MAX_ACTIVE_SOURCES_PER_USER`); if at limit, returns `409 Conflict` with a clear Russian message.
4. Secondary button `"Добавить по ссылке"` remains available inside the Add Source entry point.

### Flow 3: Guest Mode Behavior
- Unauthenticated guests on `OnboardingSourcesPage` can browse curated starter packs and use platform search (guarded by per-IP rate limiting) and select up to 20 sources stored in guest state.
- When the guest completes onboarding (`POST /api/onboarding/guest-complete`) or registers, all selected sources are batch-synced and deduplicated cleanly, enforcing the same 20-source cap.
- Telegram folder import (`t.me/addlist/...`) requires authentication OR shares the strict guest per-IP rate limit (builder decision: restrict folder import to authenticated users if guest Telethon abuse risk is high, otherwise enforce strict per-IP limit of 5/min). *Proposal (marked as our call)*: Allow folder import for authenticated users only in Phase 1 to protect the shared server Telethon session from anonymous scraping abuse; show a clean prompt `"Войдите или зарегистрируйтесь, чтобы импортировать папку Telegram"` for guests.

## Backend Architecture & Contracts

### 1. Unified `ImportCandidate` Schema
Shared across Phase 1 (catalog, search, folder import) and Phase 2 (OAuth / MTProto import):
```json
{
  "platform": "telegram | youtube | habr | reddit",
  "external_id": "string (canonical platform ID: channel username/id, UC..., habr feed key, subreddit lowercase)",
  "canonical_url": "string (canonical URL matching 007-universal-source-links rules)",
  "title": "string (display name)",
  "subtitle": "string | null (e.g. '@durov', 'r/python', 'Хаб · Habr')",
  "avatar_url": "string | null (https only, optional)",
  "subscribers_count": "integer | null",
  "category": "string | null (starter pack category slug)",
  "already_added": "boolean (always false for unauthenticated guests)",
  "existing_source_id": "integer | null (set only when authenticated and already_added=true)",
  "candidate_token": "string (HMAC-SHA256 signed server token, TTL 30 min, binding platform + external_id + canonical_url + title + scope)"
}
```
*Architect's call*: Signing every server-produced `ImportCandidate` with an HMAC-SHA256 `candidate_token` (derived from `AUTH_TOKEN_SECRET`, bound to `user_id` or `"public"` for catalog/search) prevents clients from forging arbitrary `external_id`s, poisoning shared global `sources` rows, or bypassing `011-reject-non-channel-telegram` during batch save — without requiring slow live re-scraping inside the batch endpoint.

### 2. Discovery & Import Endpoints
New FastAPI router `backend/app/api/source_discovery.py` mounted under `/api/source-discovery`:

1. **`GET /api/source-discovery/catalog?platform={platform}&category={optional}`**
   - Public (guest-compatible) + optional auth (sets `already_added` when authenticated).
   - Returns curated starter pack `ImportCandidate[]` from versioned backend JSON/YAML catalog (`backend/app/data/source_catalog.json`), grouped by categories (`it_ai`, `dev`, `business`, `design`, `science`, `news`, `gaming_tech`).
   - All curated entries MUST be pre-validated canonical IDs matching `Source` constraints.
2. **`GET /api/source-discovery/search?platform={platform}&q={query}&limit={default 15, max 25}`**
   - Public (guest-compatible) + optional auth, protected by Redis cache (TTL 15–60 min per `(platform, normalized_query)`) and rate limits (authenticated: 20 req/min; guest: 10 req/min per IP, returning `429` with `Retry-After`).
   - Platform implementations behind a provider-neutral `SourceDiscoveryProvider` protocol (`backend/app/services/source_discovery/`):
     - **Habr**: Searches curated catalog + Habr public search/suggest endpoints (`habr.com/kek/v2/...` under existing SSRF safe HTTP client) returning hubs, companies, and flows as canonical RSS URLs.
     - **Telegram**: Uses a **dedicated `TELEGRAM_DISCOVERY_SESSION`** env var (a separate Telethon `StringSession` isolated from Celery's `TELEGRAM_SESSION` and serialized via an async lock so `AuthKeyDuplicatedError` / SQLite session locks can never break background scraping). Calls `contacts.SearchRequest`, filters strictly to **public broadcast channels only** (`Channel` with `broadcast=True` and non-empty `username`, excluding megagroups, bots, and personal users), and caches results in Redis for 30 min to protect Telethon flood limits. If `TELEGRAM_DISCOVERY_SESSION` is not configured, search gracefully falls back to filtering the curated Telegram catalog.
     - **Reddit**: Searches curated catalog + Reddit public subreddit autocomplete/search JSON (or Arctic Shift / public `subreddits/search.json` under SSRF-safe client, NSFW filtered out by default).
     - **YouTube**: Searches curated catalog + public YouTube channel lookup (if `YOUTUBE_API_KEY` is configured, uses YouTube Data API `search.list(type=channel)`; otherwise searches curated catalog + resolves direct `@handle` queries via existing `007` YouTube resolver).
3. **`POST /api/source-discovery/telegram/folder`** *(Authenticated users only)*
   - Request: `{ "url": "https://t.me/addlist/<slug>" }`
   - Validates strict `t.me/addlist/<slug>` / `telegram.me/addlist/<slug>` format (rejects all other URLs before network call).
   - Uses the dedicated `TELEGRAM_DISCOVERY_SESSION` client (never Celery's `TELEGRAM_SESSION`; if unconfigured, returns `503` with a clear Russian message) to call `chatlists.CheckChatlistInviteRequest(slug=slug)`.
   - Filters results strictly to **public broadcast channels** (`broadcast=True`, has `username`); returns `{ "folder_title": str, "candidates": ImportCandidate[], "skipped_non_channel_count": int }` (each candidate signed with `candidate_token`).
   - Rate limited (5 req/min per user) and cached in Redis by `slug` for 10 min.

### 3. Atomic Batch Sync & Global Quota Enforcement
1. **Configuration**: `MAX_ACTIVE_SOURCES_PER_USER: int = 20` in `app/core/config.py` (exposed to frontend via `GET /api/users/{user_id}/sources/quota` returning `{ "active_count": int, "max_active": int, "remaining": int }`, where `remaining = max(0, max_active - active_count)`).
2. **`POST /api/users/{user_id}/sources/batch-sync`** *(Authenticated, `require_same_user`)*
   - Request: `{ "attach_tokens": [ "<candidate_token>", ... ], "detach_source_ids": [ 123, ... ] }` (max 20 attach tokens + max 50 detach IDs per request).
   - **Token verification (before DB transaction)**: Verifies HMAC signature, expiry (30 min), and scope (`user_id` or `"public"`) of every `candidate_token`; rejects invalid/expired tokens with `400 Bad Request` and clear Russian error (`"Список устарел, обновите поиск и попробуйте снова"`).
   - **Atomic swap & quota check**: Inside a DB transaction (locking the user row `SELECT ... FOR UPDATE` on `users.id` to prevent concurrent quota bypass):
     1. First disables/unlinks any `detach_source_ids` belonging to `user_id` (so unchecking an already-added source and checking a new one at 20/20 succeeds atomically in a single save!).
     2. Counts remaining enabled `user_sources` for `user_id`.
     3. Deduplicates `attach_tokens` against already-active `user_sources` (already-active items are idempotently skipped, not counted twice).
     4. Computes `net_new_count` (new sources + re-enabled disabled sources).
     5. **Quota & grandfathering rule** *(architect's call)*: Existing users who already have `> 20` active sources on rollout are grandfathered (never auto-deleted; UI displays e.g. `25 / 20`, `remaining = 0`). If `net_new_count > 0` and `remaining_active + net_new_count > MAX_ACTIVE_SOURCES_PER_USER`, rejects the entire request with `409 Conflict`, code `SOURCE_QUOTA_EXCEEDED`, and Russian message `"Превышен лимит источников: можно подключить не более {max} активных источников."` If `net_new_count == 0` (detach-only or no-op), always succeeds even when over quota.
     6. Upserts shared `Source` rows by `(type, external_id)` and links/enables `UserSource` rows, returning `{ "attached": SourceLinkResponse[], "detached_ids": int[], "skipped_existing": int, "active_count": int, "max_active": int }`.
   - **Onboarding persistence** *(architect's call)*: On `OnboardingSourcesPage`, clicking `"Готово"` inside any platform picker immediately persists the selection (`batch-sync` for authenticated users; `localStorage` guest state for guests). This guarantees selections on Platform A are never lost if the user triggers a full-page OAuth redirect on Platform B in Phase 2.
3. **Existing single-source endpoints**:
   - `POST /api/users/{user_id}/sources` (attach) and `PATCH /api/users/{user_id}/sources/{source_id}` (when toggling `enabled: false -> true`) MUST enforce the exact same `MAX_ACTIVE_SOURCES_PER_USER` check with `SELECT ... FOR UPDATE` on the user row, returning `409 Conflict` (`SOURCE_QUOTA_EXCEEDED`) when full.
   - `POST /api/onboarding/guest-complete` MUST enforce `len(unique_sources) <= MAX_ACTIVE_SOURCES_PER_USER`.

## Constraints & Constitution Compliance

- **Principle I (Shared Data Model)**: All discovered/imported channels attach to shared global `sources` rows via `user_sources`; zero per-user duplication of `sources` or `feed_items`.
- **Principle II (Provider-Neutral Adapters)**: Platform discovery sits behind a `SourceDiscoveryProvider` protocol in `backend/app/services/source_discovery/`.
- **Principle III (Security & Auth)**:
  - **Narrow Constitution Amendment Required**: Add `GET /api/source-discovery/catalog` and `GET /api/source-discovery/search` to the narrow public routes allowlist in `.specify/memory/constitution.md` (with strict per-IP rate limiting, Redis caching, SSRF protections, and zero leakage of user/internal state).
  - `POST /api/source-discovery/telegram/folder` and `POST /api/users/{user_id}/sources/batch-sync` MUST require full fail-closed `HS256` JWT auth.
  - All outbound HTTP calls for Habr/Reddit/YouTube search MUST use the existing SSRF-hardened HTTP client (`safe_http`) with bounded timeouts and response sizes.
- **Principle IV (Migrations)**: No new DB tables are required for Phase 1! All existing `sources` and `user_sources` tables are reused as-is.
- **Principle V (Verification)**: Backend changes verified with `uv run ruff check .` and `uv run pytest` (including concurrency/quota tests and Telethon non-channel filtering tests); frontend verified with `npm run lint`, `npm run typecheck`, and Vitest tests.

## What Is Left to the Builder

- Exact curated list of ~15–25 starter channels/hubs/subreddits per platform in `backend/app/data/source_catalog.json` (must be real, active, public Russian/English tech & general sources).
- Exact visual styling and micro-animations of the 4-platform cards and checkbox picker within the existing `390px` mobile shell (`shadcn/ui` Zinc Light palette, `docs/DESIGN.md`).
- Exact Redis key naming conventions and FloodWait backoff handling for Telethon `contacts.SearchRequest` (returning graceful Russian error `"Поиск Telegram временно перегружен, попробуйте через минуту"` on FloodWait).
- Whether `GET /api/users/{user_id}/sources` returns quota metadata in headers or a companion `GET /api/users/{user_id}/sources/quota` endpoint (keep backwards compatibility with existing frontend `sourcesApi.ts` callers).

## Implementation Workflow, Skills & Subagent Orchestration

Do **not** implement this phase in a single solo pass. Execute on a dedicated git branch (`feat/012-source-discovery-and-quota`) using explicit role separation across subagents and skills:

1. **Planning & Reconnaissance**:
   - Invoke `superpowers:writing-plans` to produce an atomic task plan (`specs/012-source-discovery-and-quota/plan.md` & `tasks.md`).
   - Use **`researcher`** (read-only) + `context7-mcp` to verify existing FastAPI source services, Telethon client hooks, Redux slices, and current API contracts before touching code.
2. **Parallel / Separated Implementation** (`subagent-driven-development`, `karpathy-guidelines`, `test-driven-development`):
   - **`executor`** (backend): `source_discovery` providers, `TELEGRAM_DISCOVERY_SESSION` lock, `candidate_token` HMAC signing, `batch-sync` + `SELECT ... FOR UPDATE` quota enforcement, and pytest suite (unit + concurrency/quota tests).
   - **`ui-designer`** (frontend UI, using `modern-web-guidance` + `ui-ux-pro-max`): 390px mobile-first 4-platform selector, Platform Source Picker drawer with live quota (`X / 20`), search, Telegram folder guide, and secondary link-paste trigger.
   - **`executor`** (frontend state/API wiring): RTK slices, API client methods, guest state sync, and Vitest tests.
3. **Independent Verification & Audits** (`verification-before-completion`):
   - **`reviewer`** (read-only): inspect full diff against this spec, check for bugs, race conditions, and over-engineering.
   - **`security-auditor`** (read-only, using `security-review`): audit public catalog/search rate limits, SSRF bounds, HMAC `candidate_token` verification, and non-channel Telegram filtering (`011` parity).
   - **E2E cycle**: **`playwright-test-planner`** → review test plan → **`playwright-test-generator`** (+ **`playwright-test-healer`** if needed) covering onboarding 4-platform picker, quota 20/20 swap, and guest flow.
   - Before merge/commit: run `uv run ruff check .`, `uv run pytest`, frontend lint/typecheck/Vitest, and attach real command output.

