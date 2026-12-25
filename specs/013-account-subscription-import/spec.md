# Feature Specification: Ephemeral Account Subscription Import — YouTube, Reddit & Telegram (Phase 2)

**Feature Branch**: `feat/013-account-subscription-import`
**Created**: 2026-12-25
**Status**: Draft (Pending Approval)
**Phase**: 2 of 2 (depends on `012-source-discovery-and-quota`)

## Intent & Why

Phase 1 (`012-source-discovery-and-quota`) replaces raw URL pasting with a 4-platform picker, search, starter packs, Telegram folder import, and a global 20-source quota. However, users who already follow dozens of channels on YouTube, subreddits on Reddit, and channels in Telegram still have to search for them by name or assemble a Telegram folder manually.

Phase 2 adds **one-click account subscription import** directly inside the Phase 1 picker for **YouTube (Google OAuth)**, **Reddit (Reddit OAuth)**, and **Telegram (one-time MTProto login)**. The user connects their account, immediately sees their real subscriptions as checkboxes inside the existing `ImportCandidate` picker with the same `Выбрано X / 20` quota counter, picks only the sources they want Upivo to track, and clicks Save.

To maximize security, privacy, and speed-to-market, **Phase 2 uses ephemeral (one-time) import**: Upivo does **not** store OAuth refresh tokens or Telegram user sessions in PostgreSQL. Credentials are used solely to fetch the public subscription list, and are immediately revoked/terminated once the list is loaded into a short-lived Redis import session (TTL 15 minutes).

*(Habr is intentionally excluded from account login because Habr provides no public OAuth API for user subscriptions; Habr continues using the Phase 1 catalog + search picker.)*

## Approaches Considered

1. **Approach 1 — Persistent OAuth Account Linking in PostgreSQL**:
   - Store encrypted OAuth `access_token` / `refresh_token` per user in DB, support background token refresh, "Connected as..." badges, and disconnect/revocation flows.
   - *Trade-offs*: Better long-term UX for power users who frequently re-sync subscriptions, but significantly expands security surface (key rotation, encryption at rest, token revocation on account deletion, stricter Google OAuth security assessment).
2. **Approach 2 — Ephemeral One-Time Import via Redis (Selected)**:
   - Exchange OAuth code / complete one-time Telegram login → immediately fetch the user's public subscription list → store **only the normalized `ImportCandidate[]` list** in Redis (TTL 15 min, scoped to `user_id`) → **immediately discard/revoke the OAuth token and call `log_out()` on the temporary Telegram session**.
   - *Why selected*: Delivers the exact same "connect account → pick checkboxes" UX in onboarding and Settings with dramatically lower security risk, zero long-term credential storage in PostgreSQL, and a cleaner upgrade path if persistent linking is added later.

## Goals, Non-Goals & Anti-Goals

### Goals
- Add **"Загрузить мои подписки"** buttons inside the Phase 1 Platform Source Picker for:
  - **YouTube**: Google OAuth2 Authorization Code + PKCE (`https://www.googleapis.com/auth/youtube.readonly`) → fetches subscribed channels (`subscriptions.list(mine=true)`) → populates the checkbox picker.
  - **Reddit**: Reddit OAuth2 Authorization Code (`mysubreddits` scope) → fetches subscribed public subreddits (`GET /subreddits/mine/subscriber`) → populates the checkbox picker.
  - **Telegram**: Optional one-time MTProto login inside the Telegram picker (phone → Telegram login code → optional 2FA cloud password) → fetches subscribed public broadcast channels (`GetDialogs`) → **immediately calls `client.log_out()`** → populates the checkbox picker.
- Display a clear, honest Russian privacy notice before any account connection (especially Telegram): explaining that Upivo reads only the list of public channels/subscriptions, does not read private messages, does not store sessions/passwords, and logs out immediately after fetching the list.
- Enforce that **all account imports require a registered (non-guest) authenticated account** (`users.is_guest == false`). Guests clicking "Загрузить мои подписки" are prompted to register/sign in first (reusing the existing registration dialog).
- Reuse Phase 1's `ImportCandidate` schema, checkbox picker UI, `Выбрано X / 20` quota counter, and `POST /api/users/{user_id}/sources/batch-sync` endpoint unchanged.

### Non-Goals
- Storing OAuth tokens or Telegram sessions in PostgreSQL (strictly forbidden in Phase 2).
- Reading private Telegram channels, private groups, direct messages, or private/unlisted YouTube playlists.
- Replacing the shared server-side scrapers (`TELEGRAM_SESSION`, Arctic Shift, YouTube RSS) with per-user scraping. All ongoing content collection continues via Upivo's shared catalog connectors.
- Adding Habr OAuth (does not exist).

### Anti-Goals (Failure Conditions)
- Leaving a user's temporary Telegram MTProto session active after the channel list is fetched or after an error/timeout (must always `log_out()` and delete from Redis).
- Logging phone numbers, Telegram login codes, 2FA passwords, `StringSession`, or OAuth tokens anywhere in application logs, Celery logs, or error responses.
- Allowing OAuth CSRF or cross-user session hijacking (an `import_session_id` created by user A must return `403`/`404` if accessed by user B).
- Allowing guests (`is_guest = true`) or unauthenticated users to initiate OAuth or Telegram MTProto handshakes.

## User Flows & UX Design

### Flow 1: YouTube & Reddit OAuth Import
1. Authenticated (non-guest) user opens the **YouTube** or **Reddit** picker (from Onboarding or `SourcesPage`).
2. At the top of the picker, a prominent primary card appears:
   - YouTube: `"Загрузить мои подписки YouTube"` (with subtitle: `"Войдите через Google — покажем ваши каналы для выбора. Токен не сохраняем."`).
   - Reddit: `"Загрузить мои сабреддиты Reddit"` (with subtitle: `"Войдите через Reddit — покажем ваши подписки для выбора. Токен не сохраняем."`).
3. Clicking the button calls `POST /api/source-import/{youtube|reddit}/oauth/start`, which returns `{ "authorize_url": "..." }`, and navigates the browser to the provider's consent screen.
4. After the user grants read-only permission on Google/Reddit, the provider redirects to a **frontend callback route** (`/oauth/callback/{youtube|reddit}?code=...&state=...`).
   - *Architect's call*: Routing the OAuth redirect to the SPA and exchanging `code` + `state` via an authenticated `POST /api/source-import/{platform}/oauth/complete` XHR call works identically in both same-origin production (Caddy) and cross-origin local dev (`Vite :5173` + `FastAPI :8000`), and supports both `HttpOnly` cookie and `Authorization: Bearer` auth without cross-site cookie issues.
5. Frontend callback page calls `POST /api/source-import/{youtube|reddit}/oauth/complete` with `{ "code": "...", "state": "..." }`. Backend validates `state` + `user_id` ownership (atomic `GETDEL`), exchanges `code` for `access_token`, fetches up to 200 public subscriptions (paginated), maps them to HMAC-signed `ImportCandidate[]` (marking `already_added: true` and `existing_source_id` for sources already in `user_sources`), stores `ImportCandidate[]` in Redis under `import_session_id` (TTL 15 min), **revokes/discards the OAuth token**, and returns `{ "import_session_id": "...", "return_to": "/onboarding/sources" | "/sources" }`.
6. Frontend navigates to `return_to` with `?import_session=<id>&platform=<platform>`, loads `GET /api/source-import/sessions/{import_session_id}`, and opens the picker directly on the `"Мои подписки (N)"` tab with search/filter inside the imported list and live quota (`Выбрано X / 20`).
7. User checks/unchecks desired channels (up to remaining quota) and clicks `"Готово"` → calls Phase 1 `POST /api/users/{user_id}/sources/batch-sync` → deletes the Redis import session (`DELETE /api/source-import/sessions/{id}`).

### Flow 2: Telegram One-Time MTProto Import
1. Authenticated (non-guest) user opens the **Telegram** picker and sees three clear tabs/options (building on Phase 1):
   - **Поиск и подборки** (Phase 1 default)
   - **Из папки (`addlist`)** (Phase 1)
   - **Из моих подписок** (Phase 2)
2. On the **"Из моих подписок"** tab, before any input field, a clear privacy callout explains:
   - `"Мы временно подключаемся к Telegram только чтобы прочитать список ваших публичных каналов. Личные чаты и группы игнорируются. Сразу после загрузки списка сессия закрывается и удаляется."`
3. Step-by-step interactive flow:
   - **Step A (Phone)**: User enters phone number (`+7...`) → `POST /api/source-import/telegram/start` → backend initiates a temporary Telethon client, sends login code via Telegram, stores encrypted temporary handshake state in Redis (`TTL 5 min`), returns `{ "handshake_id": "..." }`.
   - **Step B (Code)**: User enters the login code from Telegram → `POST /api/source-import/telegram/verify-code` sending `{ "handshake_id": "...", "phone": "+7...", "code": "12345" }` (backend verifies `sha256(phone) == handshake.phone_hash` so plaintext phone is never persisted even in Redis, then passes `phone` to Telethon `client.sign_in`).
     - If account has 2FA enabled: returns `{ "status": "password_required", "password_hint": "..." }` → **Step C (2FA Password)**: `POST /api/source-import/telegram/verify-password`.
     - On successful sign-in: backend fetches dialogs (`iter_dialogs` / `GetDialogs`), filters strictly to **public broadcast channels** (`Channel` with `broadcast=True` and non-empty `username`), **immediately calls `await client.log_out()`** in a `try/finally` block, deletes the encrypted handshake state from Redis, saves `ImportCandidate[]` in Redis under `import_session_id` (TTL 15 min), and returns `{ "status": "completed", "import_session_id": "...", "channels_count": N, "skipped_non_channel_count": M }`.
4. Frontend switches to the checkbox picker populated from `import_session_id`, where the user picks channels within the 20-source quota and saves via `batch-sync`.

### Flow 3: Guest User Guard
- If `isGuest` (or `users.is_guest == true`), clicking `"Загрузить мои подписки"` on YouTube, Reddit, or Telegram opens the existing registration prompt dialog (`GuestRegisterPromptDialog`) explaining: `"Чтобы загрузить подписки из вашего аккаунта, сначала создайте аккаунт Upivo — это займёт 20 секунд."`

## Backend Architecture & Security Design

### 1. Ephemeral Redis Storage Model
Two strictly separated Redis namespaces (zero PostgreSQL tables added):
- **`import_candidates:{import_session_id}`** (TTL: `900s` / 15 min):
  - Stores `{ "user_id": int, "platform": str, "candidates": ImportCandidate[], "skipped_count": int }`.
  - Contains **zero secrets or tokens** — only public channel/subreddit metadata.
  - Every `GET` / `DELETE` checks `payload.user_id == current_user.id` (returns `404` on mismatch to avoid ID enumeration).
- **`oauth_state:{state_nonce}`** (TTL: `600s` / 10 min):
  - Stores `{ "user_id": int, "platform": str, "code_verifier": str, "return_to": str }` (validated relative frontend path only, preventing open redirects).
  - Consumed once (atomic `GETDEL`) on callback.
- **`tg_handshake:{handshake_id}`** (TTL: `300s` / 5 min):
  - Stores Fernet-encrypted (key derived via HKDF from `AUTH_TOKEN_SECRET`) `{ "user_id": int, "phone_hash": str, "phone_code_hash": str, "string_session": str, "attempts": int }`.
  - Max 3 verification attempts; deleted immediately on completion, max attempts, cancellation, or timeout.
  - Background/cleanup guarantee: any successful sign-in MUST execute `await client.log_out()` inside `try/finally` before returning; if `log_out()` fails due to network glitch, retry once and log a redacted warning (never logging session/phone).

### 2. API Endpoints (`backend/app/api/source_import.py`, prefix `/api/source-import`)
All endpoints require authenticated **non-guest** user (`require_registered_user` dependency: 401 if unauthenticated, 403 with code `GUEST_NOT_ALLOWED` if `user.is_guest == true`).

- `POST /api/source-import/{platform}/oauth/start` (`platform` in `youtube`, `reddit`)
  - Body: `{ "return_to": "/onboarding/sources" | "/sources" }` (strict allowlist of internal frontend routes).
  - Rate limit: 10 req/hour per user.
  - Returns `{ "authorize_url": str }`.
- `POST /api/source-import/{platform}/oauth/complete` (`platform` in `youtube`, `reddit`)
  - Body: `{ "code": str, "state": str }` (authenticated XHR from frontend `/oauth/callback/{platform}` route).
  - Verifies `state` via atomic `GETDEL` on `oauth_state:{state}` AND verifies `state.user_id == current_user.id`.
  - Fetches subscriptions (YouTube Data API v3 `subscriptions.list`, capped at 200 items / 4 pages; Reddit OAuth `https://oauth.reddit.com/subreddits/mine/subscriber`, capped at 200 items / 2 pages, NSFW filtered out by default).
  - Signs each candidate with `candidate_token` (scoped to `user_id`), saves to `import_candidates:{import_session_id}` (TTL 15 min), attempts best-effort OAuth token revocation (`https://oauth2.googleapis.com/revoke` / `https://www.reddit.com/api/v1/revoke_token`), discards token from memory, and returns `{ "import_session_id": str, "return_to": str }`.
  - *(Note: user denial `error=access_denied` is handled directly on the frontend `/oauth/callback/{platform}` route, redirecting back to `return_to` with a Russian cancellation banner without calling `/complete`.)*
- `POST /api/source-import/telegram/start`
  - Body: `{ "phone": "+7..." }`
  - Rate limit: 3 attempts per hour per user (strict anti-abuse & Telegram FloodWait protection).
  - Returns `{ "handshake_id": str }`.
- `POST /api/source-import/telegram/verify-code`
  - Body: `{ "handshake_id": str, "phone": "+7...", "code": "12345" }` (verifies `sha256(phone) == handshake.phone_hash` before calling Telethon `sign_in`; plaintext phone is never stored in Redis).
  - Returns `{ "status": "completed", "import_session_id": str, "channels_count": int, "skipped_non_channel_count": int }` OR `{ "status": "password_required", "password_hint": str | null }`.
- `POST /api/source-import/telegram/verify-password`
  - Body: `{ "handshake_id": str, "password": "..." }`
  - Returns `{ "status": "completed", "import_session_id": str, "channels_count": int, "skipped_non_channel_count": int }`.
- `POST /api/source-import/telegram/cancel`
  - Body: `{ "handshake_id": str }` — deletes handshake from Redis immediately.
- `GET /api/source-import/sessions/{import_session_id}`
  - Returns `{ "platform": str, "candidates": ImportCandidate[], "skipped_count": int, "expires_in_seconds": int }`.
- `DELETE /api/source-import/sessions/{import_session_id}`
  - Immediately deletes the Redis candidate list after user saves or cancels.

### 3. Environment Variables & Feature Flags
Each import provider MUST be independently toggleable so the app degrades gracefully if credentials are not yet configured in a given environment:
- `YOUTUBE_OAUTH_CLIENT_ID`, `YOUTUBE_OAUTH_CLIENT_SECRET`, `YOUTUBE_OAUTH_REDIRECT_URI`
- `REDDIT_OAUTH_CLIENT_ID`, `REDDIT_OAUTH_CLIENT_SECRET`, `REDDIT_OAUTH_REDIRECT_URI`, `REDDIT_OAUTH_USER_AGENT`
- `TELEGRAM_USER_IMPORT_ENABLED: bool = False` (reuses `TELEGRAM_API_ID` / `TELEGRAM_API_HASH`, disabled by default until explicitly enabled in env)
- New capability endpoint `GET /api/source-import/capabilities` (authenticated) returns `{ "youtube_oauth": bool, "reddit_oauth": bool, "telegram_mtproto": bool }` so the frontend hides or disables unconfigured buttons cleanly instead of showing broken flows.

### 4. Error Handling (Russian User-Facing Messages)
- OAuth cancelled by user → `"Подключение отменено. Вы можете выбрать каналы через поиск или подборки."`
- Google/Reddit API quota or temporary error → `"Не удалось получить подписки с {YouTube/Reddit}. Попробуйте через пару минут или воспользуйтесь поиском."`
- Telegram invalid code / expired code / wrong 2FA password → specific Russian messages (`"Неверный код подтверждения"`, `"Срок действия кода истёк, запросите новый"`, `"Неверный облачный пароль Telegram"`).
- Telegram `FloodWaitError` → `"Telegram временно ограничил попытки входа. Попробуйте через {N} мин или импортируйте папку."`
- Empty public subscriptions (e.g., user has 0 public channels or all are private/groups) → `"Не найдено публичных каналов для импорта. Вы можете найти нужные через поиск."`

## Constraints & Constitution Compliance

- **Principle I (Shared Data Model)**: Zero per-user duplication; selected candidates attach via Phase 1 `batch-sync` into shared `sources` + `user_sources`.
- **Principle II (Provider-Neutral)**: Each account import provider implements a clean interface under `backend/app/services/source_import/` and executes all external network calls outside DB transactions.
- **Principle III (Security, Auth & Secret Hygiene)**:
  - **Zero new public routes**: All `/api/source-import/*` routes require authenticated non-guest users; OAuth callbacks rely on `HttpOnly; SameSite=Lax` cookie + `state` nonce owner binding.
  - Secrets (`client_secret`, `access_token`, `StringSession`, phone numbers, codes, 2FA passwords) MUST NEVER be logged, committed, or persisted in PostgreSQL.
  - Explicit `return_to` allowlist prevents open-redirect vulnerabilities on OAuth callback.
- **Principle IV (Migrations)**: Zero DB schema migrations required.
- **Principle V (Verification)**: Unit and integration tests MUST mock external Google/Reddit/Telethon APIs cleanly, verify `client.log_out()` is called on both success and failure paths, verify Redis cleanup, verify `403` for guests and cross-user session access, and pass `uv run ruff check .` + `uv run pytest` + frontend lint/typecheck/Vitest.

## What Is Left to the Builder

- External app registration steps documented in `docs/SETUP.md` (Google Cloud Console OAuth consent screen for `youtube.readonly`, Reddit App registration for `mysubreddits`).
- Exact HKDF salt/info strings for Fernet encryption of `tg_handshake:{id}` in Redis.
- Whether YouTube/Reddit OAuth uses full-page redirect or popup + `postMessage` (full-page redirect with `SameSite=Lax` cookie is strongly preferred for mobile browsers and 390px webviews; popup is optional).
- Pagination cap tuning (default 200 subscriptions per import; if user has >200, show a note `"Показаны первые 200 подписок"`).

## Implementation Workflow, Skills & Subagent Orchestration

Do **not** implement this phase in a single solo pass. Execute on a dedicated git branch (`feat/013-account-subscription-import`) branched after `012` is merged, using explicit role separation across subagents and skills:

1. **Planning & Reconnaissance**:
   - Invoke `superpowers:writing-plans` to produce an atomic task plan (`specs/013-account-subscription-import/plan.md` & `tasks.md`).
   - Use **`researcher`** (read-only) + `context7-mcp` to verify Google YouTube Data API v3 OAuth2 PKCE, Reddit OAuth2 (`mysubreddits`), and Telethon `sign_in` / `log_out` edge cases (`SessionPasswordNeededError`, `FloodWaitError`, `PhoneCodeInvalidError`).
2. **Separated Implementation** (`subagent-driven-development`, `karpathy-guidelines`, `test-driven-development`):
   - **`executor`** (backend OAuth & Telegram MTProto): `/api/source-import/*` endpoints, `require_registered_user` guard, Redis ephemeral candidate sessions & HKDF/Fernet encrypted `tg_handshake` with `phone_hash` check, guaranteed `client.log_out()` in `try/finally`, capability flags, and full pytest suite with mocked external APIs.
   - **`ui-designer`** (frontend UI, using `modern-web-guidance` + `ui-ux-pro-max`): "Загрузить мои подписки" cards inside the Phase 1 picker, Telegram 3-tab picker with transparent privacy callout and phone → code → 2FA stepper, `/oauth/callback/{platform}` loading/error view, and guest registration guard.
   - **`executor`** (frontend wiring): OAuth redirect/complete flow, Telegram handshake API calls, Vitest tests.
3. **Independent Verification & Mandatory Security Gate** (`verification-before-completion`):
   - **`reviewer`** (read-only): review full diff against this spec, verifying zero leftover sessions/tokens and clean reuse of Phase 1 `batch-sync`.
   - **`security-auditor`** (read-only, using `security-review`): mandatory pre-merge OWASP & PII/152-ФЗ audit covering OAuth CSRF/PKCE, `return_to` open-redirect protection, cross-user `import_session_id` isolation, zero logging of phones/codes/passwords/tokens, and guaranteed `client.log_out()` + Redis deletion on all error paths.
   - **E2E cycle**: **`playwright-test-planner`** → review test plan → **`playwright-test-generator`** (+ **`playwright-test-healer`** if needed) covering mocked OAuth callback, Telegram stepper, guest-block prompt, and 20-source quota enforcement.
   - Before merge/commit: run `uv run ruff check .`, `uv run pytest`, frontend lint/typecheck/Vitest, and attach real command output.

