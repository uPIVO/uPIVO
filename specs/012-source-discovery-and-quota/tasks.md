# Tasks: Source Discovery, Platform Picker, Telegram Folder Import & Global Source Quota (012)

## Phase 1: Constitution & Config Foundation
- [x] [T1.1] Update `.specify/memory/constitution.md` Principle III public routes allowlist to include `GET /api/source-discovery/catalog` and `GET /api/source-discovery/search`.
- [x] [T1.2] Add `max_active_sources_per_user: int = 20`, `telegram_discovery_session: SecretStr`, and discovery rate-limit/cache settings to `backend/app/core/config.py`.

## Phase 2: Backend Discovery & Import Contracts
- [x] [T2.1] Create `backend/app/schemas/source_discovery.py` with `ImportCandidate`, catalog/search/folder/quota/batch-sync Pydantic schemas.
- [x] [T2.2] Implement HMAC-SHA256 `candidate_token` signing & verification in `backend/app/services/source_discovery/tokens.py` + unit tests (`test_source_discovery_tokens.py`).
- [x] [T2.3] Create curated catalog `backend/app/data/source_catalog.json` (15–25 real public entries per platform across categories) and loader `catalog.py` validated against `source_parsing.py`.
- [x] [T2.4] Implement `SourceDiscoveryProvider` protocol & Redis cache/rate-limit helpers (`base.py`), plus `HabrDiscoveryProvider`, `RedditDiscoveryProvider`, and `YouTubeDiscoveryProvider` using `safe_http.py` (`providers.py`) + unit tests (`test_source_discovery_providers.py`).
- [x] [T2.5] Implement `TelegramDiscoveryProvider` (`telegram_provider.py`) with isolated `TELEGRAM_DISCOVERY_SESSION`, async lock, strict public broadcast channel filter (`011` parity), `t.me/addlist/<slug>` folder import, Redis caching, and FloodWait handling + unit tests (`test_source_discovery_telegram.py`).
- [x] [T2.6] Implement orchestrator `service.py` and FastAPI router `backend/app/api/source_discovery.py` (catalog, search, telegram/folder) and mount in `backend/app/main.py` + API tests (`test_source_discovery_api.py`).

## Phase 3: Backend Quota & Atomic Batch Sync
- [x] [T3.1] Add `SourceQuotaExceededError`, `get_source_quota`, and `batch_sync_sources` (with `SELECT ... FOR UPDATE`, atomic detach-before-attach, idempotent skip, grandfathering rule) in `backend/app/services/user_sources.py`.
- [x] [T3.2] Enforce `MAX_ACTIVE_SOURCES_PER_USER` with `SELECT ... FOR UPDATE` in `attach_source`, `update_source` (re-enable), and `complete_guest_onboarding`.
- [x] [T3.3] Add `GET /api/users/{user_id}/sources/quota` and `POST /api/users/{user_id}/sources/batch-sync` routes in `backend/app/api/users.py` and map `SourceQuotaExceededError` to `409 Conflict` (`SOURCE_QUOTA_EXCEEDED`) in `users.py` and `onboarding.py`.
- [x] [T3.4] Write comprehensive tests in `backend/tests/test_source_quota_batch_sync.py` (20/20 atomic swap, concurrent bypass prevention, grandfathering, re-enable limit, guest-complete limit).

## Phase 4: Frontend API, State & UI Components
- [x] [T4.1] Add TypeScript types in `frontend/src/types/api.ts`, `frontend/src/api/sourceDiscoveryApi.ts`, and quota/batch-sync methods in `frontend/src/api/sourcesApi.ts`.
- [x] [T4.2] Update `frontend/src/store/sourcesSlice.ts` with `quota` state, `loadSourceQuotaThunk`, `batchSyncSourcesThunk`, and error mapping.
- [x] [T4.3] Build `PlatformCardsGrid.tsx`, `PlatformSourcePicker.tsx`, and `TelegramFolderImportPanel.tsx` in `frontend/src/components/SourceDiscovery/` matching the 390px Zinc Light shell (`ui-designer`).
- [x] [T4.4] Refactor `OnboardingSourcesPage.tsx` to use 4-platform cards + `PlatformSourcePicker` + immediate persistence on `"Готово"` + secondary link-paste trigger.
- [x] [T4.5] Update `SourcesPage.tsx` with global quota indicator (`Активно X / 20`), 4-platform Add Source flow, and secondary `"Добавить по ссылке"` button.
- [x] [T4.6] Add/update Vitest unit & integration tests (`PlatformSourcePicker.test.tsx`, `GuestOnboarding.test.tsx`, `SourcesFlows.test.tsx`) and update outdated note in `docs/DESIGN.md`.

## Phase 5: Independent Verification, Audits & E2E
- [x] [T5.1] Run backend checks: `uv run ruff check .` and `uv run pytest`.
- [x] [T5.2] Run frontend checks: `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build`.
- [x] [T5.3] Run independent **`reviewer`** (read-only) on full branch diff against `spec.md`.
- [x] [T5.4] Run independent **`security-auditor`** (read-only) on public discovery routes, SSRF, HMAC tokens, rate limits, and Telegram `011` parity.
- [ ] [T5.5] Run E2E cycle (`playwright-test-planner` → review → `playwright-test-generator` / `playwright-test-healer`) for onboarding 4-platform picker, 20/20 swap, and guest flow.
