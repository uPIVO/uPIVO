# Tasks: Reject Non-Channel Telegram Sources

**Input**: Design documents from `specs/011-reject-non-channel-telegram/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [quickstart.md](quickstart.md)
**Branch**: `feat/011-reject-non-channel-telegram`

**Format**: `- [ ] T### [P?] [Story?] Description with exact file path`
- `[P]` = parallelizable (different files, no dependency on incomplete tasks)
- `[CRITICAL]` = touches security/SSRF boundaries, fail-closed auth, or irreversible DB migration/cascade deletion (requires negative tests + `executor` / fresh `reviewer` per routing policy)

---

## Phase 1: Setup & Configuration

**Purpose**: Expose configurable negative-cache TTL setting used by Telegram public verification.

- [ ] T001 Add `source_verify_negative_cache_ttl_seconds: int = Field(default=15 * 60, gt=0)` to `Settings` in `backend/app/core/config.py`

---

## Phase 2: Foundational (Schema FK Cascades & Public Telegram Parsing)

**Purpose**: Align DB `ON DELETE CASCADE` constraints via forward Alembic migration (Constitution Principle IV) and switch public Telegram parsing to `verification_kind="telegram_channel"`.

- [ ] T002 [P] [CRITICAL] Add `ondelete="CASCADE"` to `FeedItem.source_id`, `UserSource.source_id`, `TelegramSyncState.source_id`, `ClusterItem.feed_item_id`, and `FeedItemFolder.feed_item_id` in `backend/app/models/feed_item.py`, `backend/app/models/user_source.py`, `backend/app/models/telegram_sync_state.py`, `backend/app/models/content_cluster.py`, and `backend/app/models/feed_item_folder.py`
- [ ] T003 [CRITICAL] Create forward Alembic migration `backend/alembic/versions/0022_source_fk_cascades.py` (`down_revision = "0021_user_manual_runs"`) dropping and recreating the 5 default-named FK constraints with `ondelete="CASCADE"` in `upgrade()` and restoring `NO ACTION` in `downgrade()` (zero live network calls)
- [ ] T004 [P] Extend `VerificationKind` with `"telegram_channel"` and emit `lookup_url="https://t.me/<username>"` and `cache_key="upivo:src:tg:v1:<username>"` for public Telegram usernames (keeping `-100...` / `t.me/c/<id>` as `verification_kind="none"`) in `backend/app/services/source_parsing.py`
- [ ] T005 Update public/private Telegram parsing expectations in `backend/tests/test_source_parsing.py`

**Checkpoint**: Schema migration & parser contracts are ready; user stories US1, US2, and US3 can now be implemented cleanly.

---

## Phase 3: User Story 1 — Reject Non-Channel Public Telegram Links Before Saving (Priority: P1) 🎯 MVP

**Goal**: Verify every syntactically valid public Telegram link against `https://t.me/<username>`, accept only broadcast channels (with resolved title), and reject personal users, bots, groups/supergroups, and nonexistent usernames with distinct Russian `422` messages across preview, add, replace, and guest onboarding completion.

**Independent Test**: Submit a broadcast channel (including web preview OFF), personal account, bot, public supergroup, and nonexistent username through preview, attach, patch, and direct `guest-complete`; only the broadcast channel succeeds and persists.

- [ ] T006 [US1] [CRITICAL] Implement `TELEGRAM_WEB_HOSTS = frozenset({"t.me", "telegram.me"})`, `TELEGRAM_HEADERS` (`Accept-Language: en-US,en;q=0.9`), stdlib `html.parser.HTMLParser` classifier (`classify_telegram_public_page`), reusable `inspect_telegram_public_page(username)`, `_resolve_telegram_channel`, 24h positive / 15m negative / uncached `503` Redis cache handling, and Russian rejection messages in `backend/app/services/source_verification.py`
- [ ] T007 [P] [US1] Update `/sources/preview` OpenAPI description to include Telegram verification in `backend/app/api/users.py`
- [ ] T008 [US1] [CRITICAL] Add Telegram classification, 24h positive cache, 15m negative cache, uncached `503` fail-closed, stripped HTTP 200 HTML, HTTP 200 nonexistent, and preview->add single-fetch tests in `backend/tests/test_source_verification.py`
- [ ] T009 [P] [US1] Add preview/attach/patch Telegram non-channel rejection (`422`), `503` fail-closed, and unchanged-URL-on-rejected-patch tests (and mock public TG HTTP in existing tests) in `backend/tests/test_topics_sources_api.py`
- [ ] T010 [P] [US1] Add direct `POST /api/onboarding/guest-complete` rejection tests for non-channel Telegram (`422`) and `unavailable` (`503`) ensuring zero DB writes (and mock public TG HTTP in existing tests) in `backend/tests/test_guest_live_onboarding_api.py`

**Checkpoint**: US1 (MVP) is complete and independently verifiable across all 4 source-entry API endpoints.

---

## Phase 4: User Story 2 — Enforce Broadcast-Channel-Only Collection (Priority: P2)

**Goal**: Enforce `broadcast=True` in `TelegramConnector` (both direct lookup and private dialog lookup) and record permanent non-channel failures fail-fast in `sources.sync_status = 'error'` and `sources.last_error` with 0 Celery retries.

**Independent Test**: Run `resolve_channel()`, `_find_channel_in_dialogs()`, and `sync_source()` against mocked broadcast channel, supergroup (`megagroup=True`), basic `Chat`, `User`, and bot entities; only the broadcast channel succeeds.

- [ ] T011 [P] [US2] Add `TelegramNonChannelError(TelegramChannelAccessError)` in `backend/app/connectors/telegram/errors.py`
- [ ] T012 [US2] Enforce `_is_broadcast_channel(entity)` (`getattr(entity, "broadcast", False) is True`) in `resolve_channel()` and `_find_channel_in_dialogs()`, raising `TelegramNonChannelError` on non-broadcast targets in `backend/app/connectors/telegram/client.py`
- [ ] T013 [US2] Add guarded `_update_source_health()` in `backend/app/services/source_sync.py` to persist `sync_status='error'` + sanitized Russian `last_error` on `TelegramNonChannelError` (returning `SourceSyncResult(..., "failed", reason="non_channel")` fail-fast with 0 Celery retries), record `sync_status='error'` on other failures, and reset `sync_status='active'` / `last_error=None` on success
- [ ] T014 [P] [US2] Add `broadcast=True` enforcement tests (accept broadcast, reject `megagroup=True`, `Chat`, `User`, bot, and non-broadcast dialog lookup) in `backend/tests/test_telegram_connector.py`
- [ ] T015 [P] [US2] Add fail-fast `sync_source()` tests verifying `sources.sync_status == 'error'`, `sources.last_error`, 0 ingested items, no raised exception, and reset to `'active'` on success in `backend/tests/test_source_sync.py`

**Checkpoint**: US2 is complete and independently verifiable for both public and private Telegram sources.

---

## Phase 5: User Story 3 — Outbound Security Hardening & Transactional Catalog Cleanup (Priority: P3)

**Goal**: Lock SSRF/redirect/IP/guest-privacy negative tests for `t.me`/`telegram.me` and deliver the transactional `--dry-run` / `--apply` release cleanup script for pre-existing non-channel Telegram catalog rows.

**Independent Test**: Run SSRF/guest-auth negative tests and run the cleanup script in `--dry-run` and `--apply` modes against seeded broadcast, non-channel, private `-100...`, and `unavailable` rows with dependent records.

- [ ] T016 [P] [US3] [CRITICAL] Add SSRF negative tests for `t.me`/`telegram.me` allowlist, disallowed redirect targets (`evil.com`, `core.telegram.org`), non-public IPs (`127.0.0.1`, `169.254.169.254`, `10.0.0.1`, IPv4-mapped IPv6), and `Accept-Language: en-US,en;q=0.9` header in `backend/tests/test_safe_http_ssrf.py`
- [ ] T017 [P] [US3] [CRITICAL] Add guest Telegram preview privacy/auth negative tests (`existing_source_id=null` with 0 DB queries, fail-closed `401` on invalid/expired cookie or Bearer, `429` + `Retry-After` rate limit, and mocked public TG HTTP for existing tests) in `backend/tests/test_sources_preview_auth.py`
- [ ] T018 [US3] [CRITICAL] Create transactional release/maintenance script `backend/scripts/cleanup_non_channel_telegram_sources.py` supporting `--dry-run` (default), `--apply`, `--delay-seconds`, and `--limit`; skips private `-100...` and `unavailable` rows without deleting, and deletes confirmed non-channel `Source` rows in a single DB transaction relying on `ON DELETE CASCADE`
- [ ] T019 [US3] [CRITICAL] Add cleanup script & cascade deletion tests (`--dry-run`, `--apply` verifying DB cascades across `cluster_items`, `feed_item_folders`, `feed_items`, `telegram_sync_state`, `user_sources`, `sources` with `PRAGMA foreign_keys=ON`, preserving broadcast/private rows, and skipping `unavailable`) in `backend/tests/test_cleanup_non_channel_telegram_sources.py`

**Checkpoint**: US3 security invariants and operator cleanup tooling are complete and verified.

---

## Phase 6: Polish, Frontend Regression & Documentation

**Purpose**: Confirm frontend error rendering via regression test, update Russian Telegram documentation, and run full verification gates.

- [ ] T020 [P] Add frontend regression test verifying backend `422` personal-account and `503` outage messages render verbatim without adding the source in `frontend/src/pages/SourcesPage/__tests__/SourcesFlows.test.tsx`
- [ ] T021 [P] Document broadcast-only Telegram policy, public `t.me` vs private `-100...` verification, and `scripts.cleanup_non_channel_telegram_sources` (`--dry-run` / `--apply`) in Russian in `docs/TELEGRAM.md`
- [ ] T022 Run full verification gates: `uv run alembic upgrade head`, `uv run alembic check`, live PostgreSQL cascade check, `uv run ruff check .`, `uv run pytest`, and `npm run typecheck && npm test -- SourcesFlows`

---

## Dependencies & Execution Order

- **Phase 1 (T001)** -> unblocks **Phase 3 (T006)**.
- **Phase 2 (T002 -> T003; T004 -> T005)**:
  - `T002` + `T003` (ORM + Alembic migration) unblock `T018`/`T019` (cleanup script relying on cascades).
  - `T004` + `T005` (parsing) unblock `T006` (US1 verification) and `T018` (cleanup script).
- **Phase 3 (US1: T006 -> T007/T008/T009/T010)**: `T006` is the core blocker; `T007`, `T008`, `T009`, `T010` touch separate files and can run in parallel.
- **Phase 4 (US2: T011 -> T012 -> T013; T014/T015)**: fully independent of Phase 3 (`T011`/`T012`/`T013` can run in parallel with US1 if desired).
- **Phase 5 (US3: T016, T017, T018 -> T019)**: depends on `T003` (cascades) and `T006` (`inspect_telegram_public_page`). `T016` and `T017` can run in parallel with `T018`.
- **Phase 6 (T020, T021 -> T022)**: `T020` and `T021` are independent and parallelizable; `T022` is the final verification gate.

## Proposed Implementation Batches (for Approval)

| Batch | Tasks | Scope | Critical? | Recommended Worker | Execution |
| --- | --- | --- | --- | --- | --- |
| **B1** | `T001`, `T002`, `T003`, `T004`, `T005` | Config TTL, 5 ORM FK cascades + Alembic `0022_source_fk_cascades`, public TG parsing + parsing tests | **Yes** (DB migration/cascades) | `executor` (`Neon Med`) | Sequential (foundation) |
| **B2** | `T006`, `T007`, `T008`, `T009`, `T010`, `T016`, `T017` | Public `t.me` verifier, HTMLParser classifier, 24h/15m/503 cache, SSRF & guest-auth negative tests, API entry tests | **Yes** (SSRF + fail-closed auth) | `executor` (`Neon Med`, warm reuse) | After B1 |
| **B3** | `T011`, `T012`, `T013`, `T014`, `T015` | `TelegramConnector` `broadcast=True` + `source_sync` fail-fast health updates + collector/sync tests | No | `fast-executor` (`Helium Med`) | Parallel with B2 (non-overlapping files) |
| **B4** | `T018`, `T019` | Transactional cleanup CLI (`--dry-run` / `--apply`) + cascade/unavailable tests | **Yes** (irreversible DB deletion) | `executor` (`Neon Med`, warm reuse) | After B1 & B2 |
| **B5** | `T020`, `T021` | FE `SourcesFlows.test.tsx` regression test + `docs/TELEGRAM.md` (Russian) | No | `fast-executor` (`Helium Med`, warm reuse) | Parallel with B4 |
| **Gate** | `T022` + fresh `reviewer` (`Neon Med`) | Alembic `upgrade`/`check` + PG cascade check + `ruff` + `pytest` + FE `typecheck`/`test` + security/migration diff review | **Yes** | Main + fresh `reviewer` (`Neon Med`) | After B1–B5 |
