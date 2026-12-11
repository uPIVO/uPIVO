# Tasks: Frontend Core Flow (Auth, Feed, Breakdown, Reader)

**Input**: Design documents from `specs/002-frontend-core-flow/`
**Prerequisites**: `plan.md`, `spec.md`, `quickstart.md`

## Phase 1: Project Setup & Design Tokens

- [x] **T001** Initialize Vite + React 19 + TypeScript project in `frontend/` (`package.json`, `tsconfig.json`, `vite.config.ts` with `/api` and `/media` proxy to `http://127.0.0.1:8000`, ESLint, Vitest + Testing Library + `jsdom`, `sass`, `lucide-react`, `@reduxjs/toolkit`, `react-redux`, `react-router-dom`) and update `frontend/README.md`.
- [x] **T002** Create Figma Zinc Light design tokens and global styles in `frontend/src/styles/_tokens.scss`, `frontend/src/styles/global.scss`, and `frontend/index.html` (`Inter` font, mobile viewport, Russian title).

## Phase 2: API Layer & Redux Store

- [x] **T003** Define TypeScript API contracts in `frontend/src/types/api.ts` matching FastAPI schemas (`LoginResponse`, `FeedItemListItem`, `PaginatedFeedResponse`, `FeedItemDetail`, `FavoriteItemResponse`, `FeedbackResponse`).
- [x] **T004** Implement `frontend/src/api/client.ts` (Bearer token injection, JSON/204 handling, `401` callback) and endpoint modules (`authApi.ts`, `feedApi.ts`, `favoritesApi.ts`, `feedbackApi.ts`).
- [x] **T005** Implement Redux store (`frontend/src/store/index.ts`), `authSlice.ts` (`localStorage` persistence, `loginThunk`, `sessionExpired`), `feedSlice.ts` (pagination, `scrollY`, details cache, bookmark/reaction hydration + optimistic toggles with rollback), and `uiSlice.ts` (toast state).
- [x] **T006** Implement date/domain helpers in `frontend/src/utils/formatTime.ts` and `frontend/src/utils/formatDomain.ts`.

## Phase 3: Reusable UI Components (Figma Prototype)

- [x] **T007** Implement layout & navigation components: `MobileShell`, `TopBar` (main/back/cluster/reader variants), `BottomTabBar` (4 tabs, stubs for non-Feed tabs), `Toast`, and `Skeleton` under `frontend/src/components/`.
- [x] **T008** Implement content components: `SourceBadge`, `BookmarkButton`, `ReactionBar`, `FeedCard` (Cluster & Compact variants), and `EmptyState` under `frontend/src/components/`.

## Phase 4: 5 Core Screens & Routing

- [x] **T009** Implement `WelcomePage` (`/`) and `LoginPage` (`/login`) with validation, password visibility toggle, inline Russian error states, session-expired banner, and safe stub actions (`Создать аккаунт`, `Забыли пароль?`, `Yandex`/`VK`).
- [x] **T010** Implement `FeedPage` (`/feed`) with `FeedCard` list, `IntersectionObserver` auto-pagination, scroll position save/restore via Redux, `EmptyState`, loading skeletons, error retry, and stub feedback for search/filter/tabs.
- [x] **T011** Implement `BreakdownPage` (`/item/:id`) supporting both single-item layout (`Разбор`, `Ключевые выводы ИИ`, `ReactionBar`, `Открыть первоисточник` → `/item/:id/source_reader`) and cluster layout (`Разбор новости`, `Объединено · N источников`, summary card, entity chips, `Источники (N)` list).
- [x] **T012** Implement `ReaderPage` (`/item/:id/source_reader`) rendering plain-text `body_text` paragraphs + images, fallback when `body_text` is empty, `Готово` back button, domain label, and safe external `original_url` link (`target="_blank" rel="noopener noreferrer"`).
- [x] **T013** Wire `frontend/src/App.tsx` and `frontend/src/main.tsx` with `BrowserRouter`, auth guards (redirect authenticated users from `/` to `/feed`, unauthenticated users to `/login`), `401` handler binding, and global `Toast`.

## Phase 5: Unit Tests & Verification

- [x] **T014** Add unit tests (Vitest + React Testing Library) covering `authSlice` & `401` handling, `feedSlice` (pagination, bookmark/reaction sync + rollback), `LoginPage`, `FeedCard`, `BreakdownPage` (single + cluster), and `ReaderPage`.
- [x] **T015** Run `npm run lint`, `npm run typecheck`, `npm run test`, and `npm run build` in `frontend/` and fix any issues.

## Execution Batching Plan

- **Batch 1 (single `executor` in `/Users/denis/workspace/uPIVO-worktrees/002-frontend-core-flow`)**: T001–T015 as one cohesive vertical slice (setup → API/Redux → UI components → 5 screens → tests & build verification), since all files live in the newly created `frontend/` directory with tight type/style coupling.
- **Review (`reviewer`)**: Independent code review of the full diff against `spec.md`, `plan.md`, and `docs/DESIGN.md`, followed by up to 2 fix iterations if needed.
