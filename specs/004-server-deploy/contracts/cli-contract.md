# CLI Contract: `deploy/deploy.py`

**Feature**: `004-server-deploy`
**Date**: 2026-12-13

## Invocation

```bash
./deploy/deploy.py [OPTIONS]
# or
python3 deploy/deploy.py [OPTIONS]
```

## Modes & Arguments

| Flag | Default | Description |
|---|---|---|
| `--env-file PATH` | `.env.prod` | Local environment file containing secrets and optional `DEPLOY_*` settings. |
| `--host USER@IP` | `$DEPLOY_HOST` from env file | Target SSH host (e.g., `root@45.128.119.128`). |
| `--key PATH` | `$DEPLOY_SSH_KEY` from env file | Path to SSH private key. |
| `--ssh-port PORT` | `$DEPLOY_PORT` or `22` | Target SSH port. |
| `--remote-dir PATH` | `$DEPLOY_DIR` or `/opt/upivo` | Isolated deployment root directory on the server. |
| `--ref REF` | `origin/main` | Git branch, tag, or commit to deploy. Non-`main` refs require interactive confirmation unless `--yes` is passed. |
| `--yes`, `-y` | `false` | Skip interactive confirmation for non-`main` `--ref`. |
| `--no-fetch` | `false` | Skip `git fetch origin` before resolving `--ref`. |
| `--timeout SECONDS` | `120` | Healthcheck wait timeout in seconds. |
| `--status` | `false` | Print current release, container status, and healthcheck summary without deploying. |
| `--stop` | `false` | Stop `upivo-prod` containers cleanly while preserving volumes (`postgres-data`, `media-data`). |
| `--dry-run` | `false` | Run local preflight and print planned steps without touching the server. |

## Exit Codes

| Code | Meaning |
|---|---|
| `0` | Success (`deploy` healthy, `--status` retrieved, `--stop` completed, or `--dry-run` valid). |
| `1` | Runtime/server failure (SSH failure, port conflict, build/migration error, healthcheck timeout — including after automatic rollback). |
| `2` | Local validation / usage error (missing `.env.prod`, missing/weak secrets, incompatible `AUTH_COOKIE_SECURE`, invalid `--ref`, cancelled confirmation). |

## Security Invariants in Output

- Secret values (`POSTGRES_PASSWORD`, `AUTH_TOKEN_SECRET`, `*_API_KEY`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION`) MUST NEVER be echoed to stdout or stderr.
- Validation errors report only variable names and rule descriptions (e.g., `AUTH_TOKEN_SECRET: длина должна быть не менее 32 символов`).
- Server `.env` is written atomically via `mktemp` + `chmod 600` + `mv` and excludes local-only `DEPLOY_*` keys.
