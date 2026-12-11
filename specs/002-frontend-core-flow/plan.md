# Implementation Plan: Frontend Core Flow (Auth, Feed, Breakdown, Reader)

**Branch**: `feat/002-frontend-core-flow` | **Date**: 2026-12-11 | **Spec**: [spec.md](file:///Users/denis/workspace/uPIVO-worktrees/002-frontend-core-flow/specs/002-frontend-core-flow/spec.md)

## Summary

Build the mobile-first (`390px`) UPIVO frontend in `frontend/` using **React + TypeScript + Redux Toolkit + SCSS** on **Vite (Node.js)**, implementing the 5-screen core flow from the Figma prototype (`Приветствие` → `Вход по почте` → `Лента` → `Разбор` [single & cluster layouts] → `Первоисточник`) connected to the existing FastAPI REST API via Vite dev proxy.

## Technical Context

- **Language / Runtime**: TypeScript 5, Node.js (Vite 6)
- **UI Framework**: React 19, `react-router-dom` v7
- **State Management**: Redux Toolkit (`@reduxjs/toolkit`, `react-redux`)
- **Styling**: SCSS Modules (`sass`), Figma Zinc Light design tokens (`Inter` font, `shadcn/ui` palette)
- **Icons**: `lucide-react` (matches `shadcn/ui` icon set in Figma)
- **Testing & Quality**: Vitest, `@testing-library/react`, `@testing-library/user-event`, `jsdom`, ESLint, `tsc --noEmit`
- **Backend Integration**: Existing FastAPI server at `http://127.0.0.1:8000` proxied via `vite.config.ts` (`/api` and `/media`)
- **Target Platform**: Mobile web (`390px` centered frame on desktop, light theme only)

## Constitution Check

- **I. Shared Data Model & Layer Boundaries**: PASS — Frontend reads and writes exclusively via FastAPI REST endpoints.
- **II. Provider-Neutral Connectors & AI Adapters**: N/A (backend only).
- **III. Security, Auth & Secret Hygiene**: PASS — Bearer token sent in `Authorization` header, stored in `localStorage`, cleared on `401` with redirect to `/login`; no secrets committed.
- **IV. Migration-Driven Schema Evolution**: N/A (no DB schema changes).
- **V. Verifiable Quality & Honest Failures**: PASS — `npm run lint`, `npm run typecheck`, `npm run test`, and `npm run build` configured and verified; loading/error states handled explicitly.
- **VI. Spec-First Simplicity (YAGNI)**: PASS — Strictly scoped to the 5 screens and prototype controls; secondary controls are lightweight stubs; plain-text rendering without heavy Markdown/HTML dependencies.
- **Stack & Language Policy (v1.1.0)**: PASS — React + TypeScript + Redux Toolkit + SCSS; specs in English, UI copy/docs/commits in Russian.

## Architecture & Project Structure

```text
frontend/
├── index.html                   # Inter font (Google Fonts), viewport meta, Russian title
├── package.json                 # Scripts: dev, build, lint, typecheck, test
├── tsconfig.json
├── vite.config.ts               # Proxy /api & /media -> http://127.0.0.1:8000, Vitest config
└── src/
    ├── main.tsx                 # Provider + BrowserRouter + App
    ├── App.tsx                  # Routes + AuthGuard + Global Toast
    ├── styles/
    │   ├── _tokens.scss         # Figma Zinc Light colors, spacing, radii, typography
    │   └── global.scss          # Reset, Inter font-family, mobile shell background
    ├── types/
    │   └── api.ts               # TypeScript contracts matching FastAPI schemas
    ├── api/
    │   ├── client.ts            # fetch wrapper, Bearer header, 401 handler
    │   ├── authApi.ts           # POST /api/auth/login
    │   ├── feedApi.ts           # GET /api/feed, GET /api/feed/{item_id}
    │   ├── favoritesApi.ts      # GET/POST/DELETE /api/favorites
    │   └── feedbackApi.ts       # GET/PUT/DELETE /api/users/{user_id}/feedback/...
    ├── store/
    │   ├── index.ts             # configureStore + typed hooks (useAppDispatch, useAppSelector)
    │   ├── authSlice.ts         # Session persistence (localStorage), loginThunk, 401 reset
    │   ├── feedSlice.ts         # Feed list, pagination, scrollY, details cache, bookmarks & reactions sync
    │   └── uiSlice.ts           # Transient toast notifications for stubs & errors
    ├── components/
    │   ├── MobileShell/         # 390px centered frame
    │   ├── TopBar/              # Variants: main ("Лента"), back ("Разбор" / "Вход"), cluster ("Разбор новости"), reader ("Готово")
    │   ├── BottomTabBar/        # 4 tabs (Лента active, Дайджест/Избранное/Ещё stubs)
    │   ├── SourceBadge/         # Cluster & single-source badges
    │   ├── BookmarkButton/      # 44x44 toggle button
    │   ├── ReactionBar/         # Timestamp or Bookmark + like/dislike 44x44 buttons
    │   ├── FeedCard/            # Cluster & Compact card variants
    │   ├── EmptyState/          # End-of-feed / empty feed card
    │   ├── Skeleton/            # Loading placeholders for feed & detail
    │   └── Toast/               # Non-blocking feedback for stubs & errors
    ├── pages/
    │   ├── WelcomePage/         # Screen 1: Приветствие (/)
    │   ├── LoginPage/           # Screen 2: Вход по почте (/login)
    │   ├── FeedPage/            # Screen 3: Лента (/feed) + IntersectionObserver auto-load + scroll restore
    │   ├── BreakdownPage/       # Screen 4: Разбор (/item/:id) — single & cluster layouts
    │   └── ReaderPage/          # Screen 5: Первоисточник (/item/:id/source_reader)
    └── utils/
        ├── formatTime.ts        # Russian relative time ("14 мин назад", "Вчера", etc.)
        └── formatDomain.ts      # Clean hostname/path for Reader top bar
```

## Key Technical Decisions

1. **API Proxy via Vite (`vite.config.ts`)**: Proxy `/api` and `/media` to `http://127.0.0.1:8000` so the frontend works seamlessly with the existing FastAPI backend without modifying backend CORS settings.
2. **Bookmark & Reaction Synchronization**:
   - Feed items carry `is_cluster`, `cluster_id`, and `id`. The target key for favorites and feedback is `cluster:${cluster_id}` when `is_cluster` is true, or `feed_item:${id}` otherwise.
   - After fetching a feed page, `feedSlice` hydrates bookmark state (`GET /api/favorites`) and batch reaction state (`GET /api/users/{user_id}/feedback`) so cards and Breakdown always reflect live persisted state.
   - Optimistic UI updates with rollback + toast on network error keep toggles instant and honest.
3. **Cluster vs. Single Breakdown**:
   - `BreakdownPage` inspects `detail.is_cluster`:
     - `false`: renders the Figma single-item layout (`TopBar: Разбор`, `SourceBadge`, metadata, title, `Ключевые выводы ИИ` card, `ReactionBar`, primary `Открыть первоисточник` button → `/item/:id/source_reader`).
     - `true`: renders the Figma cluster layout (`TopBar: Разбор новости` + bookmark/share/more buttons, `Объединено · N источников` badge, title, summary card, entity/tag chips when present, and `Источники (N)` list with cards linking to external `original_url` or reader).
4. **Auto-Pagination & Scroll Restoration**:
   - `FeedPage` uses an `IntersectionObserver` sentinel at the bottom of the list to fetch the next page (`offset += limit`) automatically while `hasMore` is true — no invented buttons outside the Figma prototype.
   - Scroll position (`scrollY`) is saved to `feedSlice` before navigating to `/item/:id` and restored on return.
5. **Session & 401 Handling**:
   - Session (`{ token, userId, email }`) is stored in `localStorage` under `upivo_session`.
   - Any `401` response in `api/client.ts` dispatches `sessionExpired` in `authSlice`, clears `localStorage`, and redirects to `/login` with an inline notice `"Сессия истекла, войдите снова"`.
