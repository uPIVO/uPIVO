# Ephemeral Account Subscription Import Implementation Plan

> **For agentic workers:** Use role-separated execution (`executor`, `ui-designer`, `reviewer`, `security-auditor`) on branch `feat/013-account-subscription-import` (branched from `feat/012-source-discovery-and-quota`). Steps use checkbox (`- [ ]`) syntax for tracking in `tasks.md`.

**Goal:** Add one-click ephemeral account subscription import inside the Phase 1 `PlatformSourcePicker` for YouTube (Google OAuth2 + PKCE), Reddit (OAuth2), and Telegram (one-time MTProto login with guaranteed `client.log_out()`), storing only normalized `ImportCandidate[]` in short-lived Redis sessions (TTL 15 min) with zero credential storage in PostgreSQL.

**Architecture:**
- **Backend** adds `backend/app/services/source_import/` (`crypto.py`, `sessions.py`, `oauth_providers.py`, `telegram_import.py`, `service.py`), Pydantic schemas `backend/app/schemas/source_import.py`, and FastAPI router `backend/app/api/source_import.py` mounted at `/api/source-import`.
- All `/api/source-import/*` endpoints require an authenticated **non-guest** user (`require_registered_user`: `401` unauthenticated, `403` `GUEST_NOT_ALLOWED` if `is_guest=True`). Zero new public routes, zero DB migrations.
- **Frontend** adds `src/api/sourceImportApi.ts`, `src/pages/OAuthCallbackPage/OAuthCallbackPage.tsx` (route `/oauth/callback/:platform`), `src/components/SourceDiscovery/TelegramAccountImportPanel.tsx`, and integrates `"Загрузить мои подписки"` cards, capability flags, 3-tab Telegram picker, `import_session` auto-open, and `GuestRegisterPromptDialog` into `PlatformSourcePicker`, `usePlatformDiscovery`, `OnboardingSourcesPage`, and `SourcesPage`.
- **Phase 1 remaining risk cleanup**: also add `docs/SETUP.md` documentation for Google/Reddit OAuth & `TELEGRAM_DISCOVERY_SESSION`, and wire `GuestRegisterPromptDialog` cleanly for both `012` folder import and `013` account import.

**Tech Stack:** Python 3.12, `uv`, FastAPI, Redis (`GETDEL`, TTL), `cryptography` (HKDF + Fernet), `safe_http.py`, Telethon (`StringSession`, `log_out()`), React + TS + RTK + Tailwind v4 / `shadcn/ui` + Vitest.

**Spec:** `specs/013-account-subscription-import/spec.md`

## Global Constraints

- Dedicated branch: `feat/013-account-subscription-import`.
- **Zero PostgreSQL migrations** and **zero storage of OAuth tokens / Telegram sessions / phone numbers / codes / 2FA passwords in PostgreSQL**.
- **Zero new public routes**: every `/api/source-import/*` endpoint requires `require_registered_user` (`401` unauthenticated, `403` `code: "GUEST_NOT_ALLOWED"` for `user.is_guest == True`).
- Redis namespaces strictly separated:
  - `import_candidates:{import_session_id}` (TTL `900s` / 15 min) — zero secrets, scoped to `user_id` (`404` on owner mismatch).
  - `oauth_state:{state_nonce}` (TTL `600s` / 10 min) — atomic `GETDEL`, `user_id` ownership check, strict `return_to` allowlist (`{"/onboarding/sources", "/sources"}`).
  - `tg_handshake:{handshake_id}` (TTL `300s` / 5 min) — Fernet-encrypted with key derived via HKDF-SHA256 from `AUTH_TOKEN_SECRET`, stores `phone_hash` (`sha256(phone)`), never plaintext phone; max 3 verification attempts.
- **Guaranteed `client.log_out()`** inside `try/finally` after Telegram sign-in (success or error during dialog fetch); retry once on transient network error and log a redacted warning (never phone/code/password/session).
- **Zero secret/PII logging**: never log phone numbers, Telegram codes, 2FA passwords, `StringSession`, or OAuth tokens.
- Reuse Phase 1 `ImportCandidate`, `candidate_token` (scoped to `str(user_id)`), `Выбрано X / 20` quota, and `POST /api/users/{user_id}/sources/batch-sync` unchanged.
- Independently toggleable providers via `GET /api/source-import/capabilities` (`youtube_oauth`, `reddit_oauth`, `telegram_mtproto`).

## Review Focus

1. **Cross-user `import_session_id` / `oauth_state` / `handshake_id` access**: User B trying to read/delete/complete User A's session must receive `404` (or `403`/`404` without leaking existence) and state must remain unconsumed/deleted safely.
2. **Guaranteed `client.log_out()` on error**: If `iter_dialogs()` raises an exception after successful Telegram `sign_in`, `client.log_out()` MUST still run and `tg_handshake` MUST be deleted from Redis.
3. **Open redirect via `return_to`**: Passing `https://evil.com` or `//evil.com` or `/feed` to `oauth/start` must be rejected with `422`.
4. **Guest blocked everywhere**: Users with `is_guest=True` calling any `/api/source-import/*` endpoint must get `403` with `code: "GUEST_NOT_ALLOWED"`; on the frontend, clicking import opens `GuestRegisterPromptDialog`.
5. **Phone hash mismatch & max attempts**: Submitting a different phone in `verify-code` or exceeding 3 invalid code attempts must fail cleanly and delete `tg_handshake` from Redis after 3 attempts.

## File Structure

### Backend (Create)
- `backend/app/schemas/source_import.py` — Pydantic v2 schemas for capabilities, OAuth start/complete, Telegram start/verify-code/verify-password/cancel, import session response.
- `backend/app/services/source_import/__init__.py`
- `backend/app/services/source_import/crypto.py` — HKDF-SHA256 → Fernet encryption/decryption for `tg_handshake`, `hash_phone(phone)`, PKCE `generate_pkce_pair()`.
- `backend/app/services/source_import/sessions.py` — Redis ephemeral storage helpers for `import_candidates`, `oauth_state` (with atomic `GETDEL`), and encrypted `tg_handshake` (with attempt counter & cleanup).
- `backend/app/services/source_import/oauth_providers.py` — YouTube OAuth2 (PKCE, `subscriptions.list` max 200 items / 4 pages, token revoke) & Reddit OAuth2 (`mysubreddits`, max 200 items / 2 pages, NSFW filter, token revoke) using `safe_fetch_bounded` / `httpx` with bounded timeout & size.
- `backend/app/services/source_import/telegram_import.py` — one-time Telethon MTProto handshake (`start`, `verify_code`, `verify_password`, `cancel`), strict `011` public broadcast channel filter, guaranteed `client.log_out()` in `try/finally`, Russian error mapping (`PhoneCodeInvalidError`, `PhoneCodeExpiredError`, `PasswordHashInvalidError`, `FloodWaitError`).
- `backend/app/services/source_import/service.py` — capability flags, orchestrating OAuth/Telegram imports into HMAC-signed `ImportCandidate[]` (marking `already_added` / `existing_source_id`).
- `backend/app/api/source_import.py` — FastAPI router mounted at `/api/source-import` with `require_registered_user`.
- `backend/tests/test_source_import_security.py` — crypto/PKCE/phone_hash/return_to allowlist/guest guard/cross-user isolation tests.
- `backend/tests/test_source_import_oauth.py` — mocked YouTube & Reddit OAuth start/complete/revoke/pagination/error tests.
- `backend/tests/test_source_import_telegram.py` — mocked Telethon start/verify-code/2FA/cancel/log_out-on-error/non-channel filtering/FloodWait tests.
- `docs/SETUP.md` — setup guide for `TELEGRAM_DISCOVERY_SESSION`, Google OAuth (`youtube.readonly`), Reddit App (`mysubreddits`), and `TELEGRAM_USER_IMPORT_ENABLED`.

### Backend (Modify)
- `backend/pyproject.toml` — add `cryptography>=42,<47`.
- `backend/app/core/config.py` — add OAuth & `telegram_user_import_enabled` settings (`youtube_oauth_*`, `reddit_oauth_*`, `telegram_user_import_enabled: bool = False`, rate limits).
- `backend/app/core/auth.py` — add `require_registered_user` dependency (`401` unauthenticated, `403` `GUEST_NOT_ALLOWED` if `is_guest`).
- `backend/app/main.py` — include `source_import.router`.

### Frontend (Create)
- `frontend/src/api/sourceImportApi.ts` — typed API client for `/api/source-import/*`.
- `frontend/src/components/SourceDiscovery/TelegramAccountImportPanel.tsx` — privacy callout + phone → code → 2FA stepper + guest prompt.
- `frontend/src/pages/OAuthCallbackPage/OAuthCallbackPage.tsx` — `/oauth/callback/:platform` handling `access_denied`, calling `/oauth/complete`, redirecting to `return_to?import_session=...&platform=...`.
- `frontend/src/pages/OAuthCallbackPage/__tests__/OAuthCallbackPage.test.tsx`
- `frontend/src/components/SourceDiscovery/__tests__/TelegramAccountImportPanel.test.tsx`

### Frontend (Modify)
- `frontend/src/types/api.ts` — add `SourceImportCapabilities`, `OAuthStartResponse`, `OAuthCompleteResponse`, `TelegramImportStartResponse`, `TelegramImportVerifyResponse`, `ImportSessionResponse`.
- `frontend/src/components/SourceDiscovery/PlatformSourcePicker.tsx` — add `"Загрузить мои подписки"` card for YouTube/Reddit (capability-aware + guest guard), 3-tab Telegram picker (`Поиск и подборки` | `Из папки` | `Из моих подписок`), `"Мои подписки (N)"` view when `importSession` is loaded, and `>200` hint.
- `frontend/src/components/SourceDiscovery/index.ts` — export `TelegramAccountImportPanel`.
- `frontend/src/hooks/usePlatformDiscovery.ts` — load capabilities, start OAuth, handle `import_session` query param hydration/cleanup (`DELETE /api/source-import/sessions/{id}` after save or cancel), Telegram import session callback.
- `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx` — wire `capabilities`, OAuth, Telegram import, `import_session` URL query param, and `GuestRegisterPromptDialog`.
- `frontend/src/pages/SourcesPage/SourcesPage.tsx` — same wiring.
- `frontend/src/App.tsx` — add route `/oauth/callback/:platform`.
