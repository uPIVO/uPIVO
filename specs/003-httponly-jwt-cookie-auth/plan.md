# Implementation Plan: HttpOnly JWT Cookie Authentication & Explicit CORS

**Branch**: `feat/httponly-jwt-cookie-auth` | **Date**: 2026-12-13 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/003-httponly-jwt-cookie-auth/spec.md`

## Summary

Migrate UPIVO authentication from a custom HMAC token stored in browser `localStorage` + `Authorization: Bearer` to RFC 7519 `HS256` JWT tokens transported in an `HttpOnly; SameSite=Lax` session cookie (with environment-aware `Secure`), add `GET /api/auth/me` and stateless `POST /api/auth/logout`, enable explicit `CORSMiddleware` (fail-fast on `*`), keep `Authorization: Bearer` fallback on the backend for Swagger/API clients, and switch the React frontend to `withCredentials: true` + async session hydration without storing any token in `localStorage`.

## Technical Context

**Language/Version**: Backend Python 3.12 (`uv`), Frontend TypeScript 5 (`strict: true`) + React 19 + Vite  
**Primary Dependencies**: FastAPI, `PyJWT` (`pyjwt>=2.9,<3`, new dependency), Pydantic Settings, Redux Toolkit, Axios, React Router, Tailwind CSS  
**Storage**: Existing PostgreSQL `users` table (no schema/migration changes); Redis is NOT used for auth/logout (stateless)  
**Testing**: Backend `uv run pytest` + `uv run ruff check .`; Frontend `npm run typecheck` (`tsc --noEmit`), `npm run lint`, `npm test` (`vitest`)  
**Target Platform**: Linux server / Docker (backend), modern mobile & desktop browsers (frontend)  
**Project Type**: Full-stack web application (`backend/` + `frontend/`)  
**Performance Goals**: Zero extra DB/Redis queries beyond existing `db.get(User, user_id)` check on authenticated requests; single `GET /api/auth/me` call on frontend boot  
**Constraints**: Fail-closed auth (`503` on missing/weak secret, `401` on invalid cookie without Bearer fallback), fail-fast CORS startup on `*`, zero tokens in `localStorage`/`sessionStorage`, no Alembic migrations required  
**Scale/Scope**: ~10 backend files, ~12 frontend files + test suites + `.specify/memory/constitution.md` + `.env.example`

## Constitution Check

*GATE: Checked against `.specify/memory/constitution.md`.*

- **I. Shared Data Model & Layer Boundaries**: PASS — no duplication of user/content data; auth stays in `app/auth/`, `app/core/auth.py`, `app/api/auth.py`, `app/services/auth.py`.
- **II. Provider-Neutral Connectors & AI Adapters**: PASS — untouched.
- **III. Security, Auth & Secret Hygiene**: UPDATE REQUIRED (explicitly tracked in `FR-013`) — Principle III currently specifies "HMAC-SHA256 Bearer token" and lists only `registration, login, and health` as public. We will update Principle III in the same PR to specify RFC 7519 `HS256` JWT, dual-mode transport (`HttpOnly` cookie primary + `Authorization: Bearer` fallback), explicit CORS without `*`, and the auth endpoints (`/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/me`).
- **IV. Migration-Driven Schema Evolution**: PASS — no ORM or DB schema changes.
- **V. Verifiable Quality & Honest Failures**: PASS — full backend (`ruff`, `pytest`) and frontend (`typecheck`, `lint`, `vitest`) verification required; new tests for JWT format/tampering, cookie attributes, cookie-over-Bearer fail-closed precedence, `/me`, `/logout`, CORS allow/deny/fail-fast, and frontend async hydration + retry state.
- **VI. Spec-First Simplicity (YAGNI)**: PASS — one minimal standard dependency (`PyJWT`), no Redis blocklist, no refresh-token machinery, no unrequested UI buttons.

## Architecture & Flow

```mermaid
sequenceDiagram
    participant Browser as Frontend (React + Axios)
    participant API as FastAPI (CORSMiddleware + Auth)
    participant DB as PostgreSQL (users)

    Note over Browser,API: 1. App Startup / Page Reload
    Browser->>API: GET /api/auth/me (withCredentials: true, Cookie: upivo_session=<JWT>)
    alt Valid Cookie JWT & User Exists
        API->>DB: get(User, sub)
        API-->>Browser: 200 {user_id, email}
        Browser->>Browser: initStatus="ready", session={userId, email}
    else Missing / Invalid / Expired Cookie
        API-->>Browser: 401 Not authenticated
        Browser->>Browser: initStatus="ready", session=null (no "expired" notice)
    else Network / 5xx Error
        API--xBrowser: Network / 5xx
        Browser->>Browser: initStatus="error" -> Retry button
    end

    Note over Browser,API: 2. Sign In
    Browser->>API: POST /api/auth/login {email, password} (withCredentials: true)
    API->>DB: verify email + scrypt password
    API-->>Browser: 200 {token, token_type, user_id, email} + Set-Cookie: upivo_session=<JWT>; HttpOnly; SameSite=Lax; Path=/; [Secure]
    Browser->>Browser: Store {userId, email} in Redux only (ignore token, clear legacy localStorage)

    Note over Browser,API: 3. Protected Requests & Sign Out
    Browser->>API: GET /api/feed (Cookie sent automatically)
    API-->>Browser: 200 Feed data (or 401 -> sessionExpired -> /login + notice)
    Browser->>API: POST /api/auth/logout (withCredentials: true)
    API-->>Browser: 204 No Content + Set-Cookie: upivo_session=""; Max-Age=0
```

## Project Structure

### Documentation (this feature)

```text
specs/003-httponly-jwt-cookie-auth/
├── spec.md
├── plan.md
├── contracts/
│   └── auth-api.md
├── checklists/
│   └── requirements.md
└── tasks.md             # Created in /speckit-tasks
```

### Source Code (repository paths to create/update)

```text
.specify/memory/
└── constitution.md                          # Update Principle III (JWT + HttpOnly cookie + CORS)

.env.example                                 # Document AUTH_COOKIE_* and CORS_ALLOW_ORIGINS

backend/
├── pyproject.toml                           # Add pyjwt>=2.9,<3 (and update uv.lock)
├── app/
│   ├── auth/
│   │   └── tokens.py                        # Standard RFC 7519 HS256 JWT via PyJWT
│   ├── core/
│   │   ├── config.py                        # auth_cookie_* and cors_allow_origins + fail-fast validation
│   │   └── auth.py                          # Dual-mode get_current_user_id (cookie primary, fail-closed, Bearer fallback) + get_current_user
│   ├── schemas/
│   │   └── auth.py                          # Add CurrentUserResponse
│   ├── api/
│   │   └── auth.py                          # Set cookie on /login, add GET /me & POST /logout
│   └── main.py                              # create_app() factory + CORSMiddleware with explicit origins
└── tests/
    ├── test_auth.py                         # JWT format/claims, Set-Cookie attrs, /me, /logout
    ├── test_api_security.py                 # Cookie auth, cookie-over-Bearer fail-closed, alg:none/legacy rejection
    └── test_cors.py                         # Allowed/disallowed origins, credentials, fail-fast on '*'

frontend/
└── src/
    ├── types/api.ts                         # Remove token from UserSession; add CurrentUserResponse
    ├── api/
    │   ├── client.ts                        # withCredentials: true; remove Bearer header & getToken
    │   ├── authApi.ts                       # Add fetchCurrentUser() and logout()
    │   └── __tests__/client.test.ts         # Verify withCredentials, no Authorization header, 401 handling
    ├── store/
    │   ├── authSlice.ts                     # initStatus, checkSessionThunk, logoutThunk, remove localStorage token persistence, clear legacy key
    │   ├── feedSlice.ts                     # Reset feed on logoutThunk.fulfilled / sessionExpired / logout
    │   ├── selectors.ts                     # Add selectAuthInitStatus, selectAuthInitError
    │   └── __tests__/authSlice.test.ts      # Startup /me (200/401/5xx), legacy localStorage cleanup, logoutThunk, no token in storage
    ├── main.tsx                             # Remove getToken from configureApiClient
    ├── App.tsx                              # Dispatch checkSessionThunk on mount; loading & retry error views before guards
    └── pages/*/__tests__/*.test.tsx         # Update test helpers/fixtures to cookie/in-memory session model
```

## Key Technical Decisions

1. **Standard JWT via `PyJWT` (`HS256`)**:
   - Claims: `{"sub": str(user_id), "iat": issued_at, "exp": issued_at + ttl_seconds}`. `sub` is encoded as a string per RFC 7519 and `PyJWT >= 2.10` validation rules, and parsed strictly back to a positive `int` (`sub.isdigit()` and `>= 1`).
   - Decoding explicitly enforces `algorithms=["HS256"]`, requires `sub`, `iat`, `exp`, and validates `exp > current` (supporting injectable `now` for deterministic unit tests).
   - Legacy two-part tokens, `alg: none`, other algorithms, bad signatures, and malformed claims raise `InvalidTokenError` → `401`.
2. **Cookie Attributes & Environment Safety**:
   - Cookie name: `auth_cookie_name = "upivo_session"`.
   - `httponly=True`, `samesite=settings.auth_cookie_samesite` (default `"lax"`), `path="/"`, `max_age=settings.auth_token_ttl_seconds`.
   - `secure`: explicit `AUTH_COOKIE_SECURE` boolean overrides; when unset (`None`), resolves to `app_env.lower() != "development"`.
   - `POST /api/auth/logout` deletes the cookie with matching `path`, `httponly`, `secure`, `samesite` and returns `204 No Content`.
3. **Dual-Mode Auth Precedence (Fail-Closed)**:
   - `get_current_user_id` inspects `request.cookies.get(settings.auth_cookie_name)` first.
   - If the cookie key is present in `request.cookies` (even empty), it validates only the cookie value and raises `401` on failure — never falling back to `Authorization: Bearer`.
   - Only when the cookie key is absent does it inspect `HTTPBearer(auto_error=False)`.
4. **CORS Configuration & App Factory**:
   - `cors_allow_origins` accepts a comma-separated list of origins in `.env`.
   - `resolved_cors_allow_origins` strips entries, raises `ValueError` immediately if any entry is `"*"`, defaults to `["http://localhost:5173", "http://127.0.0.1:5173"]` when empty in `development`, and `[]` outside `development`.
   - `main.py` exposes `create_app(settings: Settings | None = None) -> FastAPI` (and `app = create_app()`) so CORS tests can instantiate apps with different `Settings` cleanly without module reload hacks.
5. **Frontend Async Hydration & StrictMode Safety**:
   - `App.tsx` dispatches `checkSessionThunk()` on mount and aborts on unmount; `checkSessionThunk` uses `signal` and handles `AbortError` cleanly so React `<StrictMode>` double-mount settles into `'ready'` (or `'error'` on real failure) without leaving stuck `'loading'` state.
   - `checkSessionThunk` passes `skipAuth: true` to `apiRequest`, so a `401` from `/api/auth/me` resolves to `session = null, initStatus = 'ready'` without firing `sessionExpired()` or showing a false notice.
   - Network/`5xx` errors on `/api/auth/me` set `initStatus = 'error'` and render a centered Tailwind error state with a "Повторить" button (≥44px tap target).

## Complexity Tracking

No unjustified complexity or constitution violations. The single new dependency (`PyJWT`) is explicitly required to implement RFC 7519 JWT safely instead of hand-rolling JWT parsing/validation.
