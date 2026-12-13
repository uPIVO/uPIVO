---
description: "Actionable task list for 004-server-deploy implementation"
---

# Tasks: One-Command Server Deployment Automation

**Input**: Design documents from `/specs/004-server-deploy/`
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/cli-contract.md`, `quickstart.md`

**Tests**: Unit tests for `deploy/deploy.py` are included in `backend/tests/test_deploy.py` to validate preflight checks, secret hygiene, version selection, and rollback logic without live SSH.

## Phase 1: Setup (Shared Infrastructure & Secret Templates)

**Purpose**: Prepare ignore rules, production environment template, and media storage permissions.

- [x] T001 Update `.gitignore` to allow `.env.prod.example` (`!.env.prod.example`) while keeping `.env.prod` ignored
- [x] T002 [P] Create secret-free production environment template in `.env.prod.example` covering all fields defined in `data-model.md` (`Deployment Configuration Profile`: `DEPLOY_HOST`, `DEPLOY_SSH_KEY`, `DEPLOY_DIR`, `DEPLOY_PORT`, `APP_ENV`, `HTTP_PORT=8080`, `AUTH_COOKIE_SECURE=false`, `AUTH_COOKIE_SAMESITE=lax`, `POSTGRES_*`, `AUTH_TOKEN_SECRET`, `SCHEDULED_PIPELINE_ENABLED=true`, AI provider keys, and Telegram variables)
- [x] T003 [P] Fix non-root media storage permissions in `backend/Dockerfile` by creating `/var/lib/upivo/media` and setting `appuser:appuser` ownership alongside `/workspace`

---

## Phase 2: Foundational (Containers & Reverse Proxy Stack)

**Purpose**: Build the isolated production container stack (`upivo-prod`) before implementing CLI automation.

- [x] T004 [P] Create `frontend/.dockerignore` excluding `node_modules`, `dist`, `.git`, and local logs/caches
- [x] T005 [P] Create `deploy/Caddyfile` listening on `:8080` (HTTP-only), reverse-proxying `/api/*`, `/media/*`, `/health`, and `/health/*` to `api:8000`, serving SPA static assets from `/srv/www` with `try_files {path} /index.html`, and adding baseline security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`)
- [x] T006 Create multi-stage `frontend/Dockerfile` (`node:22-alpine` running `npm ci && npm run build` → `caddy:2-alpine` copying `/app/dist` to `/srv/www` and `deploy/Caddyfile` to `/etc/caddy/Caddyfile`)
- [x] T007 Create standalone `docker-compose.prod.yml` (`name: upivo-prod`) defining `postgres`, `redis`, `migrate`, `api` (with `--proxy-headers --forwarded-allow-ips *`), `worker`, `beat`, and `web` (publishing only `${HTTP_PORT:-8080}:8080`, zero published ports for internal services, required secrets via `:?`, `restart: unless-stopped` on long-running services, `restart: "no"` on `migrate`, named volumes `postgres-data` and `media-data`)

**Checkpoint**: Production container stack builds and passes `docker compose -f docker-compose.prod.yml --env-file .env.prod.example config --quiet`.

---

## Phase 3: User Story 1 & User Story 2 — One-Command Deploy, Host Isolation & Secret Hygiene (Priority: P1) 🎯 MVP

**Goal**: Implement the single-command Python CLI (`deploy/deploy.py`) with strict local preflight validation, idempotent VPS bootstrap (Docker + conditional `ufw` allow), release upload, atomic `.env` sync (`0600`), and live health verification.

**Independent Test**: Run `pytest backend/tests/test_deploy.py` covering preflight validation, secret redaction, port conflict rejection, and bootstrap/rollout SSH orchestration; run `python3 deploy/deploy.py --env-file .env.prod --dry-run`.

- [x] T008 [US1] [US2] Implement `.env.prod` parser, secret-redacting validator, and control-plane key stripper in `deploy/deploy.py` enforcing all constraints in `data-model.md` (`Deployment Configuration Profile`: `POSTGRES_PASSWORD`, `AUTH_TOKEN_SECRET`, `HTTP_PORT`, `AUTH_COOKIE_SECURE`, `SCHEDULED_PIPELINE_ENABLED`, dynamic active AI provider keys across `LLM_PROVIDER`/`IMPORTANCE_PROVIDER`/`RELEVANCE_PROVIDER`, and `TELEGRAM_API_ID`/`TELEGRAM_API_HASH`/`TELEGRAM_SESSION`)
- [x] T009 [US1] [US2] Implement SSH preflight (connectivity, `root`/passwordless `sudo` check, foreign-process port conflict detection on `HTTP_PORT`) and idempotent Ubuntu 24.04 bootstrap (Docker Engine + Compose plugin installation if missing, `ufw allow <HTTP_PORT>/tcp` ONLY when `ufw` is already active, `/opt/upivo/releases` directory creation) in `deploy/deploy.py`
- [x] T010 [US1] Implement atomic `/opt/upivo/.env` upload (`mktemp` + `chmod 600` + `mv`, stripping local `DEPLOY_*` keys), release extraction into `/opt/upivo/releases/<timestamp>-<short_sha>`, `current` symlink update, `docker compose -p upivo-prod ... up -d --build --remove-orphans`, and release pruning (keep last 3) in `deploy/deploy.py`

---

## Phase 4: User Story 3 & User Story 4 — Safe Version Selection, Health Checks, Auto-Rollback & Ops Controls (Priority: P2)

**Goal**: Add `origin/main` default + `--ref` confirmation, automated `/`, `/health`, `/health/db` verification, automatic release rollback on failure, and `--status` / `--stop` / `--dry-run` modes per `contracts/cli-contract.md`.

**Independent Test**: Verify via unit tests that non-`main` `--ref` requires confirmation (unless `--yes`), healthcheck failure triggers automatic rollback to `previous` release and exits non-zero with diagnostic logs, and `--status` / `--stop` work cleanly without deleting volumes.

- [x] T011 [US3] Implement Git revision resolution (`git fetch origin` unless `--no-fetch`, default `origin/main`, explicit `--ref` with interactive confirmation or `--yes`, `git archive --format=tar <sha>` streaming over SSH) in `deploy/deploy.py`
- [x] T012 [US4] Implement post-deploy healthcheck polling (`/`, `/health`, `/health/db` up to `--timeout`), diagnostic log capture + automatic rollback to `/opt/upivo/previous` (without `alembic downgrade`) on failure, and `--status` / `--stop` / `--dry-run` modes + executable bit (`chmod +x`) in `deploy/deploy.py` per `contracts/cli-contract.md`
- [x] T013 [P] [US1] [US2] [US3] [US4] Write unit tests in `backend/tests/test_deploy.py` covering `.env.prod` validation (missing/weak secrets, dynamic AI provider keys, Telegram keys, `AUTH_COOKIE_SECURE` guard, forbidden ports), secret redaction, `DEPLOY_*` stripping, non-`main` `--ref` confirmation, `--dry-run`, and healthcheck-failure auto-rollback (mocked subprocesses)

---

## Phase 5: Polish & Documentation

**Purpose**: Russian operational documentation for the team and coursework report, plus full local verification.

- [x] T014 [P] Write Russian deployment and security guide in `docs/DEPLOY.md` (prerequisites, `.env.prod` setup, one-command deploy, `--ref` version switching, `--status`/`--stop`, auto-rollback behavior, security measures, and verification steps for the Deploy Automation report)
- [x] T015 Run full local validation (`uv run ruff check . ../deploy/deploy.py`, `uv run pytest`, `docker compose -f docker-compose.prod.yml --env-file .env.prod.example config --quiet`, and `cd frontend && npm run build`) and mark completed tasks in `specs/004-server-deploy/tasks.md`

---

## Dependencies & Execution Order

- **Phase 1 (T001–T003)** → **Phase 2 (T004–T007)** → **Phase 3 (T008–T010)** → **Phase 4 (T011–T013)** → **Phase 5 (T014–T015)**.
- Recommended execution strategy: single coherent `executor` batch on branch `feat/004-server-deploy` (`.worktrees/004-server-deploy`) so all tightly coupled deployment files, Compose config, CLI script, tests, and docs stay 100% aligned, followed by an independent `reviewer` pass.
