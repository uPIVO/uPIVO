# Auth & CORS API Contracts (003-httponly-jwt-cookie-auth)

## 1. Endpoints

### `POST /api/auth/register` *(unchanged)*
- **Auth**: Public
- **Request**: `{ "email": "user@example.com", "password": "..." }`
- **Response `201`**: `{ "id": 1, "email": "user@example.com", "created_at": "..." }`
- **Cookie**: None (does not issue tokens or set cookies)

### `POST /api/auth/login`
- **Auth**: Public
- **Request**: `{ "email": "user@example.com", "password": "..." }`
- **Response `200`**:
  - JSON body (unchanged shape for non-browser API compatibility):
    ```json
    {
      "token": "<HS256 JWT>",
      "token_type": "bearer",
      "user_id": 1,
      "email": "user@example.com"
    }
    ```
  - Header `Set-Cookie`:
    `upivo_session=<HS256 JWT>; HttpOnly; Max-Age=<AUTH_TOKEN_TTL_SECONDS>; Path=/; SameSite=lax[; Secure]`
    - `Secure` is included when `AUTH_COOKIE_SECURE=true` or (`AUTH_COOKIE_SECURE` is unset and `APP_ENV != "development"`).
- **Errors**: `401` invalid credentials, `422` validation error, `503` unconfigured/weak `AUTH_TOKEN_SECRET`.

### `GET /api/auth/me` *(new)*
- **Auth**: Protected (dual-mode: `HttpOnly` cookie primary, `Authorization: Bearer` fallback)
- **Response `200`**:
  ```json
  {
    "user_id": 1,
    "email": "user@example.com"
  }
  ```
- **Errors**: `401` missing/invalid/expired token or deleted user, `503` unconfigured/weak `AUTH_TOKEN_SECRET`.

### `POST /api/auth/logout` *(new)*
- **Auth**: Public / idempotent (succeeds even without a valid cookie)
- **Response `204`**: Empty body
- **Header `Set-Cookie`**:
  Clears `upivo_session` with matching `Path=/`, `HttpOnly`, `SameSite=<configured>`, and `Secure` (if enabled), `Max-Age=0` / expired timestamp.

## 2. JWT Format (RFC 7519)

- **Header**: `{"alg": "HS256", "typ": "JWT"}`
- **Payload**:
  ```json
  {
    "sub": "1",
    "iat": 1765640000,
    "exp": 1766244800
  }
  ```
- **Validation**:
  - Only `HS256` accepted (`alg: none` and other algorithms rejected → `401`).
  - `sub` must be a string of ASCII digits representing a positive integer (`>= 1`).
  - `iat` and `exp` required; `exp > now`.
  - User `id = int(sub)` must exist in `users`.

## 3. Dual-Mode Precedence

1. Check `request.cookies` for `AUTH_COOKIE_NAME` (default `upivo_session`).
2. If the cookie key is present: validate only the cookie JWT. On failure → `401` immediately (no fallback to `Authorization: Bearer`).
3. If the cookie key is absent: validate `Authorization: Bearer <token>`. On failure or absence → `401`.

## 4. CORS Policy

- **Config**: `CORS_ALLOW_ORIGINS` (comma-separated origins, e.g. `https://app.upivo.ru`).
- **Wildcard rule**: If `*` is present in `CORS_ALLOW_ORIGINS`, application startup fails fast with `ValueError`.
- **Defaults when unset/empty**:
  - `APP_ENV=development`: `["http://localhost:5173", "http://127.0.0.1:5173"]`
  - Any other `APP_ENV`: `[]` (same-origin only)
- **Middleware parameters**:
  - `allow_credentials=True`
  - `allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]`
  - `allow_headers=["Content-Type", "Authorization", "Accept"]`
