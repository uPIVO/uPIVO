# Source Discovery, Platform Picker, Telegram Folder Import & Global Source Quota — Implementation Plan

> **For agentic workers:** Use role-separated execution (`executor`, `ui-designer`, `reviewer`, `security-auditor`, and Playwright E2E agents) on branch `feat/012-source-discovery-and-quota`. Steps use checkbox (`- [ ]`) syntax for tracking in `tasks.md`.

**Goal:** Replace raw link-pasting as the primary entry point with a 4-platform discovery selector, unified checkbox picker (`ImportCandidate`), Telegram shared folder (`t.me/addlist/...`) import, HMAC-signed atomic `batch-sync`, and a global per-user active source quota (`MAX_ACTIVE_SOURCES_PER_USER=20`).

**Architecture:**
- **Backend** adds a provider-neutral `app/services/source_discovery/` package (catalog, HMAC `candidate_token` signing/verification, Habr/Reddit/YouTube HTTP providers using `safe_http.py`, isolated Telegram `TELEGRAM_DISCOVERY_SESSION` provider for search and `t.me/addlist/...` import with Redis caching and rate limits) plus FastAPI router `app/api/source_discovery.py` mounted under `/api/source-discovery`.
- **Quota & Atomic Sync** adds `MAX_ACTIVE_SOURCES_PER_USER` to `Settings`, `GET /api/users/{user_id}/sources/quota`, `POST /api/users/{user_id}/sources/batch-sync`, and enforces `SELECT ... FOR UPDATE` on `users.id` across `batch-sync`, `attach_source`, `update_source` (re-enable), and `guest-complete`.
- **Frontend** keeps the 390px Zinc Light mobile shell (`shadcn/ui`) and adds a reusable 4-platform selector + `PlatformSourcePicker` drawer with live quota (`X / 20`), debounced search (400ms), category pills, Telegram folder import guide, secondary link-paste fallback (`AddSourceSheet`), and immediate persistence on `"Готово"` (API `batch-sync` for authenticated users; `localStorage` guest state for guests).

**Tech Stack:** Python 3.12, `uv`, FastAPI, SQLAlchemy 2, Redis (`rate_limit.py`), Telethon (`StringSession`), `safe_http.py`, React + TypeScript + Redux Toolkit + Tailwind v4 / `shadcn/ui` + Vitest + Playwright.

**Spec:** `specs/012-source-discovery-and-quota/spec.md`

## Global Constraints

- Dedicated branch: `feat/012-source-discovery-and-quota`.
- No new DB tables or Alembic migrations (reuse `sources` and `user_sources`).
- Constitution Principle III amendment: add only `GET /api/source-discovery/catalog` and `GET /api/source-discovery/search` to the narrow public routes allowlist. `POST /api/source-discovery/telegram/folder` and `POST /api/users/{user_id}/sources/batch-sync` MUST require fail-closed HS256 JWT auth.
- `MAX_ACTIVE_SOURCES_PER_USER: int = 20` (env-configurable). Existing users with `> 20` active sources are grandfathered (`remaining = 0`; detach-only or no-op succeeds; net new attach returns `409 Conflict` with `code: "SOURCE_QUOTA_EXCEEDED"`).
- `TELEGRAM_DISCOVERY_SESSION`: separate `StringSession` from Celery's `TELEGRAM_SESSION`, serialized via async lock, filtering strictly to **public broadcast channels** (`broadcast=True` AND non-empty `username`). Never return groups, megagroups, bots, or personal users (`011` parity).
- `candidate_token`: HMAC-SHA256 derived from `AUTH_TOKEN_SECRET`, TTL 30 min, bound to `platform`, `external_id`, `canonical_url`, `title`, and `scope` (`str(user_id)` or `"public"`). Reject invalid/expired/mismatched tokens with `400 Bad Request` (`"Список устарел, обновите поиск и попробуйте снова"`).
- All outbound HTTP calls for Habr/Reddit/YouTube search MUST use `app/core/safe_http.py` (`safe_fetch_bounded`) with bounded timeout and response size.
- Russian UI copy matching spec verbatim (quota hints, errors, Telegram folder guide, secondary link-paste prompt).
- Keep guest mode (`isGuest`) working for catalog + search (per-IP rate limit 10 req/min); restrict Telegram folder import to authenticated users in Phase 1.

## Review Focus

1. **Atomic swap at 20/20**: Unchecking 1 active source and checking 1 new source in a single `batch-sync` call must succeed (detach runs before counting active quota).
2. **Concurrent quota bypass**: Two simultaneous `batch-sync` or `attach_source` requests at 19/20 must serialize via `SELECT ... FOR UPDATE` on `users.id` so exactly one succeeds and the other returns `409 SOURCE_QUOTA_EXCEEDED`.
3. **Telegram non-channel leakage**: Search and `t.me/addlist/...` folder import must exclude bots, private chats, megagroups (`broadcast=False`), and broadcast channels without a public `username`, incrementing `skipped_non_channel_count`.
4. **Tampered/cross-user `candidate_token`**: A token signed for user A must be rejected when submitted by user B; a `"public"` token works for any authenticated user; modified payload or expired token returns `400 Bad Request`.
5. **Grandfathered user (>20 active)**: Detaching sources or submitting an already-active idempotent token succeeds; attaching any net-new source fails with `409 SOURCE_QUOTA_EXCEEDED`.

## File Structure

### Backend (Create)
- `backend/app/data/source_catalog.json` — curated starter packs (15–25 real public channels/hubs/subreddits per platform, categorized into `it_ai`, `dev`, `business`, `design`, `science`, `news`, `gaming_tech`).
- `backend/app/schemas/source_discovery.py` — Pydantic v2 schemas: `ImportCandidate`, `SourceCatalogResponse`, `SourceSearchResponse`, `TelegramFolderRequest`, `TelegramFolderResponse`, `SourceQuotaResponse`, `SourceBatchSyncRequest`, `SourceBatchSyncResponse`.
- `backend/app/services/source_discovery/__init__.py`
- `backend/app/services/source_discovery/tokens.py` — HMAC-SHA256 `sign_candidate_token` / `verify_candidate_token` (30m TTL, scope check).
- `backend/app/services/source_discovery/catalog.py` — loader & validator for `source_catalog.json` against `source_parsing` rules.
- `backend/app/services/source_discovery/base.py` — `SourceDiscoveryProvider` Protocol + shared Redis cache & rate-limit helpers.
- `backend/app/services/source_discovery/providers.py` — `HabrDiscoveryProvider`, `RedditDiscoveryProvider`, `YouTubeDiscoveryProvider` (using `safe_fetch_bounded`).
- `backend/app/services/source_discovery/telegram_provider.py` — `TelegramDiscoveryProvider` using isolated `TELEGRAM_DISCOVERY_SESSION` + async lock + strict public broadcast filter + `t.me/addlist/<slug>` folder import + FloodWait handling.
- `backend/app/services/source_discovery/service.py` — orchestrator tying catalog/providers/token signing and marking `already_added` / `existing_source_id` when authenticated.
- `backend/app/api/source_discovery.py` — FastAPI router mounted at `/api/source-discovery`.

### Backend (Modify)
- `.specify/memory/constitution.md` — narrow amendment adding `GET /api/source-discovery/catalog` and `GET /api/source-discovery/search` to Principle III public routes allowlist.
- `backend/app/core/config.py` — add `max_active_sources_per_user: int = 20`, `telegram_discovery_session: SecretStr = SecretStr("")`, and discovery rate-limit/cache TTL settings.
- `backend/app/services/user_sources.py` — add `get_source_quota(db, user_id, settings)`, `batch_sync_sources(...)` with `SELECT ... FOR UPDATE` and atomic detach-then-attach, `SourceQuotaExceededError`, and enforce quota in `attach_source` and `update_source` (when re-enabling).
- `backend/app/services/onboarding_initial_run.py` — enforce `len(unique_sources) <= max_active_sources_per_user` in `complete_guest_onboarding`.
- `backend/app/api/users.py` — add `GET /api/users/{user_id}/sources/quota` and `POST /api/users/{user_id}/sources/batch-sync`, and map `SourceQuotaExceededError` to `409 Conflict` with `{ "code": "SOURCE_QUOTA_EXCEEDED", "message": "..." }` across single-source routes.
- `backend/app/api/onboarding.py` — map `SourceQuotaExceededError` to `409 Conflict`.
- `backend/app/main.py` — include `source_discovery.router`.

### Backend Tests (Create)
- `backend/tests/test_source_discovery_tokens.py`
- `backend/tests/test_source_discovery_providers.py`
- `backend/tests/test_source_discovery_telegram.py`
- `backend/tests/test_source_discovery_api.py`
- `backend/tests/test_source_quota_batch_sync.py`

### Frontend (Create)
- `frontend/src/api/sourceDiscoveryApi.ts` — typed API client for catalog, search, telegram folder import, quota, and batch-sync.
- `frontend/src/store/sourceDiscoverySlice.ts` — RTK slice or lightweight hook/state for catalog, search cache, quota, and folder import state.
- `frontend/src/components/SourceDiscovery/PlatformCardsGrid.tsx` — 4-platform cards (Telegram, YouTube, Habr, Reddit) with selected count badge and live quota header.
- `frontend/src/components/SourceDiscovery/PlatformSourcePicker.tsx` — bottom-sheet / full-height drawer (`390px` shell) with live quota, debounced search (400ms), category pills, checkbox list, quota-full disabled state + inline hint, Telegram folder import tab/card, and `"Готово (выбрано K)"` CTA.
- `frontend/src/components/SourceDiscovery/TelegramFolderImportPanel.tsx` — 3-step micro-guide + `t.me/addlist/...` input + guest auth prompt.
- `frontend/src/components/SourceDiscovery/__tests__/PlatformSourcePicker.test.tsx`

### Frontend (Modify)
- `frontend/src/types/api.ts` — add TypeScript interfaces for `ImportCandidate`, `SourceQuotaResponse`, `SourceBatchSyncResponse`, `TelegramFolderResponse`.
- `frontend/src/api/sourcesApi.ts` — add `fetchSourceQuota` and `batchSyncSources`.
- `frontend/src/store/sourcesSlice.ts` — store `quota: { activeCount, maxActive, remaining }`, add `loadSourceQuotaThunk` and `batchSyncSourcesThunk`, handle `SOURCE_QUOTA_EXCEEDED`.
- `frontend/src/store/store.ts` — register `sourceDiscovery` reducer (if slice added).
- `frontend/src/guest/guestStorage.ts` — enforce `max_active` (default 20) in guest source helpers (if needed) and store `candidateToken` optionally for clean sync.
- `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx` — switch to 4-platform cards + `PlatformSourcePicker` + secondary `"Есть прямая ссылка? Добавить вручную"` opening `AddSourceSheet` + immediate persistence on `"Готово"`.
- `frontend/src/pages/SourcesPage/SourcesPage.tsx` — show global quota indicator (`Активно X / 20`), open 4-platform selector → `PlatformSourcePicker` on `"Добавить источник"`, keep `"Добавить по ссылке"` secondary button.
- `docs/DESIGN.md` — remove outdated note stating presets do not exist.
