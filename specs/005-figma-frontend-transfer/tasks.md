# Tasks: Complete Figma Mobile Frontend Transfer & Supporting Backend Gaps

**Feature**: `005-figma-frontend-transfer` | **Plan**: [plan.md](./plan.md) | **Contracts**: [api-contracts.md](./contracts/api-contracts.md)

## Execution Strategy & Model Routing

Work is split into **2 non-overlapping Git worktrees** synced via the locked [api-contracts.md](./contracts/api-contracts.md):

| Batch | Worktree / Branch | Worker & Model | Scope |
|---|---|---|---|
| **Backend Batch** | `uPIVO-worktrees/005-backend-gaps` (`feat/005-backend-gaps`) | `fast-executor` (**Helium High**) | Alembic migration `0018`, auth/security (`change-password`, `DELETE /auth/me`), feed search/multi-filters, digest delete/settings/folders, folder delete, source preview/health/URL-replace/429-check, full pytest + ruff |
| **Frontend Batch 0 (Skeleton)** | `uPIVO-worktrees/005-figma-frontend` (`feat/005-figma-frontend`) | `fast-executor` (**Helium High**) | 100% Figma Light CSS tokens (`index.css`), core Figma UI kit components & shadcn primitives, TS types + all API modules, Guest Sandbox (`localStorage` + demo feed/digests + migration), Redux slices, `App.tsx` routes & guards |
| **Frontend Batch 1 (Entry & Profile)** | `uPIVO-worktrees/005-figma-frontend` (`feat/005-figma-frontend`) | `fast-executor` (**Helium High**) | `WelcomePage`, `LoginPage`, `RegisterPage` (152-FZ + guest shortcut), `OnboardingSourcesPage`, `OnboardingInterestsPage`, `ProfilePage` (auth & guest), `AppSettingsPage`, `ChangePasswordPage`, `AboutPage`, `DocumentsPage`, `SessionExpiredPage` + unit tests |
| **Frontend Batch 2 (Feed, Breakdown & Reader)** | `uPIVO-worktrees/005-figma-frontend` (`feat/005-figma-frontend`) | `fast-executor` (**Helium High**) | `FeedPage` (search, `FilterSheet`, `FilteredFeed`, hidden `Не интересно` + Undo, offline cache, all empty/loading/error states), `BreakdownPage` (single + cluster, ≥3 comments rule, `404`, unavailable source), `ReaderPage` + unit tests |
| **Frontend Batch 3 (Digests, Favorites, Sources, Interests)** | `uPIVO-worktrees/005-figma-frontend` (`feat/005-figma-frontend`) | `fast-executor` (**Helium High**) | `DigestsPage`, `DigestSettingsPage`, `CreateDigestPage`, `DigestGeneratingPage`, `DigestDetailPage`, `DigestMenuSheet`, `ShareExportSheet` (`.md` + copy link); `FavoritesPage`, `FolderDetailPage` (no notes), `CreateFolderSheet`, `FolderMenuSheet`, `FolderPickerSheet`; `SourcesPage`, `AddSourceSheet`, `BrokenSourcePage` (`429` timer); `InterestsPage`, `EditInterestsPage` (`409` + unsaved dialog) + unit tests + `docs/DESIGN.md` deferred list |

> **Parallelism & Verification:** **Backend Batch** and **Frontend Batch 0** run **in parallel** on `fast-executor` (`Gemini Helium (High)`). Once Backend Batch finishes, run critical-code `reviewer` (`Gemini Neon (High)`) because it touches auth/account deletion. Once Frontend Batch 0 passes contract/type/test checks, run **Frontend Batches 1, 2, 3** on `fast-executor` (`Gemini Helium (High)`), followed by `reviewer` (`Gemini Helium (High)`), programmatic browser checks (`impeccable detect` + `@playwright/cli` overflow/state/interaction verification at `390×844` and `320×844`), and handoff to Denis for manual visual acceptance.

---

## Phase 1: Backend Gaps (`feat/005-backend-gaps` — `fast-executor` Helium High)

- [x] **T001** Update ORM models (`backend/app/models/digest.py`, `digest_setting.py`, `source.py`) and create Alembic migration `backend/alembic/versions/0018_frontend_mvp_gaps.py` (`down_revision = "0017_cards_caption_folder"`) adding `digests.folder_id`, `user_digest_settings.{default_type,schedule_time,source_ids}`, and `sources.{sync_status,last_error,last_manual_check_at}`.
- [x] **T002** Implement `POST /api/auth/change-password` and `DELETE /api/auth/me` in `backend/app/schemas/auth.py`, `backend/app/services/auth.py`, `backend/app/api/auth.py` (clear cookie, clean all personal tables, leave shared content untouched).
- [x] **T003** Extend `GET /api/feed` in `backend/app/api/feed.py` and `backend/app/services/feed.py` to support `q` free-text search, multi-value `source_type[]`, and multi-value `source_id[]` (backward-compatible).
- [x] **T004** Implement `DELETE /api/digests/{digest_id}`, extend `GET/PUT /api/digests/settings` (`default_type`, `schedule_time`, `source_ids`), extend `POST /api/digests/generate` (`source_ids`), and extend `PATCH /api/digests/{digest_id}/favorite` + digest responses with `folder_id` in `backend/app/schemas/digest.py`, `backend/app/services/digest.py`, `backend/app/api/digest.py`.
- [x] **T005** Implement `DELETE /api/users/{user_id}/topics/{topic_id}` (detaching items back to `Без папки`) and optional `folder_id` / `without_folder` query filters on `GET /api/favorites` in `backend/app/api/users.py`, `backend/app/services/topics.py`, `backend/app/api/favorites.py`, `backend/app/services/favorites.py`.
- [x] **T006** Implement `POST /api/sources/preview`, extend `SourceLinkResponse` with `status`/`last_synced_at`/`error_reason`, extend `PATCH /api/users/{user_id}/sources/{source_id}` (`url`, `name`, `enabled`), and implement `POST /api/users/{user_id}/sources/{source_id}/check` with 60s `429 Retry-After` cooldown in `backend/app/schemas/catalog.py`, `backend/app/services/user_sources.py`, `backend/app/api/users.py`.
- [x] **T007** Add comprehensive automated tests in `backend/tests/test_005_backend_gaps.py` covering all new endpoints, `401`/`403`/`404`/`409`/`422`/`429` edge cases, and backward compatibility; verify `uv run ruff check .` and `uv run pytest`.

---

## Phase 2: Frontend Batch 0 — Design System, Store, API & Guest Sandbox (`feat/005-figma-frontend` — `fast-executor` Helium High)

- [x] **T008** Replace stock Zinc Light tokens in `frontend/src/index.css` with 100% exact Figma `Light` semantic variables (`#FFFFFF`, `#F6F6F4`, `#F1F0EC`, `#E4E2DC`, `#C84308`, `#A63606`, `#FFF3EC`, `#BE123C`, `#FFE4E6`, `#FDA4AF`, status & platform colors), 13 `Inter` typography utility classes, radii (`4/8/12/14/16/24/999px`), card/overlay shadows, and `--reading-font-size` variable.
- [x] **T009** Add/align shared Figma UI kit components in `frontend/src/components/` (`TopBar` 8 variants, `BottomTabBar` 4 active tabs, `BottomSheet`, `ConfirmDialog`, `InfoBanner`, `SegmentedControl`, `SearchBar`, `FormField`/`PasswordField`, `SourceBadge`, `BookmarkButton`, `ReactionBar`, `FeedCard` compact/cluster/hidden-Undo, `EmptyState` with `Library`/`CheckCircle` icons, `Skeleton` variants, `Toast` with Undo, `ListRow` primitives).
- [x] **T010** Update `frontend/src/types/api.ts` and implement/extend API clients in `frontend/src/api/` (`authApi`, `feedApi`, `digestsApi`, `favoritesApi`, `foldersApi`, `sourcesApi`, `interestsApi`, `feedbackApi`) strictly matching `contracts/api-contracts.md`.
- [x] **T011** Implement full local Guest Sandbox in `frontend/src/guest/` (`guestStorage.ts`, `demoData.ts` with realistic Russian posts/clusters/2 demo digests, `guestMigration.ts` for automatic post-signup migration & login cleanup).
- [x] **T012** Wire Redux Toolkit slices (`authSlice`, `feedSlice`, `digestsSlice`, `favoritesSlice`, `sourcesSlice`, `interestsSlice`, `uiSlice`, memoized `selectors.ts`) and complete route tree + auth/guest guards in `frontend/src/App.tsx`; verify `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build`.

---

## Phase 3: Frontend Batch 1 — Entry, Onboarding & Profile (`feat/005-figma-frontend` — `fast-executor` Helium High)

- [x] **T013** [P] Implement `WelcomePage`, `LoginPage` (no OAuth, no «Забыли пароль?»), `SessionExpiredPage` (`401`), and `RegisterPage` (2 separate 152-FZ checkboxes, auto-login, guest-mode 1-step shortcut + migration vs fresh 3-step flow).
- [x] **T014** [P] Implement `OnboardingSourcesPage` (guest 1/2 & auth 2/3, URL preview & validation) and `OnboardingInterestsPage` (guest 2/2 & auth 3/3).
- [x] **T015** [P] Implement `ProfilePage` (authenticated & guest, no tariff/quota card), `AppSettingsPage` (font size stepper + digest schedule link only; no dark theme / push), `ChangePasswordPage`, `AboutPage`, `DocumentsPage` (`Конфиденциальность / Условия`), logout & delete-account `ConfirmDialog`s, plus unit tests.

---

## Phase 4: Frontend Batch 2 — Feed, Search, Filters, Breakdown & Reader (`feat/005-figma-frontend` — `fast-executor` Helium High)

- [x] **T016** Upgrade `FeedPage` with live `SearchBar`, `FilterSheet` (multi-platform + specific sources), `Отфильтрованная лента` chips + `Сбросить всё`, inline hidden `Не интересно` + `Отменить` card, `FolderPickerSheet` on bookmark, offline cache banner, `Пустая лента`, `Конец свежего`, `Первичная синхронизация`, `Поиск — ничего не найдено`, and `Ошибка сервера 500`.
- [x] **T017** Upgrade `BreakdownPage` (single post + cluster breakdown with `Мнение сообщества` shown only at ≥3 comments, collapsed >5 related sources, `404`, `Источник недоступен`, `Загрузка разбора`, `ShareExportSheet`, `FolderPickerSheet`) and `ReaderPage` (`Первоисточник открыт` with browser bar and comments) + unit tests.

---

## Phase 5: Frontend Batch 3 — Digests, Favorites, Sources & Interests (`feat/005-figma-frontend` — `fast-executor` Helium High)

- [x] **T018** [P] Implement `DigestsPage` (`Сегодня / За неделю`, `Все / Общие / По темам`, scheduled hero card, history rows with 3-day badge & bookmark), `DigestSettingsPage` (`default_type`, `period_hours`, `source_ids`, `schedule_time`, `Сохранить и собрать`), `CreateDigestPage`, `DigestGeneratingPage` (+ error/empty states), `DigestDetailPage`, `DigestMenuSheet` (delete), and `ShareExportSheet` (copy link + `.md` download; no Telegram-bot).
- [x] **T019** [P] Implement `FavoritesPage` (`Статьи | Папки`, empty & loading states), `FolderDetailPage` (`Все | Статьи | Дайджесты` only — zero notes, search, `FolderMenuSheet`, `Удаление папки` dialog, unbookmark Undo toast), `CreateFolderSheet`, and `FolderPickerSheet`.
- [x] **T020** [P] Implement `SourcesPage` (status badges, delete confirm dialog, empty state, no `12/15` quota), `AddSourceSheet` (`Добавление` → `Проверка` → `Превью источника` + `Ошибка ссылки`), `BrokenSourcePage` (replace URL, disable, manual check with `429` countdown timer), `InterestsPage` (search, empty state), and `EditInterestsPage` (`409` duplicate inline error + `Выход без сохранения` dialog) + unit tests.
- [x] **T021** Update `docs/DESIGN.md` with an explicit «Отложено после MVP» section documenting all Group C deferred items (`FR-016`: OAuth, OTP/password recovery, tariffs/quotas, Telegram-bot share, push notifications, dark theme, desktop layout) so none are forgotten.

---

## Phase 6: Verification, Review & Visual QA

- [x] **T022** Run critical-code `reviewer` (`Gemini Neon (High)`) on `feat/005-backend-gaps` (auth/account deletion) and `reviewer` (`Gemini Helium (High)`) on `feat/005-figma-frontend` + full test suites (`ruff`, `pytest`, `alembic check`, `typecheck`, `lint`, `vitest`, `build`).
- [x] **T023** Run programmatic Web UI checks (`impeccable detect` + `@playwright/cli` dimension/overflow/state/interaction checks at `390×844` and `320×844`, verifying zero Group C leakage); manual visual acceptance pending Denis («технически проверено, визуально не принято»).
