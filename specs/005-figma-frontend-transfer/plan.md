# Implementation Plan: Complete Figma Mobile Frontend Transfer & Supporting Backend Gaps

**Branch**: `feat/005-figma-frontend` (paired with parallel backend branch `feat/005-backend-gaps`) | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

## Summary

Transfer 100% of the finalized Figma mobile design (`ui kit`, right-side 10 sections, Light theme, `390px` viewport, excluding explicitly deferred Group C items in `FR-016`) to the React + TypeScript + Tailwind v4 + shadcn/ui frontend, while closing all agreed backend API gaps (folder deletion, digests in folders, feed search & multi-filters, digest deletion & extended settings, password change & account deletion, source preview/health/URL-replace/rate-limited check) in a parallel worktree against a locked API contract.

## Technical Context

**Language/Version**:
- Backend: Python 3.12 (`uv`), FastAPI, SQLAlchemy 2, Alembic
- Frontend: TypeScript ~5.8 (`strict: true`), React 19, Vite 6

**Primary Dependencies**:
- Backend: FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL / SQLite (tests), PyJWT, passlib/bcrypt
- Frontend: React Router 7, Redux Toolkit 2.6, Axios 1.22, Tailwind CSS v4 (`@tailwindcss/vite`), `shadcn/ui` (`new-york`, `radix-ui`, `lucide-react`), Vitest 3.1

**Storage**:
- Backend: PostgreSQL (single forward Alembic revision `0018_frontend_mvp_gaps` on top of `0017_cards_caption_folder`)
- Frontend: Browser `localStorage` for Guest Sandbox (sources, interests, reactions, bookmarks/folders, demo digests, `guestOnboarded` flag) and local UI preferences (`fontSizePx`), plus cached feed snapshot for offline fallback

**Testing**:
- Backend: `uv run ruff check .`, `uv run pytest`, `uv run alembic upgrade head`, `uv run alembic check`
- Frontend: `npm run typecheck`, `npm run lint`, `npm run test` (`vitest run`), `npm run build`, plus live browser visual QA (`impeccable detect` + blind `ui-reviewer`) at `390px` and `320px` viewports

**Target Platform**: Mobile-first web (`390px` centered `MobileShell`, zero horizontal scroll down to `320px`, Light theme only in MVP)

**Project Type**: Full-stack web application (`backend/` + `frontend/` monorepo)

**Constraints**:
- Strict Figma Light semantic palette (`#FFFFFF`, `#F6F6F4`, `#E4E2DC`, `#C84308`, `#BE123C`) — replace stock Zinc Light tokens in `frontend/src/index.css`.
- Zero deferred Group C elements rendered in MVP UI (`FR-016`), documented in `docs/DESIGN.md`.
- Backward compatibility for all existing backend endpoints and tests.

## Constitution Check

| Principle | Status | Verification / Notes |
|---|---|---|
| I. Shared Data Model & Layer Boundaries | **PASS** | `sources` remains shared; `POST /api/sources/preview` and `POST .../check` do NOT perform blocking external scraping; digests remain immutable snapshots. |
| II. Provider-Neutral Connectors & AI Adapters | **PASS** | No new AI provider or connector coupling; URL normalization reuses existing `user_sources` normalization rules. |
| III. Security, Auth & Secret Hygiene | **PASS** | All new user-scoped routes enforce `HttpOnly` JWT cookie / Bearer auth + owner check (`401`/`403`). `DELETE /api/auth/me` clears cookie and invalidates future token use (deleted user → `401`). `POST /api/auth/change-password` verifies current password. |
| IV. Migration-Driven Schema Evolution | **PASS** | Single forward Alembic revision `0018_frontend_mvp_gaps` (`down_revision = "0017_cards_caption_folder"`), verified with `alembic upgrade head` & `alembic check`. |
| V. Verifiable Quality & Honest Failures | **PASS** | Backend verified via `ruff` + `pytest` + migration checks; frontend verified via `typecheck` + `lint` + `vitest` + `build` + visual QA. |
| VI. Spec-First Simplicity (YAGNI) | **PASS** | Zero deferred Group C bloat; reuses existing RTK/axios/shadcn architecture and `MobileShell`. *(Note: `constitution.md` mentions legacy SCSS in Technical Stack; actual repo migrated to Tailwind v4 + shadcn/ui in `AGENTS.md` and `main` — we follow `AGENTS.md` and zero-SCSS rule.)* |

## Project Structure

### Documentation (this feature)
```text
specs/005-figma-frontend-transfer/
├── spec.md                      # Clarified functional specification
├── plan.md                      # This file
├── data-model.md                # DB migration 0018 + frontend state model
├── contracts/
│   └── api-contracts.md         # Locked REST API contracts for parallel worktrees
├── quickstart.md                # End-to-end verification commands
├── checklists/requirements.md   # Spec quality checklist
└── tasks.md                     # Dependency-ordered tasks & executor batching
```

### Parallel Workstream Boundaries (Non-Overlapping)

1. **Worktree A — Backend Gaps (`uPIVO-worktrees/005-backend-gaps`, branch `feat/005-backend-gaps`)**
   - Touches ONLY `backend/**`:
     - `backend/alembic/versions/0018_frontend_mvp_gaps.py`
     - `backend/app/models/{digest,digest_setting,source}.py`
     - `backend/app/schemas/{auth,catalog,digest,favorites,feed}.py`
     - `backend/app/services/{auth,digest,favorites,feed,topics,user_sources}.py`
     - `backend/app/api/{auth,digest,favorites,feed,users}.py`
     - `backend/tests/test_005_backend_gaps.py` (plus targeted updates to existing tests if needed)

2. **Worktree B — Frontend Figma Transfer (`uPIVO-worktrees/005-figma-frontend`, branch `feat/005-figma-frontend`)**
   - Touches ONLY `frontend/**`, `specs/005-figma-frontend-transfer/**`, and `docs/DESIGN.md` (recording deferred Group C items):
     - **Batch 0 (Skeleton & Design System — Neon `executor`):**
       - `frontend/src/index.css` (100% Figma Light tokens, 13 Inter styles, radii, shadows, font-size CSS var)
       - Install missing shadcn/ui primitives (`dialog`, `sheet` or custom bottom-sheet over Radix Dialog, `checkbox`, `switch`, `tabs`) if helpful, and build/update core design system components matching Figma 45-component kit
       - `frontend/src/types/api.ts` (all locked contracts from `contracts/api-contracts.md`)
       - `frontend/src/api/` (`authApi`, `feedApi`, `digestsApi`, `favoritesApi`, `foldersApi`, `sourcesApi`, `interestsApi`, `feedbackApi`)
       - `frontend/src/guest/` (localStorage Guest Sandbox state, curated Russian demo feed/clusters/digests, migration helper)
       - `frontend/src/store/` (`authSlice`, `feedSlice`, `digestsSlice`, `favoritesSlice`, `sourcesSlice`, `interestsSlice`, `uiSlice`, `selectors`)
       - `frontend/src/App.tsx` (complete route table + auth/guest guards + global overlays/toasts)
     - **Batch 1 (Entry, Guest Onboarding, Auth & Profile/Settings — `fast-executor` Helium High):**
       - `WelcomePage`, `LoginPage`, `RegisterPage` (1/3 + guest-shortcut), `OnboardingSourcesPage` (guest 1/2 & auth 2/3), `OnboardingInterestsPage` (guest 2/2 & auth 3/3)
       - `ProfilePage` (auth & guest), `AppSettingsPage` (font size + digest schedule link only), `ChangePasswordPage`, `AboutPage`, `DocumentsPage`, `SessionExpiredPage`
     - **Batch 2 (Feed, Search, Multi-Filters, Breakdown, Cluster & Reader — `fast-executor` Helium High):**
       - Upgrade `FeedPage` (active search, `FilterSheet`, `FilteredFeed` chips + reset, hidden `Не интересно` + Undo card, offline cache banner, empty/end/500/skeleton states)
       - Upgrade `BreakdownPage` (single post + cluster breakdown with `Мнение сообщества` ≥3 comments threshold, `404`, `Источник недоступен`, `Загрузка разбора`, `ShareExportSheet`, `FolderPickerSheet`)
       - Upgrade `ReaderPage` (`Первоисточник открыт` with browser bar & comments)
     - **Batch 3 (Digests, Favorites & Folders, Sources & Interests — `fast-executor` Helium High):**
       - `DigestsPage`, `DigestSettingsPage`, `CreateDigestPage`, `DigestGeneratingPage`, `DigestDetailPage` (with `DigestMenuSheet`, `ShareExportSheet` copy-link + `.md` download)
       - `FavoritesPage` (`Статьи | Папки`), `FolderDetailPage` (`Все | Статьи | Дайджесты`, search, `FolderMenuSheet`, `ConfirmDialog` delete, Undo toast), `CreateFolderSheet`, `FolderPickerSheet`
       - `SourcesPage`, `AddSourceSheet` (`Добавление` → `Проверка` → `Превью` + `Ошибка ссылки`), `BrokenSourcePage` (with `429` countdown timer), `InterestsPage`, `EditInterestsPage` (with `409` duplicate error & unsaved-changes dialog)

## Risks & Mitigations

- **Schema migration compatibility on SQLite vs PostgreSQL:** SQLite tests use `Base.metadata.create_all` while Postgres runs Alembic. Ensure new columns have safe server defaults and nullable constraints so both SQLite and Postgres pass without friction.
- **Parallel branch integration:** Both worktrees code strictly against `contracts/api-contracts.md`. Backend merges/integrates first (or gets verified alongside frontend via local dev server + Vite proxy) before final E2E smoke test.
- **Visual drift from Figma:** Batch 0 locks exact CSS variables (`#C84308`, `#F6F6F4`, `#E4E2DC`, `#BE123C`, `Inter` scale, radii `8/12/14/16/24/999px`) and core components; final verification runs `impeccable detect` + blind `ui-reviewer` at `390px` and `320px`.
