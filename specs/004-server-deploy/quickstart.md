# Quickstart & Validation Guide: One-Command Server Deployment

**Feature**: `004-server-deploy`
**Date**: 2026-12-13

## 1. Local Automated Verification (No VPS Required)

Run from repository root (or `.worktrees/004-server-deploy`):

```bash
cd backend
uv run ruff check . ../deploy/deploy.py
uv run pytest tests/test_deploy.py
```

Validate Compose syntax and frontend build locally:

```bash
# From repo root:
docker compose -f docker-compose.prod.yml --env-file .env.prod.example config --quiet
cd frontend && npm run build
```

Dry-run local preflight validation:

```bash
python3 deploy/deploy.py --env-file .env.prod --dry-run
```

## 2. Live VPS Deployment Verification

1. Copy `.env.prod.example` to `.env.prod` (gitignored) and populate required secrets (`POSTGRES_PASSWORD`, `AUTH_TOKEN_SECRET`, AI keys, Telegram credentials, `DEPLOY_HOST`, `DEPLOY_SSH_KEY`, `HTTP_PORT=8080`, `AUTH_COOKIE_SECURE=false`).
2. Run a single command:
   ```bash
   ./deploy/deploy.py
   ```
3. Verify outcomes:
   - Public web UI loads at `http://45.128.119.128:8080/`.
   - API liveness returns 200 at `http://45.128.119.128:8080/health`.
   - DB readiness returns 200 at `http://45.128.119.128:8080/health/db`.
   - User can register/sign in via the browser UI (verifying `HttpOnly` cookie over HTTP) and view API data.
   - Server isolation checks: `stat -c '%a' /opt/upivo/.env` is `600`; `ss -tulnp` shows only `:8080` added for UPIVO while `443`, `25565`, `24454` remain untouched; `postgres`/`redis`/`api` are not bound to public interfaces.
4. Operational checks:
   ```bash
   ./deploy/deploy.py --status
   ```
