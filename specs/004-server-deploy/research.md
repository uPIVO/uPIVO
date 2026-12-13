# Research: One-Command Server Deployment Automation

**Feature**: `004-server-deploy`
**Date**: 2026-12-13

## 1. Deployment CLI Implementation Language

- **Decision**: Python 3.12 script (`deploy/deploy.py`, executable with `#!/usr/bin/env python3`, stdlib only) testable via `pytest`.
- **Rationale**: Both the developer's macOS workstation and the target Ubuntu 24.04 VPS already ship Python 3.12, and the repository already uses Python stdlib for `start.py` and `pytest` for unit tests. Python avoids brittle Bash quoting/escaping around SSH commands, `.env` parsing, secret redaction, and rollback control flow, while enabling thorough local unit tests without live SSH.
- **Alternatives considered**:
  - Pure Bash (`deploy/deploy.sh`): harder to unit-test safely and more error-prone for `.env` validation, dynamic AI provider key checks, and rollback logic.
  - Ansible: powerful for multi-host fleets, but violates YAGNI for a single VPS and adds an extra workstation dependency.

## 2. Reverse Proxy & Frontend Serving

- **Decision**: Multi-stage `frontend/Dockerfile` (`node:22-alpine` build → `caddy:2-alpine` runtime) with `deploy/Caddyfile`, serving the SPA static bundle and reverse-proxying `/api/*`, `/media/*`, `/health`, and `/health/*` to `api:8000` over internal Docker networking on a single configurable host port (`HTTP_PORT`, default `8080`).
- **Rationale**: Combining the Vite production build (`dist/`) and Caddy into a single `web` container eliminates shared static-asset volumes, keeps the runtime image small (~45 MB), provides clean SPA fallback (`try_files {path} /index.html`), and requires only a one-line `Caddyfile` change when attaching a custom domain with automatic Let's Encrypt HTTPS in the future.
- **Alternatives considered**:
  - Separate `frontend` (Nginx) + `proxy` (Caddy) containers: unnecessary extra container and hop for a single-host stack.
  - Host-installed Nginx/Caddy via `apt`: modifies global host state on a shared server and risks colliding with neighboring services.

## 3. Production Compose Structure

- **Decision**: Standalone `docker-compose.prod.yml` with explicit project name `upivo-prod` rather than a merge-override on top of `docker-compose.yml`.
- **Rationale**: Development `docker-compose.yml` publishes `127.0.0.1:5432`, `127.0.0.1:6379`, and `127.0.0.1:8000`, uses dev default passwords (`upivo`), and gates `worker`/`beat` behind `profiles: ["workers"]`. Compose overrides append `ports` lists rather than removing them unless Compose-version-specific `!reset` tags are used. A standalone `docker-compose.prod.yml` guarantees zero published ports for `postgres`, `redis`, and `api`, enforces required secrets (`:?`), sets `restart: unless-stopped` on all long-running services, and starts `worker` and `beat` unconditionally.
- **Alternatives considered**:
  - `docker-compose.yml` + `docker-compose.prod.yml` override: fragile port-removal semantics and risk of inheriting dev defaults.

## 4. Source Delivery & Release Rollback Layout

- **Decision**: Export the resolved remote Git commit locally (`git fetch origin` + `git archive --format=tar <sha>`) and stream it over SSH into `/opt/upivo/releases/<YYYYMMDD-HHMMSS>-<short_sha>`, managed via `/opt/upivo/current` and `/opt/upivo/previous` symlinks (retaining the last 3 releases).
- **Rationale**: Works identically for private and public repositories with zero GitHub credentials stored on the shared VPS, guarantees local uncommitted changes are never deployed, and enables fast, deterministic rollback of application code and containers when post-deploy health checks fail (without destructive `alembic downgrade`).
- **Alternatives considered**:
  - `git clone` / `git fetch` on the VPS with a Deploy Key: leaves repository credentials on a shared server and requires extra one-time GitHub setup.
  - Pre-built images in GHCR: requires CI/CD pipeline and registry authentication, explicitly out of scope for v1.

## 5. Linux Media Volume Permissions & HTTP Cookie Compatibility

- **Decision**:
  1. Create `/var/lib/upivo/media` owned by `appuser:appuser` inside `backend/Dockerfile` so Docker initializes new named volumes with non-root write permissions.
  2. Document and validate `AUTH_COOKIE_SECURE=false` when deploying in HTTP-by-IP mode (`APP_ENV=production` without HTTPS), while preserving `AUTH_COOKIE_SECURE=true` readiness for future HTTPS.
- **Rationale**: Without pre-creating `/var/lib/upivo/media` owned by `appuser`, Docker initializes fresh named volumes on Linux as `root:root`, causing `PermissionError` when `api` or `worker` stores media. Similarly, `backend/app/core/config.py` defaults `effective_auth_cookie_secure` to `True` outside `development`, which would cause browsers to drop `HttpOnly` auth cookies over plain `http://<ip>:8080`.
- **Alternatives considered**:
  - Running backend containers as `root`: violates security best practices and Constitution Principle III/SC-004.
  - Setting `APP_ENV=development` in production: weakens production behavior (e.g., default dev CORS origins).
