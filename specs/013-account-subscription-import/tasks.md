# Tasks: Ephemeral Account Subscription Import (013)

## Phase 1: Dependencies, Config & Auth Guard
- [x] [T1.1] Add `cryptography>=42,<47` to `backend/pyproject.toml` (via `uv add`).
- [x] [T1.2] Add `youtube_oauth_*`, `reddit_oauth_*`, `telegram_user_import_enabled: bool = False`, and import rate-limit settings to `backend/app/core/config.py`.
- [x] [T1.3] Add `require_registered_user` dependency (`401` unauthenticated, `403 GUEST_NOT_ALLOWED` for `is_guest`) to `backend/app/core/auth.py`.

## Phase 2: Backend Ephemeral Import Services & API
- [x] [T2.1] Create `backend/app/schemas/source_import.py` with all Pydantic v2 request/response schemas and strict `return_to` allowlist validation.
- [x] [T2.2] Implement `crypto.py` (HKDF-SHA256 → Fernet, `hash_phone`, `generate_pkce_pair`) and `sessions.py` (Redis `import_candidates`, atomic `GETDEL` `oauth_state`, encrypted `tg_handshake` with max 3 attempts).
- [x] [T2.3] Implement `oauth_providers.py` (YouTube OAuth2 PKCE + `subscriptions.list` cap 200 + revoke; Reddit OAuth2 `mysubreddits` cap 200 + NSFW filter + revoke).
- [x] [T2.4] Implement `telegram_import.py` (one-time MTProto handshake, `phone_hash` check, 2FA, strict `011` public broadcast filter, guaranteed `client.log_out()` in `try/finally`, Russian error mapping).
- [x] [T2.5] Implement `service.py` and FastAPI router `backend/app/api/source_import.py`, mount in `backend/app/main.py`.
- [x] [T2.6] Write backend test suites: `test_source_import_security.py`, `test_source_import_oauth.py`, `test_source_import_telegram.py`.
- [x] [T2.7] Write `docs/SETUP.md` documenting `TELEGRAM_DISCOVERY_SESSION`, Google OAuth (`youtube.readonly`), Reddit App (`mysubreddits`), and `TELEGRAM_USER_IMPORT_ENABLED`.

## Phase 3: Frontend Types, API, UI Components & Wiring
- [x] [T3.1] Add `013` TypeScript interfaces to `frontend/src/types/api.ts` and API client `frontend/src/api/sourceImportApi.ts`.
- [x] [T3.2] Build `TelegramAccountImportPanel.tsx` (privacy callout, phone → code → 2FA stepper, guest prompt) and update `PlatformSourcePicker.tsx` (YouTube/Reddit OAuth cards, 3-tab Telegram picker, `"Мои подписки (N)"` mode).
- [x] [T3.3] Build `OAuthCallbackPage.tsx` and register `/oauth/callback/:platform` route in `frontend/src/App.tsx`.
- [x] [T3.4] Update `usePlatformDiscovery.ts`, `OnboardingSourcesPage.tsx`, and `SourcesPage.tsx` with capabilities, OAuth redirect/hydration/cleanup, Telegram import, and `GuestRegisterPromptDialog`.
- [x] [T3.5] Add Vitest tests (`TelegramAccountImportPanel.test.tsx`, `OAuthCallbackPage.test.tsx`, and extend `PlatformSourcePicker.test.tsx`).

## Phase 4: Verification, Review & Security Gate
- [x] [T4.1] Run backend checks: `uv run ruff check .` and `uv run pytest`.
- [x] [T4.2] Run frontend checks: `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build`.
- [x] [T4.3] Run independent **`reviewer`** (read-only) on full `feat/013-account-subscription-import` diff against `spec.md`.
- [x] [T4.4] Run independent **`security-auditor`** (read-only) covering OAuth CSRF/PKCE, `return_to` open-redirect, cross-user `import_session_id` isolation, zero logging of PII/secrets, and guaranteed `client.log_out()` + Redis deletion.
