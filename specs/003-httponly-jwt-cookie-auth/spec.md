# Feature Specification: HttpOnly JWT Cookie Authentication & Explicit CORS

**Feature Branch**: `feat/httponly-jwt-cookie-auth`

**Created**: 2026-12-13

**Status**: Clarified

**Input**: User description: "Move session token storage from `localStorage` + `Authorization: Bearer` to an `HttpOnly; SameSite=Lax; Secure` cookie, migrate from the custom token format to standard JWT, configure explicit CORS (`allow_origins` instead of `*`) and frontend `withCredentials: true`, preserve `Authorization: Bearer` compatibility for API clients/Swagger, and add stateless logout."

## Clarifications

### Session 2026-12-13

- Q: Which token source takes precedence when both an `HttpOnly` cookie and an `Authorization: Bearer` header are present? → A: `HttpOnly` cookie takes precedence; if the cookie is present but invalid or expired, immediately return `401` without falling back to `Authorization: Bearer` (fail-closed).
- Q: Does the JWT and `HttpOnly` cookie migration affect user registration (`POST /api/auth/register`)? → A: No — registration remains unchanged (creates the user and returns `RegisteredUser` without issuing tokens or setting cookies).
- Q: How should the frontend behave if the initial `GET /api/auth/me` session check fails with a network error or `5xx`? → A: Keep the user out of guest/login redirect and show a connection error state with a "Повторить" (Retry) action that re-runs `GET /api/auth/me`.
- Q: How should the backend handle a wildcard (`*`) or empty CORS `allow_origins` configuration? → A: Fail-fast at startup if `allow_origins` contains `*`; when unset/empty, default to local Vite dev origins (`http://localhost:5173`, `http://127.0.0.1:5173`) in `development` and an empty list (same-origin only) outside `development`.
- Q: What language should Spec Kit artifacts (`spec.md`, `plan.md`, `tasks.md`) use? → A: English, following the project `Language Policy` in `.specify/memory/constitution.md`.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Secure Sign-In & Session Restoration Without JS Token Access (Priority: P1)

A user opens UPIVO, signs in with email and password, and accesses their personal feed, breakdown, favorites, and reactions. The server issues a standard signed JWT in an `HttpOnly` cookie. Frontend JavaScript never stores or reads the token in `localStorage` or `sessionStorage`. When the user reloads any page, the web app restores the session via the server and keeps the user signed in without re-entering credentials.

**Why this priority**: Eliminates token theft via potential XSS vulnerabilities and migrates authentication to standard JWT (RFC 7519).

**Independent Test**: Sign in via the login screen, verify the server sets an `HttpOnly` cookie, confirm no token or session key is written to `localStorage`/`sessionStorage`, verify protected requests succeed, and reload a protected route to confirm the user stays signed in.

**Acceptance Scenarios**:

1. **Given** an unauthenticated user on the sign-in screen, **When** they submit valid email and password, **Then** the server returns the user identity and sets an `HttpOnly` cookie containing a standard signed JWT, and the web app navigates to the feed without writing any token to `localStorage` or `sessionStorage`.
2. **Given** an authenticated user with a valid `HttpOnly` cookie, **When** they reload a protected route (such as `/feed` or `/item/:id`), **Then** the web app calls `GET /api/auth/me`, displays a session-checking loading state without prematurely redirecting to `/login`, and renders the requested route once confirmed.
3. **Given** an authenticated user with a valid `HttpOnly` cookie, **When** they visit a guest-only route (`/` or `/login`), **Then** after session confirmation the app redirects them to `/feed`.
4. **Given** a user whose browser still has a legacy `upivo_session` entry in `localStorage` from an older version, but no valid cookie, **When** they open the app, **Then** the legacy `localStorage` entry does not grant access, is removed, and the user is treated as unauthenticated.
5. **Given** a user opens the app while the backend is temporarily unreachable or returns `5xx` on `GET /api/auth/me`, **When** the startup session check fails, **Then** the app shows a connection error state with a "Повторить" retry button rather than redirecting to `/login`.

---

### User Story 2 - Stateless Sign-Out & Accurate Unauthenticated Handling (Priority: P1)

When a session ends explicitly (sign-out) or expires during active use, both server and client transition cleanly to the unauthenticated state without confusing a first-time guest with an expired session.

**Why this priority**: Client-side JavaScript cannot delete an `HttpOnly` cookie, so a server logout endpoint and a clear distinction between guest visits and expired sessions are required for a complete session lifecycle.

**Independent Test**: Sign in, call sign-out, verify the cookie is cleared and subsequent protected requests return `401`; separately verify first-time guest page load (no "session expired" banner) and mid-session `401` expiration (redirect to `/login` with notice).

**Acceptance Scenarios**:

1. **Given** an authenticated user with an `HttpOnly` cookie, **When** sign-out (`POST /api/auth/logout`) is called, **Then** the server clears the session cookie with matching scope attributes and the web app clears in-memory session and user data.
2. **Given** an unauthenticated guest without a session cookie opens the app, **When** the startup `GET /api/auth/me` returns `401`, **Then** the user stays on the guest route (or is redirected to `/login` from a protected route) without seeing a "Сессия истекла, войдите снова" error message.
3. **Given** an authenticated user working in the app, **When** a protected API request (other than startup `/api/auth/me` or login) returns `401`, **Then** the app clears session and feed state, redirects to `/login`, and displays a session-expired notice.

---

### User Story 3 - Dual-Mode API Compatibility & Explicit CORS (Priority: P2)

Non-browser API clients (Swagger UI, scripts, existing backend tests) continue authenticating with standard JWT via `Authorization: Bearer`, while cross-origin browser requests with cookies work only from explicitly configured origins.

**Why this priority**: Preserves Swagger usability and existing API test workflows while making cookie-based auth safe and functional when frontend and backend are deployed on separate origins.

**Independent Test**: Call a protected endpoint with a JWT in `Authorization: Bearer` (no cookie) and with a JWT in the `HttpOnly` cookie (no header) — both succeed; send CORS requests with credentials from an allowed origin (exact origin echoed + `Access-Control-Allow-Credentials: true`) and from a disallowed origin (no allow-origin header, never `*`).

**Acceptance Scenarios**:

1. **Given** an API client without cookies, **When** it signs in via `POST /api/auth/login` and sends the returned JWT in `Authorization: Bearer`, **Then** all protected user-scoped endpoints accept the request and enforce owner checks.
2. **Given** a browser client on an origin listed in `allow_origins`, **When** it sends a cross-origin request with credentials, **Then** the server responds with that exact origin in `Access-Control-Allow-Origin` and `Access-Control-Allow-Credentials: true`.
3. **Given** a browser client on an origin not listed in `allow_origins`, **When** it sends a cross-origin request with credentials, **Then** the server does not allow that origin and never emits wildcard `*`.

---

### Edge Cases

- **Local development over HTTP**: On `http://localhost:5173` / `http://127.0.0.1`, browsers may reject cookies with `Secure=True`. The `Secure` attribute must be configurable and default to enabled in all environments except `development`.
- **Tampered, unsigned, or legacy tokens**: Tokens using `alg: none`, any algorithm other than `HS256`, invalid signatures, expired `exp`, malformed/non-positive `sub`, or the legacy custom two-part token format are rejected with `401`.
- **Deleted user**: A validly signed, unexpired JWT belonging to a user deleted from the database is rejected with `401`.
- **Unconfigured or weak secret**: Missing, short (<32 chars), or placeholder signing secrets fail closed with `503`.
- **Simultaneous cookie and `Authorization: Bearer` header**: The `HttpOnly` cookie takes precedence. If the cookie is present and invalid or expired, the server immediately returns `401` without falling back to `Authorization: Bearer`.
- **Startup `/api/auth/me` network or `5xx` error**: The frontend displays a connection error state with a "Повторить" retry action instead of redirecting to `/login` or leaving the user stuck on a spinner.
- **Misconfigured CORS (`*` or empty `allow_origins`)**: The backend fails fast at startup if `allow_origins` contains `*`. When `allow_origins` is unset/empty, `development` defaults to local Vite dev origins (`http://localhost:5173`, `http://127.0.0.1:5173`) while non-development environments default to an empty list (same-origin only).
- **Direct navigation / reload on protected URL**: Opening `/feed` or `/item/:id` waits for the startup `GET /api/auth/me` check before deciding whether to redirect to `/login`.
- **Stateless logout**: Deleting the cookie ends the browser session without a server-side revocation list; a token captured outside the browser remains valid until `exp`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST issue and verify authentication tokens in standard JWT format (RFC 7519) signed with `HS256`, containing `sub` (user ID), `iat` (issued-at timestamp), and `exp` (expiration timestamp) claims.
- **FR-002**: During JWT verification, the system MUST allow only `HS256`, reject unsigned tokens (`alg: none`), mismatched algorithms, invalid signatures, expired tokens, malformed `sub` claims, and legacy non-JWT tokens with `401`.
- **FR-003**: On successful login (`POST /api/auth/login`), the system MUST set a session `HttpOnly` cookie with `SameSite=Lax`, `Path=/`, `Max-Age` matching the token TTL, and a configurable `Secure` flag (enabled by default outside `development`).
- **FR-004**: System MUST preserve `POST /api/auth/login` response fields (`user_id`, `email`, `token`, `token_type`) for non-browser clients and support dual-mode authentication: read the JWT from the `HttpOnly` cookie first (if present and invalid/expired, fail closed with `401` without fallback), and fall back to `Authorization: Bearer` only when no session cookie is present.
- **FR-005**: `POST /api/auth/register` MUST remain unchanged (creates the user and returns `RegisteredUser` without issuing tokens or setting cookies).
- **FR-006**: System MUST provide a protected `GET /api/auth/me` endpoint returning the authenticated user's `user_id` and `email` on valid session, and `401` otherwise.
- **FR-007**: System MUST provide an idempotent `POST /api/auth/logout` endpoint that clears the session `HttpOnly` cookie using matching cookie attributes (`path`, `samesite`, `secure`, `httponly`), succeeding even when no cookie is present.
- **FR-008**: Backend MUST configure CORS with an explicit configurable `allow_origins` list and `allow_credentials=true`, failing fast at startup if `*` is present in `allow_origins`; when unset/empty, default to local dev origins (`http://localhost:5173`, `http://127.0.0.1:5173`) in `development` and an empty list (same-origin only) outside `development`.
- **FR-009**: Frontend MUST send API requests with credentials included (`withCredentials: true`) and MUST NOT store, read, or send the authentication token via `localStorage`, `sessionStorage`, or the `Authorization` header.
- **FR-010**: On startup, the frontend MUST asynchronously verify the session via `GET /api/auth/me`, hold route guard decisions until the check settles, treat `401` during startup silently as unauthenticated (no "session expired" error), and display a connection error state with a "Повторить" retry button on network/`5xx` errors.
- **FR-011**: On `401` responses from regular protected API requests (after initialization), the frontend MUST clear in-memory session and user/feed state, redirect to `/login`, and display a session-expired message.
- **FR-012**: Frontend MUST ignore and remove any legacy `upivo_session` key found in `localStorage` during initialization or sign-out so old tokens do not linger after upgrading.
- **FR-013**: Project constitution (`.specify/memory/constitution.md`, Principle III) MUST be updated to reflect standard JWT tokens, dual-mode authentication (`HttpOnly` cookie + `Bearer` fallback), and the auth endpoint set (`/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/me`).

### Key Entities

- **Session JWT**: Standard RFC 7519 `HS256`-signed token carrying `sub` (user ID), `iat`, and `exp`, transported in the `HttpOnly` session cookie (for browsers) or `Authorization: Bearer` header (for API clients).
- **Session Cookie**: Browser cookie configured with `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age` equal to token TTL, and environment-aware `Secure`, inaccessible to client-side JavaScript.
- **In-Memory Session Profile**: Minimal authenticated user state (`userId`, `email`) held exclusively in frontend memory and hydrated on page load via `GET /api/auth/me`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: After web sign-in, 0 session tokens exist in `localStorage` or `sessionStorage`, and `document.cookie` cannot read the session token.
- **SC-002**: 100% of protected user-scoped API routes accept valid JWTs from either the `HttpOnly` cookie or `Authorization: Bearer`, and reject missing, tampered, or expired tokens with `401`.
- **SC-003**: 100% of issued tokens conform to RFC 7519 JWT format (3 dot-separated segments, `alg=HS256`, valid `sub`, `iat`, `exp` claims).
- **SC-004**: Reloading a protected route keeps an authenticated user on that route without flashing `/login`, first-time guests see no false "session expired" notice, and startup network/`5xx` failures render a recoverable retry state.
- **SC-005**: Cross-origin credentialed requests from an allowed origin receive that exact origin plus `Access-Control-Allow-Credentials: true`, disallowed origins receive no allow-origin header, and startup rejects wildcard `*` in `allow_origins`.
- **SC-006**: All backend and frontend automated checks (lint, typecheck, unit, and integration tests) pass with zero failures.

## Assumptions

- Server-side token revocation (Redis blocklist, refresh tokens, rotation) is out of scope for this task: `POST /api/auth/logout` is stateless and deletes the browser cookie.
- Adding a visible "Sign Out" button to the UI screens is not required in this task (none exists in the current Figma screens); however, the frontend logout thunk/action and backend `POST /api/auth/logout` endpoint must be implemented and tested.
- Production frontend and backend will share the same site (same-site), so `SameSite=Lax` works without requiring `SameSite=None` or an extra CSRF token; all `GET` endpoints remain side-effect-free.
- Existing sessions using the legacy non-JWT token format are invalidated once on upgrade and users sign in again.
