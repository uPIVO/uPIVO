# Frontend State, Route Guard & UI Flow Contract

**Feature**: `008-guest-live-pipeline` | **Date**: 2026-12-21 | **Spec**: [`spec.md`](../spec.md)

---

## 1. Four-Mode State Matrix (`frontend/src/store/authSlice.ts` & `selectors.ts`)

| Mode | `auth.mode` | `auth.session` | `selectIsDemoMode` | `selectIsLiveGuest` | `selectIsRegisteredUser` | `selectHasServerSession` | Backend API Calls |
|---|---|---|---|---|---|---|---|
| **Unauthenticated** | `'unauthenticated'` | `null` | `false` | `false` | `false` | `false` | Only `/api/auth/*`, `/api/sources/preview`, `/api/onboarding/guest-complete` |
| **Demo Mode** | `'demo'` | `null` | **`true`** | `false` | `false` | `false` | **0** collection, **0** AI, **0** feed/initial-run API calls (static `demoData.ts` + localStorage sandbox) |
| **Live Guest** | `'guest_live'` | `{ userId, email: null, isGuest: true }` | `false` | **`true`** | `false` | **`true`** | Full real backend API parity (`/api/feed`, `/api/onboarding/initial-run`, `/api/users/{id}/*`, `/api/favorites`, `/api/digests`, `/api/auth/guest/upgrade`, `DELETE /api/auth/me`) |
| **Registered** | `'authenticated'` | `{ userId, email: string, isGuest: false }` | `false` | `false` | **`true`** | **`true`** | Full real backend API + `/api/auth/change-password` |

> **Compile-time safety rule**: `selectIsGuestMode` is **removed** and replaced with `selectIsDemoMode` across all 14 content pages, `AppSettingsPage`, and `useBookmarkFlow`. TypeScript `tsc --noEmit` verifies that zero pages accidentally fall back to static demo content when `session.isGuest === true`.

---

## 2. Route Guard Matrix (`frontend/src/App.tsx`)

| Route(s) | Guard | Unauthenticated | Demo Mode | Live Guest | Registered |
|---|---|---|---|---|---|
| `/` | `WelcomeGuard` | Allow (`WelcomePage`; shows `guestExpiredNotice` if set) | Redirect `/feed` | Redirect `/feed` | Redirect `/feed` |
| `/login` | `UnauthenticatedOnly` | Allow | Allow | **Allow** (switch to existing account) | Redirect `/feed` |
| `/register` | `RegisterRouteGuard` | Allow (fresh 3-step or blocked-draft migration) | Allow (fresh 3-step; 0 demo migration) | **Allow** (in-place upgrade via `/api/auth/guest/upgrade`) | Redirect `/feed` (if entered registered) |
| `/onboarding/sources`, `/onboarding/interests` | Unguarded | Allow (draft mode + Demo button on Sources) | Allow (entering Sources exits Demo Mode cleanly) | Allow (server-backed; no Demo button; completion idempotent) | Allow (server-backed 3-step; no Demo button) |
| `/feed`, `/item/*`, `/digests/*`, `/favorites/*`, `/sources/*`, `/interests/*`, `/profile`, `/settings` | `RequireSessionOrDemo` | Redirect **`/`** (`WelcomePage`) — or `/session-expired` if registered `sessionExpiredFlag` — or `BootErrorView` on network boot error | Allow (static sandbox) | Allow (real server-backed) | Allow (real server-backed) |
| `/settings/password` | `RequireRegisteredOnly` | Redirect `/login` (or `/session-expired`) | Redirect `/login` | **Redirect `/profile`** (guests have no password) | Allow |
| `/session-expired`, `/about`, `/documents` | Unguarded | Allow | Allow | Allow | Allow |

---

## 3. Page-by-Page Behavior & Russian UI Copy Contract

All user-facing copy complies with `docs/DESIGN.md` glossary (no «Кластер», «Ранжирование», «Умная лента», or raw technical codes).

### 3.1 `WelcomePage` (`frontend/src/pages/WelcomePage/WelcomePage.tsx`)
- Renders existing «Начать настройку» (`/onboarding/sources`) and «Войти» (`/login`).
- When `selectGuestExpiredNotice` is non-null: displays `InfoBanner tone="warning"` with description:
  `«Гостевая сессия истекла — настройте источники заново или войдите в аккаунт»`
  and clears the notice when the user clicks «Начать настройку» or «Войти».

### 3.2 `OnboardingSourcesPage` (`frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx`)
- **If `!session`** (Unauthenticated or returning from Demo Mode):
  - Step indicator: `Шаг 1 из 2`.
  - If entering while `mode === 'demo'`: clears Demo Mode flag (`exitDemoMode()`) so the user starts clean real source setup without mixing demo state.
  - Draft sources live only in `localStorage` (`upivo_guest_v1`, validated via `POST /api/sources/preview`).
  - Primary CTA **«Продолжить»** (`bg-action-primary`, `>= 44px` height): disabled when `items.length === 0 || submitting`.
  - Dedicated secondary button **«Открыть демо без настройки»** (`variant="outline"`, `>= 44px` height): **always enabled** (even at 0 sources and even if draft sources were added). Clicking it dispatches `enterDemoMode()` (writes `demoMode: true` in `upivo_guest_v1`, resets domain slices) and navigates directly to `/feed` (`replace: true`) with **0** server collection/AI calls.
- **If `session` exists** (Registered post-registration `Шаг 2 из 3`, or Live Guest revisit):
  - **Demo Mode button is NOT rendered** (FR-003, US-2 AS-5).

### 3.3 `OnboardingInterestsPage` (`frontend/src/pages/OnboardingInterestsPage/OnboardingInterestsPage.tsx`)
- **If `!session`** (Unauthenticated draft mode):
  - Draft interests live in `localStorage`.
  - Both **«Перейти в ленту»** and **«Пропустить»** guard against double-clicks (`finishingRef` + `completing` state) and dispatch `completeGuestOnboardingThunk({ clientKey, sources, interests })` → `POST /api/onboarding/guest-complete`.
  - **On `202` / `200` success**: clears local draft (`clearGuestState()`), sets `upivo_live_guest_hint_v1`, populates `auth.session = { userId, email: null, isGuest: true }`, `auth.mode = 'guest_live'`, populates `onboarding.run = payload.initial_run`, resets stale domain slices (`feed`, `sources`, `interests`, `digests`, `favorites`), navigates immediately to `/feed` (`replace: true`).
  - **On `429` (`guest_live_run_rate_limited`) or `503` (`guest_live_runs_paused`)**:
    - **Stays on `/onboarding/interests`**; keeps local draft sources & interests untouched in `localStorage`.
    - Renders an inline warning/danger `Card` / `InfoBanner` with plain Russian copy (server `detail` or safe fallback, incl. retry wait info if present) and three full-width (`>= 44px`) action buttons (FR-010, US-4 AS-3):
      1. **«Создать аккаунт»** (primary) → `navigate('/register', { state: { fromBlockedDraft: true } })`
      2. **«Войти»** (outline) → `navigate('/login')`
      3. **«Открыть демо»** (ghost/outline) → `dispatch(enterDemoMode())` + `navigate('/feed', { replace: true })`
  - **On `422` / network error**: stays on screen with honest Russian error banner and preserves draft so the user can retry or go back to fix sources.
- **If `session` exists** (Registered or Live Guest revisit):
  - Calls `completeOnboardingThunk()` → `POST /api/onboarding/complete` (idempotent!) → navigates to `/feed` (`replace: true`).

### 3.4 `FeedPage` (`frontend/src/pages/FeedPage/FeedPage.tsx`)
- **Demo Mode (`isDemo === true`)**:
  - Hydrates `DEMO_FEED_ITEMS` / `DEMO_FEED_DETAILS`; makes **0** backend requests (`/api/feed`, `/api/onboarding/initial-run` never called).
  - Renders a clear, non-intrusive Russian Demo Mode indicator (`InfoBanner tone="primary"`) above the feed cards:
    - Title: `«Демо-режим»`
    - Description: `«Показаны примеры публикаций. Добавьте свои источники, чтобы собрать живую ленту.»`
    - Actions: **«Настроить источники»** (dispatches `exitDemoMode()`, navigates to `/onboarding/sources`) and **«Создать аккаунт»** (navigates to `/register`).
- **Live Guest (`isLiveGuest === true`) & Registered (`isRegistered === true`)**:
  - Identical live server feed + `fetchInitialRunStatusThunk` + visibility-aware 3s polling while `isInitialRunActive` + filter-preserving auto-reload on terminal transition (`completed`, `completed_with_warnings`, `failed`).
  - Never falls back to `DEMO_FEED_ITEMS` (including when `isCompletedEmptyFeed` is true — shows clear Russian empty-result `EmptyState`).
  - If manual retry (`retryInitialRunThunk`) returns `429` or `503` for a Live Guest, displays the honest Russian error inside the failure banner (`onboardingError`) without resetting `can_retry` or entering an infinite loader.

### 3.5 `RegisterPage` (`frontend/src/pages/RegisterPage/RegisterPage.tsx`)
Captures entry origin once at mount:
1. **Live Guest upgrade** (`session?.isGuest === true`):
   - Hides `Шаг 1 из 3` progress indicator; back goes to `/profile`; button label `«Создать аккаунт»`.
   - Dispatches `upgradeGuestThunk({ email, password })` → `POST /api/auth/guest/upgrade`.
   - On success: updates `auth.session = { userId, email, isGuest: false }`, `auth.mode = 'authenticated'`, clears `upivo_live_guest_hint_v1`, **preserves** `onboarding.run` and loaded feed/sources/interests, does **NOT** call `completeOnboardingThunk()`, shows toast `«Аккаунт создан, ваши данные сохранены»`, navigates to `/feed` (`replace: true`).
2. **Blocked onboarding draft** (`location.state?.fromBlockedDraft === true`, `!session`, `loadGuestState().sources.length > 0`):
   - Hides `Шаг 1 из 3` progress indicator; back goes to `/onboarding/interests`; button label `«Создать аккаунт»`.
   - Dispatches `registerThunk({ email, password, migrateGuest: true })` → `POST /api/auth/register` + `POST /api/auth/login` + `migrateGuestDataToAccount` → if `migratedSources >= 1`, dispatches `completeOnboardingThunk()` → navigates to `/feed` (`replace: true`).
3. **Demo Mode OR fresh visitor** (`!session` and not `fromBlockedDraft`):
   - Shows `Шаг 1 из 3` progress indicator; button label `«Продолжить»`.
   - Dispatches `registerThunk({ email, password, migrateGuest: false })` → clears any demo/draft state (`discardGuestDraft()`), migrates **0** demo items, navigates to `/onboarding/sources` (`replace: true`).

### 3.6 `LoginPage` (`frontend/src/pages/LoginPage/LoginPage.tsx`)
- `loginThunk` calls `POST /api/auth/login` (overwrites `upivo_session` cookie), clears `upivo_live_guest_hint_v1`, `upivo_guest_v1`, `upivo_feed_cache_v1`, and resets all domain slices (`feed`, `sources`, `interests`, `digests`, `favorites`, `onboarding`). Subsequent logout returns to `/`, never back to the previous guest workspace.

### 3.7 `ProfilePage` (`frontend/src/pages/ProfilePage/ProfilePage.tsx`)
- **Registered (`isRegistered`)**: unchanged (email avatar, server counts, «Сменить пароль», «Выйти из аккаунта», «Удалить аккаунт»).
- **Live Guest (`isLiveGuest`)**:
  - TopBar title: `«Профиль (гость)»`.
  - Upgrade card: title `«Сохраните свою ленту»`, description `«Создайте аккаунт, чтобы сохранить источники, темы, закладки и дайджесты и открыть их на любом устройстве.»`, buttons **«Создать аккаунт»** (`/register`) and **«Войти»** (`/login`).
  - Loads real server `loadSourcesThunk()` and `loadInterestsThunk()` and displays real counts (`${sourcesCount} подключено`, `${interestsCount} тем в списке`).
  - Does **NOT** show «Сменить пароль».
  - Shows explicit destructive row **«Выйти и сбросить гостевые данные»** opening `ConfirmDialog`:
    - Title: `«Сбросить гостевые данные?»`
    - Description: `«Временные источники, темы, закладки, папки и дайджесты будут удалены без возможности восстановления. Чтобы сохранить их, сначала создайте аккаунт.»`
    - Confirm label: `«Сбросить и выйти»` (`variant="destructive"`).
    - Action: dispatches `deleteAccountThunk()` (`DELETE /api/auth/me`), clears `upivo_live_guest_hint_v1` & local caches, shows toast `«Гостевые данные сброшены»`, navigates to `/` (`replace: true`).
- **Demo Mode (`isDemo`)**:
  - TopBar title: `«Профиль (демо)»`.
  - Demo card: title `«Демо-режим»`, description `«Показаны примеры публикаций и дайджестов. Настройте свои источники для живой ленты или создайте аккаунт.»`, buttons **«Настроить свои источники»** (`exitDemoMode()` → `/onboarding/sources`), **«Создать аккаунт»** (`/register`), **«Войти»** (`/login`).
  - Local counts from demo sandbox; destructive/exit row **«Выйти из демо-режима»** (`exitDemoMode()` → `/`).

### 3.8 `App.tsx` & `authSlice.ts` Session-Expiration Handling
- **Boot `401` on `GET /api/auth/me`**:
  - Backend clears stale `upivo_session` cookie on the `401` response.
  - If `hasLiveGuestHint()` is true: clears hint, clears offline feed cache & guest storage, sets `guestExpiredNotice = 'Гостевая сессия истекла — настройте источники заново или войдите в аккаунт'`, `mode = 'unauthenticated'` → lands cleanly on `/` (`WelcomePage`) showing the notice.
  - Else if `isDemoModeActive()` is true: sets `mode = 'demo'`.
  - Else: `mode = 'unauthenticated'`.
- **Mid-use `401` (`onUnauthorized` in `client.ts`)**:
  - If `state.session?.isGuest === true`: clears `upivo_live_guest_hint_v1`, clears offline feed cache, sets `session = null`, `mode = 'unauthenticated'`, `sessionExpiredFlag = false`, `guestExpiredNotice = 'Гостевая сессия истекла — настройте источники заново или войдите в аккаунт'`, triggers best-effort `POST /api/auth/logout` to drop any stale cookie, and `RequireSessionOrDemo` redirects cleanly to `/` (`WelcomePage`).
  - If `state.session && !state.session.isGuest`: unchanged (`sessionExpiredFlag = true`, redirects to `/session-expired`).

---

## 4. `docs/DESIGN.md` Synchronization Checklist

During implementation, update `docs/DESIGN.md` to record:
1. Glossary distinction: **«Гостевой режим»** (active server-backed temporary workspace with real initial run) vs **«Демо-режим»** (explicit opt-in static sample preview entered via `OnboardingSourcesPage`).
2. `Источники (гость)`: add secondary button «Открыть демо без настройки» (always enabled, hidden for registered users).
3. `Интересы и темы (гость)`: add rate-limited / paused block state with «Создать аккаунт», «Войти», «Открыть демо».
4. `Лента и поиск`: add Demo Mode banner state («Демо-режим» + «Настроить источники» / «Создать аккаунт»).
5. `Профиль (гость)` & `Профиль (демо)`: document Live Guest upgrade CTA + «Выйти и сбросить гостевые данные» confirmation dialog, and Demo Mode profile actions.
6. `Приветствие`: document expired guest session notice banner.
