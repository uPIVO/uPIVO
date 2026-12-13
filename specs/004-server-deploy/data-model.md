# Data Model & State Transitions: Server Deployment Automation

**Feature**: `004-server-deploy`
**Date**: 2026-12-13

## 1. Deployment Configuration Profile (`.env.prod`)

Stored locally outside Git (`.env.prod`, matched by `.env.*` in `.gitignore`). Template committed as `.env.prod.example`.

| Group | Variables | Validation Rules | Synced to VPS `/opt/upivo/.env`? |
|---|---|---|---|
| Control-plane (local) | `DEPLOY_HOST`, `DEPLOY_SSH_KEY`, `DEPLOY_DIR` (default `/opt/upivo`), `DEPLOY_PORT` (SSH port, default `22`) | `DEPLOY_HOST` required (env or `--host`); `DEPLOY_SSH_KEY` file must exist if provided (env or `--key`). | No (stripped before writing server `.env`) |
| Network & Runtime | `APP_ENV` (default `production`), `HTTP_PORT` (default `8080`), `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE` (default `lax`), `CORS_ALLOW_ORIGINS` (optional) | `HTTP_PORT` integer `1..65535`, forbidden reserved ports (`22`, `443`, `25565`, `24454`); if HTTP-by-IP mode (`APP_ENV != development` and no HTTPS domain), `AUTH_COOKIE_SECURE` must be explicitly `false` (fail fast if `true` or unset). | Yes |
| Database & Auth | `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `AUTH_TOKEN_SECRET` | Non-empty; `POSTGRES_PASSWORD` ≥ 12 chars and not default `upivo` or placeholder (`change-me`, `changeme`, `replace-me`); `AUTH_TOKEN_SECRET` ≥ 32 chars and not placeholder. | Yes |
| Scheduled Pipeline | `SCHEDULED_PIPELINE_ENABLED` (default `false`), `SCHEDULED_PIPELINE_INTERVAL_SECONDS`, `SCHEDULED_PAID_AI_ENABLED` | Valid boolean / positive integer. | Yes |
| AI Providers | `LLM_PROVIDER`, `IMPORTANCE_PROVIDER`, `RELEVANCE_PROVIDER`, `LLM_API_KEY`, `OPENAI_API_KEY`, `TYPESAFE_API_KEY` | For each active provider across the three roles: `openrouter` requires `LLM_API_KEY`; `openai` requires `OPENAI_API_KEY`; `typesafe` requires `TYPESAFE_API_KEY`. | Yes |
| Telegram | `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION` | All three required and non-empty (not placeholders). | Yes |
| Optional Media / YouTube | `MEDIA_STORAGE_DIR`, `MEDIA_PUBLIC_BASE_URL`, `YOUTUBE_API_KEY`, `LOG_LEVEL`, `DIGEST_DISPLAY_TIMEZONE` | Standard defaults in `.env.prod.example`. | Yes |

## 2. Server Directory Layout (`/opt/upivo`)

```text
/opt/upivo/
├── .env                                 # mode 0600, runtime secrets & config (no DEPLOY_* vars)
├── current -> /opt/upivo/releases/<id>  # symlink to active release
├── previous -> /opt/upivo/releases/<id> # symlink to last known healthy release (if any)
└── releases/
    ├── 20261213-203000-eb287e7/         # extracted git archive of target commit
    └── ...                              # pruned to last 3 releases after healthy deploy
```

Docker named volumes (managed by Docker Engine under project `upivo-prod`):
- `upivo-prod_postgres-data`: PostgreSQL 16 data directory.
- `upivo-prod_media-data`: Persistent media files mounted at `/var/lib/upivo/media` (`appuser:appuser`).

## 3. Rollout & Auto-Rollback State Machine

```mermaid
stateDiagram-v2
    [*] --> LocalPreflight
    LocalPreflight --> Failed: Invalid env / missing secrets / bad ref
    LocalPreflight --> ServerPreflight: Valid
    ServerPreflight --> Failed: SSH error / port conflict with foreign process
    ServerPreflight --> Bootstrap: Port free or owned by upivo-prod
    Bootstrap --> ReleaseUpload: Docker ready + UFW rule ensured (if active)
    ReleaseUpload --> ComposeUp: Archive extracted + .env (0600) + current symlink updated
    ComposeUp --> HealthCheck: Containers started & migrations succeeded
    ComposeUp --> Rollback: Build or migration failed (if previous exists)
    ComposeUp --> Failed: Build or migration failed (no previous release)
    HealthCheck --> Success: /, /health, /health/db all HTTP 200
    HealthCheck --> Rollback: Timeout or non-200 (if previous exists)
    HealthCheck --> Failed: Timeout or non-200 (no previous release)
    Rollback --> Failed: Previous release restored, diagnostic logs printed, exit != 0
    Success --> [*]: previous updated, old releases pruned, summary printed
    Failed --> [*]
```
