# Tasks: HttpOnly JWT Cookie Authentication & Explicit CORS

**Input**: Design documents from `/specs/003-httponly-jwt-cookie-auth/`
**Prerequisites**: [spec.md](./spec.md), [plan.md](./plan.md), [contracts/auth-api.md](./contracts/auth-api.md)

## Execution Strategy & Batching

Tasks are grouped into two sequential, non-overlapping batches in worktree `/Users/denis/workspace/uPIVO/.worktrees/httponly-jwt-cookie-auth` (branch `feat/httponly-jwt-cookie-auth`), producing clean, atomic commits:

- **Batch 1 (Backend + Config + Constitution)**: `T001`–`T007` — JWT migration, `HttpOnly` cookie auth, `/api/auth/me`, `/api/auth/logout`, explicit `CORSMiddleware`, constitution & `.env.example` updates, and backend test suite verification.
- **Batch 2 (Frontend + Frontend Tests)**: `T008`–`T011` — `withCredentials: true`, removal of `localStorage` token storage & `Authorization` header, async startup `/api/auth/me` hydration + retry UI, `logoutThunk`, and frontend test/typecheck/lint/build verification.

---

## Batch 1: Backend Auth, JWT, CORS & Constitution

- [X] **T001** Update `.specify/memory/constitution.md` (Principle III: RFC 7519 `HS256` JWT, dual-mode `HttpOnly` cookie + `Bearer` fallback, explicit CORS without `*`, auth endpoints) and `.env.example` (document `AUTH_COOKIE_NAME`, `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE`, `CORS_ALLOW_ORIGINS`).
- [X] **T002** Add `pyjwt>=2.9,<3` to `backend/pyproject.toml`, sync `backend/uv.lock`, and rewrite `backend/app/auth/tokens.py` to issue and verify standard RFC 7519 `HS256` JWTs (`sub` as string user ID, `iat`, `exp`) while rejecting `alg: none`, non-`HS256`, malformed `sub`, expired tokens, and legacy two-part tokens with `InvalidTokenError`.
- [X] **T003** Add `auth_cookie_name`, `auth_cookie_secure`, `auth_cookie_samesite`, and `cors_allow_origins` settings plus `effective_auth_cookie_secure` and `resolved_cors_allow_origins` (fail-fast `ValueError` on `*`, dev default `http://localhost:5173,http://127.0.0.1:5173`, empty outside `development`) in `backend/app/core/config.py`.
- [X] **T004** Update `backend/app/core/auth.py` to support dual-mode authentication in `get_current_user_id` (`HttpOnly` cookie primary, fail-closed `401` if cookie is present and invalid/expired without falling back to `Authorization: Bearer`, `Bearer` fallback only when cookie is absent) and add `get_current_user` dependency.
- [X] **T005** Add `CurrentUserResponse` in `backend/app/schemas/auth.py` and update `backend/app/api/auth.py`: set `HttpOnly` session cookie on `POST /api/auth/login` (keeping JSON response fields), add `GET /api/auth/me`, and add idempotent `POST /api/auth/logout` (`204 No Content`, clearing cookie with matching attributes). Keep `POST /api/auth/register` unchanged.
- [X] **T006** Refactor `backend/app/main.py` to expose `create_app(settings: Settings | None = None) -> FastAPI` (keeping module-level `app = create_app()`) and attach `CORSMiddleware` with `allow_origins=settings.resolved_cors_allow_origins`, `allow_credentials=True`, explicit methods/headers.
- [X] **T007** Update `backend/tests/test_auth.py` and `backend/tests/test_api_security.py`, and add `backend/tests/test_cors.py` to cover: JWT format/claims/`alg:none`/legacy rejection, `Set-Cookie` attributes (dev vs prod `Secure`), `GET /api/auth/me`, `POST /api/auth/logout`, cookie auth across protected routes, cookie-over-Bearer fail-closed precedence, CORS allowed/disallowed origins + `Access-Control-Allow-Credentials: true`, and startup fail-fast on `*`. Run `uv run ruff check .` and `uv run pytest`.

---

## Batch 2: Frontend Cookie Auth & Async Session Hydration

- [X] **T008** Update `frontend/src/types/api.ts` (remove `token` from `UserSession`, add `CurrentUserResponse`), `frontend/src/api/client.ts` (enable `withCredentials: true`, remove `getToken` and `Authorization: Bearer` header injection), and `frontend/src/api/authApi.ts` (add `fetchCurrentUser(signal?)` and `logout()`).
- [X] **T009** Update `frontend/src/store/authSlice.ts` (`initStatus: 'idle' | 'loading' | 'ready' | 'error'`, `initError`, `checkSessionThunk` calling `GET /api/auth/me` with `skipAuth: true` and StrictMode-safe abort handling, `logoutThunk` calling `POST /api/auth/logout`, remove `localStorage` token persistence, clear legacy `upivo_session` key), `frontend/src/store/feedSlice.ts` (reset feed on `logoutThunk.fulfilled`), `frontend/src/store/selectors.ts` (`selectAuthInitStatus`, `selectAuthInitError`), and `frontend/src/main.tsx` (remove `getToken` from `configureApiClient`).
- [X] **T010** Update `frontend/src/App.tsx` to dispatch `checkSessionThunk()` on mount (with `promise.abort()` cleanup), render a loading view while `initStatus` is `'idle'`/`'loading'`, render a connection error state with a «Повторить» retry button (≥44px tap target) when `initStatus === 'error'`, and evaluate `RequireAuth`/`GuestOnly` only when `initStatus === 'ready'`.
- [X] **T011** Update existing frontend tests (`client.test.ts`, `authSlice.test.ts`, `feedSlice.test.ts`, `LoginPage.test.tsx`, `FeedPage.test.tsx`, `BreakdownPage.test.tsx`, `ReaderPage.test.tsx`) and add tests for `App.tsx` startup hydration (`200`, `401` silent guest without notice, network/`5xx` + Retry button), zero tokens in `localStorage`/`sessionStorage`, legacy `upivo_session` removal, `withCredentials: true`, and `logoutThunk`. Run `npm run typecheck`, `npm run lint`, `npm test`, and `npm run build`.
