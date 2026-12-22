# Quickstart Validation Guide: Reject Non-Channel Telegram Sources

**Feature**: `011-reject-non-channel-telegram`
**Plan**: [plan.md](plan.md) | **Spec**: [spec.md](spec.md)

## Prerequisites

- Worktree checked out on `feat/011-reject-non-channel-telegram`
- Python 3.12 + `uv` (`backend/` dependencies synced)
- Node.js + npm (`frontend/` dependencies installed, if running FE regression test)
- No live Telegram session or external internet access is required for automated tests (all HTTP/Telethon calls are mocked).

## 1. Schema Migration & Cascade Verification (Constitution Principle IV)

Start PostgreSQL (e.g. `uv run --no-project --python 3.12 start.py --setup` from repo root), then run from `backend/`:

```bash
uv run alembic upgrade head
uv run alembic check
```

Optional downgrade/re-upgrade smoke check on local dev DB:

```bash
uv run alembic downgrade 0021_user_manual_runs
uv run alembic upgrade head
uv run alembic check
```

**Expected outcomes**:
- `0022_source_fk_cascades` applies cleanly on top of `0021_user_manual_runs`.
- `uv run alembic check` reports no schema drift between ORM models and migrations.
- Deleting a `Source` row in PostgreSQL cascades `user_sources`, `telegram_sync_state`, `feed_items`, `cluster_items`, and `feed_item_folders` without `ForeignKeyViolation`.

## 2. Backend Lint & Automated Tests

Run from `backend/`:

```bash
uv run ruff check .
```

Run targeted feature and security tests from `backend/`:

```bash
uv run pytest -q \
  tests/test_source_parsing.py \
  tests/test_source_verification.py \
  tests/test_safe_http_ssrf.py \
  tests/test_sources_preview_auth.py \
  tests/test_topics_sources_api.py \
  tests/test_guest_live_onboarding_api.py \
  tests/test_telegram_connector.py \
  tests/test_source_sync.py \
  tests/test_cleanup_non_channel_telegram_sources.py
```

Run full backend test suite before PR:

```bash
uv run pytest
```

**Expected outcomes**:
- 0 lint errors from `ruff`.
- All public Telegram non-channel targets (personal user, bot, group/supergroup, HTTP 200 nonexistent) return `422` with distinct Russian messages across preview, add, replace, and direct `guest-complete`.
- Simulated outages, `429`/`403`, disallowed redirects, non-public IPs, and stripped HTTP 200 HTML return `503` (fail-closed) and are never cached.
- Verified broadcast channels cache for `24 h` (1 external call for `preview -> add`); confirmed rejections cache for `15 min`.
- `TelegramConnector` rejects `megagroup=True`, `Chat`, `User`, and bots; `source_sync` writes `sources.sync_status = 'error'` and `sources.last_error` fail-fast without Celery retries.

## 3. Frontend Regression Check

Run from `frontend/`:

```bash
npm run typecheck
npm test -- SourcesFlows
```

**Expected outcome**: `AddSourceSheet` / `SourcesFlows` renders backend `422` and `503` messages verbatim and does not mutate the source list or guest state.

## 4. Release / Maintenance Cleanup Script (Operator Rollout)

Ensure migration `0022_source_fk_cascades` is applied (`uv run alembic upgrade head`), then run `--dry-run` (default) from `backend/`:

```bash
uv run python -m scripts.cleanup_non_channel_telegram_sources --dry-run
```

Review the printed summary:
- Confirm `broadcast_channel` rows and private `-100...` rows are preserved.
- Confirm any `unavailable` / network-error rows are skipped (not listed for deletion).
- Confirm candidate non-channel rows and their dependent `user_sources` / `feed_items` counts look accurate.

Apply transactional cleanup:

```bash
uv run python -m scripts.cleanup_non_channel_telegram_sources --apply
```

**Expected outcome**: Only confirmed non-channel Telegram rows and their dependent records (`cluster_items`, `feed_item_folders`, `feed_items`, `telegram_sync_state`, `user_sources`, `sources`) are deleted inside a single transaction; `unavailable` targets remain untouched.
