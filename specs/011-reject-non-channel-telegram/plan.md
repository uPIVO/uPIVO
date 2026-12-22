# Implementation Plan: Reject Non-Channel Telegram Sources

**Branch**: `feat/011-reject-non-channel-telegram` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/011-reject-non-channel-telegram/spec.md`

## Summary

Enforce broadcast-channel-only validation for Telegram sources across every entry point (`POST /api/sources/preview`, `POST /api/users/{user_id}/sources`, `PATCH /api/users/{user_id}/sources/{source_id}`, `POST /api/onboarding/guest-complete`) and during Telethon collection (`TelegramConnector` + `source_sync`), plus provide a transactional release/maintenance script to clean up pre-existing non-channel Telegram rows.

Public Telegram links/handles (`@username`, `t.me/<username>`, `t.me/s/<username>`, `telegram.me/<username>`, and post links) will be verified via a single SSRF-hardened `safe_fetch_bounded` request to `https://t.me/<username>` (`Accept-Language: en-US,en;q=0.9`, manual validated redirects, host allowlist `{"t.me", "telegram.me"}`), classified via Python's stdlib `html.parser.HTMLParser`, and cached in Redis (`24 h` for verified `broadcast_channel`, `15 min` for confirmed rejections, uncached fail-closed `503` for `unavailable`). Private numeric identifiers (`-100...`, `t.me/c/<id>`) bypass public HTTP verification and are enforced as `broadcast=True` inside `TelegramConnector`, failing fast without Celery retries and persisting `sources.sync_status = 'error'` / `sources.last_error`.

No new database tables, external dependencies, or HTTP endpoints are introduced. A single schema-only forward Alembic migration (`0022_source_fk_cascades`) aligns `ON DELETE CASCADE` on 5 inconsistent pre-existing foreign keys referencing `sources.id` / `feed_items.id` alongside ORM model updates (zero live network calls in Alembic).

## Technical Context

**Language/Version**: Python 3.12 (backend), TypeScript / React 19 (frontend — verification only, no schema/API changes)
**Primary Dependencies**: FastAPI, SQLAlchemy 2, Redis, Celery, Telethon, `httpx` / `httpcore` (existing `safe_fetch_bounded`), Python stdlib `html.parser` (new HTML classifier — zero added packages)
**Storage**: PostgreSQL (existing `sources`, `user_sources`, `feed_items`, `telegram_sync_state`, `cluster_items`, `feed_item_folders`; 1 schema-only Alembic migration adding `ON DELETE CASCADE` to 5 existing FKs), Redis (existing cache & fixed-window rate limiter)
**Testing**: `pytest` (`uv run pytest` from `backend/`), `ruff` (`uv run ruff check .`), Alembic (`uv run alembic upgrade head` && `uv run alembic check`), Vitest (`npm test` from `frontend/` for FE regression test)
**Target Platform**: Linux server (Docker Compose) / macOS local dev
**Project Type**: Web service (`backend/` FastAPI + Celery workers + `backend/scripts/` CLI, `frontend/` Vite React SPA)
**Performance Goals**: Verified public broadcast channel preview/add completes in `< 3 s` under normal network conditions; repeat `preview -> add` hits Redis cache (1 outbound HTTP request total)
**Constraints**:
- Strict SSRF isolation (`https:443`, `t.me` / `telegram.me` allowlist, manual redirects `<= 5`, `PinnedPublicIPNetworkBackend`, `trust_env=False`, `<= 2 MiB`, `<= 10 s`)
- Reuse existing rate limits (`15` uncached/min auth, `8` uncached + `30` total/min guest IP)
- Fail-closed `503` on outage, `429`/`403`, disallowed redirect, or stripped HTML; never cache `unavailable`
- Fail-closed guest privacy (`existing_source_id=null`, no SQL for unauthenticated preview, `401` on invalid/expired credentials)
- No live network calls in Alembic migrations or pytest
**Scale/Scope**: Touches ~8 backend files, 1 new maintenance script, targeted unit/integration/security tests, and `docs/TELEGRAM.md`

## Constitution Check

*GATE: Evaluated against `.specify/memory/constitution.md` (v1.4.0) and `docs/adr/0004-telegram-tme-allowlist-source-preview.md` (Accepted).*

| Principle / Gate | Status | Compliance Notes |
| --- | --- | --- |
| **I. Shared Data Model & Layer Boundaries** | PASS | Shared `sources` remains global and deduplicated; verification runs outside open DB write transactions (`_release_read_transaction` already called when `verification_kind != "none"`). |
| **II. Provider-Neutral Connectors & AI Adapters** | PASS | Broadcast-only check stays inside `TelegramConnector` (`backend/app/connectors/telegram/`). No AI changes. |
| **III. Security, Auth & Secret Hygiene** | PASS | Complies with accepted `ADR-0004` (complementing `ADR-0001`). Reuses `safe_fetch_bounded`, `PinnedPublicIPNetworkBackend`, existing Redis rate limits, fail-closed `401`, and `existing_source_id=null` for guests. No secrets or internal errors leaked. |
| **IV. Migration-Driven Schema Evolution** | PASS | Forward-only Alembic migration `0022_source_fk_cascades` (`down_revision = "0021_user_manual_runs"`) updates 5 existing FKs to `ON DELETE CASCADE` alongside ORM model updates, with symmetric `downgrade()` restoring `NO ACTION`. Verified with `uv run alembic upgrade head` and `uv run alembic check`. Zero live network calls in migrations. |
| **V. Verifiable Quality & Honest Failures** | PASS | Collector failures on non-channels fail fast (0 retries) and persist `sync_status = 'error'` + `last_error`. Full security/negative test suite + `ruff` + `pytest` required. |
| **VI. Spec-First Simplicity (YAGNI)** | PASS | Zero new libraries (`html.parser` stdlib), zero new DB tables, zero new endpoints, minimal extension of existing `source_parsing.py` / `source_verification.py`. |
| **Language Policy** | PASS | Spec Kit artifacts in English; user-facing errors, CLI output, `docs/TELEGRAM.md`, and commits in Russian. |

*Post-design re-check*: All gates remain PASS. No Constitution or ADR violations; no new ADR required (`ADR-0004` already covers the `t.me`/`telegram.me` allowlist and TTL policy).

## Project Structure

### Documentation (this feature)

```text
specs/011-reject-non-channel-telegram/
├── spec.md              # Clarified feature specification
├── plan.md              # This file
├── quickstart.md        # Runnable validation & rollout guide
├── checklists/
│   └── requirements.md  # Spec quality checklist
└── tasks.md             # Phase 2 output (/speckit-tasks)
```

### Source Code (files to create / modify)

```text
backend/
├── alembic/
│   └── versions/
│       └── 0022_source_fk_cascades.py       # NEW: forward migration adding ON DELETE CASCADE on 5 FKs (down_revision=0021_user_manual_runs)
├── app/
│   ├── core/
│   │   └── config.py                        # Add source_verify_negative_cache_ttl_seconds (default 900)
│   ├── models/
│   │   ├── feed_item.py                     # ForeignKey("sources.id", ondelete="CASCADE")
│   │   ├── user_source.py                   # ForeignKey("sources.id", ondelete="CASCADE")
│   │   ├── telegram_sync_state.py           # ForeignKey("sources.id", ondelete="CASCADE")
│   │   ├── content_cluster.py               # ClusterItem.feed_item_id -> ForeignKey("feed_items.id", ondelete="CASCADE")
│   │   └── feed_item_folder.py              # ForeignKey("feed_items.id", ondelete="CASCADE")
│   ├── services/
│   │   ├── source_parsing.py                # VerificationKind += "telegram_channel"; public TG lookup_url & cache_key
│   │   ├── source_verification.py           # Telegram HTMLParser classifier, 24h/15m Redis cache, safe_fetch_bounded
│   │   └── source_sync.py                   # Fail-fast TelegramNonChannelError + update sources.sync_status/last_error
│   ├── connectors/
│   │   └── telegram/
│   │       ├── errors.py                    # Add TelegramNonChannelError(TelegramChannelAccessError)
│   │       └── client.py                    # Enforce broadcast=True in resolve_channel() & _find_channel_in_dialogs()
│   └── api/
│       └── users.py                         # Update /sources/preview docstring to include Telegram verification
├── scripts/
│   └── cleanup_non_channel_telegram_sources.py  # NEW: --dry-run (default) / --apply transactional cleanup CLI
└── tests/
    ├── test_source_parsing.py               # Update public TG verification_kind assertions; keep private ID = "none"
    ├── test_source_verification.py          # Add TG classification, 24h/15m cache, non-cached 503, rate-limit tests
    ├── test_safe_http_ssrf.py               # Add t.me/telegram.me allowlist, disallowed redirect, non-public IP tests
    ├── test_sources_preview_auth.py         # Add guest TG preview (existing_source_id=null, fail-closed 401, mock HTTP)
    ├── test_topics_sources_api.py           # Add preview/attach/patch TG non-channel rejection & unchanged URL on patch
    ├── test_guest_live_onboarding_api.py    # Add direct guest-complete rejection of non-channel TG & 503 fail-closed
    ├── test_telegram_connector.py           # Add broadcast=True enforcement (reject megagroup, Chat, User, bot, dialogs)
    ├── test_source_sync.py                  # Add fail-fast non-channel sync writing sync_status='error' & last_error
    └── test_cleanup_non_channel_telegram_sources.py  # NEW: --dry-run, --apply DB cascade deletion, skip unavailable

frontend/
└── src/pages/SourcesPage/__tests__/
    └── SourcesFlows.test.tsx                # Optional regression test verifying Russian 422/503 display on TG reject

docs/
└── TELEGRAM.md                              # Document broadcast-only rule, public t.me check, and cleanup script usage
```

**Structure Decision**: Reuse the existing `backend/app/services/`, `backend/app/connectors/telegram/`, and `backend/scripts/` layout (`scripts/` already holds `telegram_sync.py`, `list_telegram_channels.py`, `collect_telegram.py`). Frontend requires no production code changes because `AddSourceSheet.tsx` and `OnboardingSourcesPage.tsx` already call `POST /api/sources/preview` for all sources and render `ApiError.detail` verbatim (see Frontend Verification section below).

## Detailed Design

### 1. Parsing & Canonicalization (`backend/app/services/source_parsing.py`)

- Extend `VerificationKind`:
  ```python
  VerificationKind = Literal["none", "youtube_channel", "habr_rss", "telegram_channel"]
  ```
- In `parse_telegram_source(raw_url)`:
  - Private numeric identifiers (`isinstance(normalized, int)`, i.e. `-100...` and `t.me/c/<id>`): remain `verification_kind="none"`, `lookup_url=None`, `cache_key=None` (FR-009).
  - Public usernames (`@username`, `t.me/<username>`, `t.me/s/<username>`, `telegram.me/<username>`, post links):
    - `canonical_url = f"https://t.me/{username_lower}"`
    - `external_id = username_lower`
    - `default_name = f"@{username_lower}"`
    - `verification_kind = "telegram_channel"`
    - `lookup_url = f"https://t.me/{username_lower}"`
    - `cache_key = f"upivo:src:tg:v1:{username_lower}"` (matches existing `upivo:src:yt:v1:*` and `upivo:src:habr:v1:*` Redis namespace; satisfies ADR-0004 cache isolation per normalized lowercase username).
  - Syntactically invalid inputs, invite links (`+...`, `joinchat/...`), and `RESERVED_TELEGRAM_SEGMENTS` continue to raise `SourceParsingError` immediately with zero network calls (FR-013).
- Automatic transaction safety: `preview_source`, `attach_source`, and `update_source` in `backend/app/services/user_sources.py` already call `_release_read_transaction(session)` whenever `parsed.verification_kind != "none"`. `complete_guest_onboarding` in `backend/app/services/onboarding_initial_run.py` already closes the read transaction before `_verify_and_deduplicate_sources(...)` and calls `verify_and_resolve_source(parsed, actor=GuestIP(effective_ip))`.

### 2. Public Telegram Entity Verification (`backend/app/services/source_verification.py`, `backend/app/core/config.py`)

- **Settings (`config.py`)**:
  - Add `source_verify_negative_cache_ttl_seconds: int = Field(default=15 * 60, gt=0)` (15 minutes) alongside existing `source_verify_cache_ttl_seconds` (24 hours).
- **HTTP request policy**:
  - `TELEGRAM_WEB_HOSTS = frozenset({"t.me", "telegram.me"})` (strictly per ADR-0004).
  - `TELEGRAM_HEADERS = {"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en;q=0.9", "Accept-Encoding": "identity"}`.
  - Call `safe_fetch_bounded(lookup_url, allowed_hosts=TELEGRAM_WEB_HOSTS, headers=TELEGRAM_HEADERS, read_body_only_on_200=True)`.
  - Any `SafeHTTPError` (`SSRFBlockedError`, `UpstreamFetchError`) or `response.status_code != 200` (including `429`, `403`, `5xx`) -> `unavailable` -> raise `SourceVerificationUnavailableError(SANITIZED_503_MESSAGE)` (HTTP `503`, never cached).
- **HTML Classifier (`classify_telegram_public_page(page_html: str)`)**:
  - Implemented with Python stdlib `html.parser.HTMLParser` (small, bounded, immune to regex backtracking or attribute-order changes).
  - Tracks structural markers (CSS class tokens split by whitespace):
    - `has_page_wrap`: element with class `tgme_page_wrap`
    - `has_page_icon`: element with class `tgme_page_icon`
    - `page_title`: collapsed, unescaped text inside `tgme_page_title`
    - `page_extra`: collapsed, unescaped text inside `tgme_page_extra`
    - `action_buttons`: lowercased, collapsed text of `tgme_action_button_new` elements
  - Classification rules (matching live-verified `t.me/<username>` HTML indicators):
    1. `not has_page_wrap` -> `unavailable` (stripped/non-Telegram HTML).
    2. `not page_title`:
       - `has_page_icon and not page_extra` -> `not_found` (HTTP 200 unoccupied username).
       - otherwise -> `unavailable` (silent rate-limit / stripped HTTP 200).
    3. `page_title` present:
       - Any button == `"start bot"` OR `"monthly users"` in `page_extra.lower()` -> `bot`.
       - Regex `\bsubscribers?\b` matches `page_extra.lower()` -> `broadcast_channel` (resolved `title = page_title[:255]`).
       - Regex `\bmembers?\b` matches `page_extra.lower()` -> `group_or_supergroup`.
       - `page_extra.startswith("@")` -> `personal_user`.
       - Any other markup -> `unavailable` (fail-closed; never misclassify unknown markup as `not_found` or `personal_user`).
  - Note: `<title>` is intentionally ignored for classification because Telegram sets `Telegram: Contact @username` on both personal users and nonexistent usernames.
- **Russian User-Facing Rejection Messages** (all raised as `SourceVerificationNotFoundError` -> HTTP `422` across preview, attach, patch, and guest-complete):
  - `personal_user`: `"Личные аккаунты Telegram не поддерживаются. Укажите ссылку на публичный Telegram-канал."`
  - `bot`: `"Боты Telegram не поддерживаются. Укажите ссылку на публичный Telegram-канал."`
  - `group_or_supergroup`: `"Группы и супергруппы Telegram не поддерживаются. Укажите ссылку на публичный Telegram-канал."`
  - `not_found`: `"Telegram-канал не найден. Проверьте ссылку на канал."`
  - `unavailable`: `SANITIZED_503_MESSAGE` (`"Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту."`) -> HTTP `503`.
- **Redis Caching**:
  - Extend `_write_cache(cache_key, payload, *, ttl_seconds: int | None = None)`.
  - Positive cache (`24 h`): `{"status": "broadcast_channel", "title": title}`.
  - Negative cache (`15 min`): `{"status": "rejected", "kind": kind}` where `kind` is one of `personal_user | bot | group_or_supergroup | not_found`. On cache hit, map `kind` back to its current Russian message and raise `SourceVerificationNotFoundError` without calling `_enforce_verify_rate_limit` or HTTP.
  - `unavailable`: NEVER written to Redis.
- **Reusable helper for maintenance script**:
  - Expose `inspect_telegram_public_page(username: str) -> TelegramPageInspection` (performs `safe_fetch_bounded` + `classify_telegram_public_page` without rate-limit/cache coupling) so both `_resolve_telegram_channel` and `scripts/cleanup_non_channel_telegram_sources.py` share one exact source of truth for HTTP fetch and HTML classification.

### 3. Broadcast-Only Enforcement in Telegram Collector (`backend/app/connectors/telegram/`, `backend/app/services/source_sync.py`)

- **`backend/app/connectors/telegram/errors.py`**:
  - Add `class TelegramNonChannelError(TelegramChannelAccessError):` for explicit permanent non-channel failures (backward-compatible with callers catching `TelegramChannelAccessError`).
- **`backend/app/connectors/telegram/client.py`**:
  - Add helper `_is_broadcast_channel(entity: Any) -> bool: return getattr(entity, "broadcast", False) is True`.
  - `resolve_channel()`: require `isinstance(channel_id, int) and _is_broadcast_channel(entity)`; otherwise raise `TelegramNonChannelError("The resolved Telegram target is not a broadcast channel.")`. Rejects `megagroup=True`, basic `Chat`, `User`, and bots.
  - `_find_channel_in_dialogs()`: filter dialogs with `isinstance(channel_id, int) and _is_broadcast_channel(entity)` (consistent with `list_broadcast_channels()`). If a private ID matches a supergroup/basic group in dialogs, it is ignored and resolution fails cleanly.
- **`backend/app/services/source_sync.py`**:
  - **Codebase gap identified**: `sources.sync_status` and `sources.last_error` are currently updated only in `user_sources.py` (never in `source_sync.py` or `pipeline/run.py`).
  - Add `_update_source_health(factory, source_id, *, sync_status: str, last_error: str | None) -> None` guarded with `has_column(session, "sources", "sync_status")` and `has_column(session, "sources", "last_error")` (preserving compatibility with minimal SQLite test schemas).
  - In `sync_source()`:
    - On `TelegramNonChannelError`: persist `sync_status="error"`, `last_error="Telegram-источник не является каналом (личные аккаунты, боты и группы не поддерживаются)."` and return `SourceSyncResult(source_id, source_type.value, "failed", reason="non_channel")`.
    - On other exceptions: persist `sync_status="error"`, `last_error=type(exc).__name__` (sanitized; never leaks Telethon internals or credentials) and return `SourceSyncResult(source_id, source_type.value, "failed", reason=type(exc).__name__)`.
    - On successful `collected` / `empty` return: persist `sync_status="active"`, `last_error=None`.
  - **Celery retry check**: Verified in `backend/app/workers/tasks.py` that `pipeline.run_scheduled` has no retries, and `onboarding_initial_run` / `manual_pipeline_run` retry only on `PipelineLockBusy` (never on `SourceSyncResult(status="failed")`). Because `sync_source()` catches `TelegramNonChannelError` and returns `SourceSyncResult(..., "failed", reason="non_channel")` without raising, fail-fast with 0 Celery retries is guaranteed.

### 4. Schema Migration: Align `ON DELETE CASCADE` on 5 Foreign Keys

- **Codebase finding**: Five pre-existing foreign keys referencing `sources.id` or `feed_items.id` were created unnamed without `ondelete=` (defaulting to PostgreSQL `NO ACTION`), while `reddit_sync_state.source_id` and the other 8 `feed_items.id` child tables already use `ON DELETE CASCADE`.
- **ORM model updates** (add `ondelete="CASCADE"`):
  1. `backend/app/models/feed_item.py`: `FeedItem.source_id` -> `ForeignKey("sources.id", ondelete="CASCADE")`
  2. `backend/app/models/user_source.py`: `UserSource.source_id` -> `ForeignKey("sources.id", ondelete="CASCADE")`
  3. `backend/app/models/telegram_sync_state.py`: `TelegramSyncState.source_id` -> `ForeignKey("sources.id", ondelete="CASCADE")`
  4. `backend/app/models/content_cluster.py`: `ClusterItem.feed_item_id` -> `ForeignKey("feed_items.id", ondelete="CASCADE")`
  5. `backend/app/models/feed_item_folder.py`: `FeedItemFolder.feed_item_id` -> `ForeignKey("feed_items.id", ondelete="CASCADE")`
- **Forward Alembic migration** (`backend/alembic/versions/0022_source_fk_cascades.py`):
  - `revision = "0022_source_fk_cascades"`, `down_revision = "0021_user_manual_runs"` (verified single current head).
  - `upgrade()`: drops and recreates each of the 5 PostgreSQL default-named FK constraints with `ondelete="CASCADE"`, preserving the exact constraint names so `uv run alembic check` passes cleanly:
    - `feed_items_source_id_fkey` (`feed_items.source_id` -> `sources.id`)
    - `user_sources_source_id_fkey` (`user_sources.source_id` -> `sources.id`)
    - `telegram_sync_state_source_id_fkey` (`telegram_sync_state.source_id` -> `sources.id`)
    - `cluster_items_feed_item_id_fkey` (`cluster_items.feed_item_id` -> `feed_items.id`)
    - `feed_item_folders_feed_item_id_fkey` (`feed_item_folders.feed_item_id` -> `feed_items.id`)
  - `downgrade()`: symmetrically drops and recreates each of the 5 constraints without `ondelete` (restoring `NO ACTION`).
  - **Verification (Constitution Principle IV)**: run `uv run alembic upgrade head`, `uv run alembic check`, and verify cascade deletion against live PostgreSQL (plus SQLite `PRAGMA foreign_keys=ON` in unit tests). Zero live network calls in Alembic migrations (FR-011).

### 5. Transactional Release / Maintenance Cleanup Script (`backend/scripts/cleanup_non_channel_telegram_sources.py`)

- CLI interface (`uv run python -m scripts.cleanup_non_channel_telegram_sources`):
  - `--dry-run` (default behavior when neither flag is given) / `--apply` (mutually exclusive)
  - `--delay-seconds FLOAT` (default `0.3`, polite pacing between public `t.me` checks)
  - `--limit INT` (optional cap on scanned rows for staged verification)
- Algorithm:
  1. Query all `Source` rows with `Source.type == SourceType.TELEGRAM` ordered by `Source.id`.
  2. For each row:
     - If `canonical_url` matches private marked ID (`-100...`): classify as `skipped_private` (do not call `t.me`, do not delete).
     - Parse username via `parse_telegram_source(row.canonical_url)`; if invalid syntax -> log as `skipped_invalid` (do not delete automatically without review).
     - Call `inspect_telegram_public_page(username)`.
     - Partition into: `broadcast_channel` (keep), confirmed non-channel (`personal_user`, `bot`, `group_or_supergroup`, `not_found` -> delete candidates), `unavailable` (skip — **never delete**).
  3. Print Russian summary report with counts and candidate details (`source_id`, `canonical_url`, `classification`, linked `user_sources` count, `feed_items` count).
  4. **Transactional deletion (`--apply` only)**:
     - Inside a single `with session.begin():` transaction, execute `DELETE FROM sources WHERE id IN (:target_source_ids)` (using SQLAlchemy `delete(Source).where(Source.id.in_(target_ids))`), relying on PostgreSQL `ON DELETE CASCADE` (from migration `0022_source_fk_cascades` + pre-existing cascades) to atomically remove dependent `user_sources`, `telegram_sync_state`, `feed_items`, `cluster_items`, `feed_item_folders`, and all remaining `feed_items` children (`feed_item_ai_analysis`, `favorites`, `feedback`, `feed_item_images`, `source_comments`, `community_opinions`, `digest_items`, `user_item_scores`).
     - Never runs inside Alembic migrations (FR-011).

### 6. Frontend Verification (`frontend/`)

- Audited `frontend/src/utils/sourceUrl.ts`, `frontend/src/pages/SourcesPage/AddSourceSheet.tsx`, and `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx`:
  - Both `AddSourceSheet` (`handleCheckUrl`) and `OnboardingSourcesPage` (`handleAdd`) unconditionally call `previewSource({ url: trimmed })` before adding/replacing a source (for both guests and authenticated users).
  - On HTTP `422`, `429`, or `503`, both catch `ApiError` and display `err.detail` verbatim (`setUrlError(err.detail)` / `setError(err.detail)`) without adding the rejected target to Redux or guest `localStorage`.
  - In `AddSourceSheet.tsx`, `isUrlRelatedError(message)` (`/url|ссылк|не поддержива/i`) also matches all 4 Russian Telegram rejection messages if a `422` occurs on the confirm-save step, returning the user cleanly to the URL input step.
- **Decision**: No production frontend code changes are required. Add a focused regression test in `frontend/src/pages/SourcesPage/__tests__/SourcesFlows.test.tsx` verifying that a backend `422` personal-account rejection and a `503` temporary-unavailability response are rendered verbatim and do not add the source.

### 7. Security, Negative & Regression Test Plan

| Area | Test File | Required Cases |
| --- | --- | --- |
| Migration & Cascades | `backend/tests/test_cleanup_non_channel_telegram_sources.py` + Alembic CLI | `uv run alembic upgrade head`, `uv run alembic check`, downgrade/re-upgrade check; deleting a `Source` row cascades `user_sources`, `telegram_sync_state`, `feed_items`, `cluster_items`, and `feed_item_folders` cleanly (tested with `PRAGMA foreign_keys=ON` in SQLite and against live PostgreSQL). |
| Parsing | `backend/tests/test_source_parsing.py` | Public TG variants (`@user`, `t.me/user`, `t.me/s/user/12`, `telegram.me/user`) -> `verification_kind="telegram_channel"`, shared `cache_key`; private `-100...` & `t.me/c/123` -> `verification_kind="none"`; invites & reserved paths rejected with 0 network calls. |
| Classification & Cache | `backend/tests/test_source_verification.py` | HTML fixtures for: broadcast channel (incl. web preview OFF), `1 subscriber`, bot (with & without `monthly users`), public group/supergroup (`members`), personal user (`@handle` + `Contact @handle` `<title>`), HTTP 200 nonexistent (`tgme_page_icon`, no title), stripped/empty HTTP 200 (`unavailable`), HTTP `429`/`403` (`unavailable`). Verify `24 h` positive cache TTL, `15 min` negative cache TTL, `unavailable` NOT cached, preview->add executes 1 HTTP request, rate limit enforced on cache miss and skipped on cache hit. |
| SSRF & Transport | `backend/tests/test_safe_http_ssrf.py` | `t.me` / `telegram.me` allowed over `https:443`; redirect from `t.me` to disallowed host (e.g., `evil.com`, `core.telegram.org`) blocked with `SSRFBlockedError` -> `503`; non-public IP (`127.0.0.1`, `169.254.169.254`, `10.0.0.1`, IPv4-mapped IPv6) blocked; `Accept-Language: en-US,en;q=0.9` header verified. |
| Guest Preview Privacy & Auth | `backend/tests/test_sources_preview_auth.py` | Unauthenticated guest TG preview returns `existing_source_id=null` with 0 DB queries; invalid/expired cookie or Bearer fails closed with `401` (no guest fallback); per-IP rate limit returns `429` + `Retry-After`. |
| API Entry Flows | `backend/tests/test_topics_sources_api.py` | `POST /api/sources/preview`, `POST /api/users/{id}/sources`, `PATCH /api/users/{id}/sources/{id}` reject personal user, bot, group, nonexistent with `422` + distinct Russian copy; `503` fails closed without saving; rejected `PATCH` leaves existing source URL untouched. Update existing public TG test mocks so zero live HTTP runs. |
| Direct Guest Onboarding | `backend/tests/test_guest_live_onboarding_api.py` | Direct `POST /api/onboarding/guest-complete` with non-channel TG link returns `422` and creates no guest user, `sources`, or `user_sources`; `unavailable` returns `503` and creates nothing. |
| Collector Broadcast-Only | `backend/tests/test_telegram_connector.py` | `resolve_channel()` accepts `broadcast=True` only; rejects `megagroup=True`, basic `Chat`, `User`, and bot with `TelegramNonChannelError`. `_find_channel_in_dialogs()` ignores `megagroup=True` and basic `Chat` dialogs. |
| Sync Fail-Fast & Health | `backend/tests/test_source_sync.py` | `sync_source()` on `TelegramNonChannelError` writes `sources.sync_status = 'error'` and sanitized Russian `sources.last_error`, ingests 0 `feed_items`, returns `SourceSyncResult(..., "failed", reason="non_channel")` without raising (0 Celery retries). Successful sync resets `sync_status = 'active'` and `last_error = None`. |
| Cleanup Script | `backend/tests/test_cleanup_non_channel_telegram_sources.py` | `--dry-run` reports candidates without deleting; `--apply` deletes confirmed non-channel `Source` rows in one transaction (verifying DB cascade removes `cluster_items`, `feed_item_folders`, `feed_items`, `telegram_sync_state`, `user_sources`) while preserving valid broadcast channels, private `-100...` sources, and skipping `unavailable` targets without deleting them. |
| Frontend Regression | `frontend/src/pages/SourcesPage/__tests__/SourcesFlows.test.tsx` | Mocked `422` personal-account and `503` outage responses display server `detail` verbatim and keep source list unchanged. |

### 8. Documentation Updates

- `docs/TELEGRAM.md` (Russian): document that only broadcast channels are accepted (no personal accounts, bots, groups, or supergroups), explain public `t.me` verification vs private `-100...` collector verification, and document `uv run python -m scripts.cleanup_non_channel_telegram_sources --dry-run` / `--apply`.

## Complexity Tracking

No Constitution violations or extra architectural layers introduced.
