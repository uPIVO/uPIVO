# Feature Specification: Complete Figma Mobile Frontend Transfer & Supporting Backend Gaps

**Feature Branch**: `feat/005-figma-frontend`

**Created**: 2026-12-20

**Status**: Clarified

**Input**: Transfer 100% of the finalized Figma mobile design (`ui kit`, right-side main sections, ignoring the legacy left-side prototype) to the UPIVO web frontend, implement all 6 missing Group A backend capabilities in parallel, use local-storage guest mode with demo feed and post-signup migration, keep MVP mobile-only (`390px`) and light-theme-only without post notes, and explicitly record all deferred Group C items so they are not rendered in MVP UI and not forgotten.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Visual Fidelity, Design System & Core Navigation Shell (Priority: P1)

A user opens UPIVO on a mobile screen (or mobile-width viewport) and experiences the exact visual design locked in Figma: warm terracotta primary actions (`#C84308`), crisp white screen backgrounds (`#FFFFFF`), soft stone cards (`#F6F6F4`) with `#E4E2DC` borders, cool carmine error/destructive states (`#BE123C`), `Inter` typography scale, exact border radii and shadows, and a 4-tab bottom navigation bar (`Лента`, `Дайджест`, `Избранное`, `Ещё`) that hides on pushed detail screens.

**Why this priority**: Visual fidelity to the finalized Figma design is the primary user request and the foundation for every screen in the product.

**Independent Test**: Open any primary tab (`Лента`, `Дайджест`, `Избранное`, `Ещё`) and any pushed detail screen at `390px` viewport width; verify all colors, typography sizes/weights, card borders, radii, icons (`Library` for Sources, `Bookmark` for saving), and navigation bar visibility match Figma with zero horizontal overflow and ≥44×44px tap targets.

**Acceptance Scenarios**:

1. **Given** a user views any primary screen, **When** inspecting surface colors, primary buttons, cards, error states, and typography, **Then** every token matches the Figma `Light` semantic palette (`#FFFFFF` screen, `#F6F6F4` card, `#E4E2DC` border, `#C84308` primary action, `#BE123C` danger) and `Inter` type scale.
2. **Given** a user navigates between the 4 bottom tabs (`Лента`, `Дайджест`, `Избранное`, `Ещё`), **When** tapping any tab, **Then** the corresponding section opens immediately without placeholder toasts and highlights the active tab.
3. **Given** a user opens a pushed detail screen (`Полный разбор`, `Разбор кластера`, `Тематический дайджест`, `Первоисточник открыт`, or `404`), **When** viewing the screen, **Then** the bottom tab bar is hidden and a top bar with a back control is displayed.

---

### User Story 2 - Guest Onboarding, Registration & Account Security (Priority: P1)

A new visitor can either start configuring UPIVO immediately as a guest (`Приветствие` → `Источники (гость)` → `Интересы и темы (гость)` → `Лента` with local demo content and `Профиль (гость)`) or create a full account (`Регистрация` 1/3 with two separate 152-FZ consent checkboxes → `Источники` 2/3 → `Интересы и темы` 3/3 → `Лента`). Returning users sign in via email/password, and authenticated users can change their password, log out with confirmation, or permanently delete their account.

**Why this priority**: Entry flows (guest start, registration, login) gate access to all other features and must work end-to-end without blocked/stubbed steps (such as unbuilt OTP or OAuth).

**Independent Test**: Complete the guest onboarding flow without an account, verify demo feed + `Профиль (гость)`, then register a new account from `Профиль (гость)` and verify that guest-configured sources and interests are migrated to the new account; also test password change, logout confirmation, and account deletion.

**Acceptance Scenarios**:

1. **Given** an unauthenticated visitor on `Приветствие`, **When** they tap `Начать настройку`, add sources on step 1/2, add or skip interests on step 2/2, and continue, **Then** their guest sources and interests are saved locally, they enter `Лента` populated with local demo items, and the `Ещё` tab shows `Профиль (гость)` with `Создать аккаунт` and `Войти` prompts.
2. **Given** a user on `Регистрация` (step 1/3), **When** they enter a valid email, a password (8–128 characters) with matching confirmation, and check both separate 152-FZ checkboxes (`Принимаю условия сервиса` and `Даю согласие на обработку персональных данных`), **Then** their account is created, they are automatically signed in, any locally stored guest sources/interests are synced to their account, and they proceed to onboarding steps 2/3 (`Источники`) and 3/3 (`Интересы и темы`).
3. **Given** a user on `Регистрация` submits an already-registered email, mismatched passwords, invalid password length, or leaves either 152-FZ checkbox unchecked, **When** they tap `Продолжить`, **Then** clear inline validation/conflict errors are displayed and submission is prevented.
4. **Given** an authenticated user in `Профиль`, **When** they submit valid current and new passwords on `Смена пароля`, **Then** their password is updated and subsequent login requires the new password.
5. **Given** an authenticated user confirms account deletion in `Удаление аккаунта`, **When** confirmed, **Then** their account and session are permanently removed and they are returned to `Приветствие`.

---

### User Story 3 - Feed, Search, Multi-Filters, Post/Cluster Breakdown & Reader (Priority: P1)

A user browses their personalized feed, searches posts by text, filters by multiple platforms (`Telegram`, `Habr`, `Reddit`, `YouTube`) and/or specific sources via the filter bottom sheet, reacts (`Интересно` / `Не интересно` with inline hidden+Undo state), bookmarks items into folders, and opens single-post breakdowns, cluster breakdowns (with grouped sources list and community opinion when 3+ comments exist), or the original source reader.

**Why this priority**: Reading, searching, and filtering the feed is the core daily value loop of UPIVO.

**Independent Test**: Load the feed, apply a text query and a multi-platform + specific-source filter combination, verify filtered results and active filter chips + `Сбросить всё`, open a single post and a cluster breakdown, verify 3+ comments threshold for `Мнение сообщества`, test `Не интересно` + `Отменить`, and verify all empty/loading/error/offline states.

**Acceptance Scenarios**:

1. **Given** an authenticated user on `Лента и поиск`, **When** they enter a search query in `SearchBar`, **Then** the feed displays matching publications with a result count (`Найдено N публикаций`), or `Ничего не найдено` with a `Сбросить поиск` action when zero results match.
2. **Given** a user opens `Шторка фильтров`, selects multiple platforms (e.g., `Habr` and `Telegram`) and/or specific user sources, and taps `Применить фильтры`, **Then** `Отфильтрованная лента` displays active filter chips, a `Сбросить всё` control, result count, and only publications matching the selected criteria.
3. **Given** a user taps `Не интересно` on a feed card, **When** the reaction is recorded, **Then** the card transitions to the hidden state (`Скрыто из вашей ленты / Учтём это и будем реже показывать похожие темы`) with an `Отменить` button and a confirmation toast (`Оценка сохранена`); tapping `Отменить` restores the card and removes the reaction.
4. **Given** a user opens `Полный разбор и реакция` or `Разбор кластера и сущности`, **When** the item has 3 or more comments, **Then** the `Мнение сообщества` block is shown; when fewer than 3 comments exist, the block is omitted.
5. **Given** a user requests a deleted or disabled item, **When** the detail screen loads, **Then** the `404` state (`Пост или дайджест не найден`) is shown with a `Вернуться в ленту` action; when the feed has no sources, `Пустая лента` with `Добавить источник` is shown; at the end of loaded items, `Конец свежего` with `Открыть дайджест` is shown; while loading, skeleton placeholders (`Первичная синхронизация` / `Загрузка разбора`) are shown.

---

### User Story 4 - Digests: Periodic Settings, On-Demand Thematic Generation, Reading, Export & Deletion (Priority: P2)

A user views their digests hub (`Сегодня / За неделю`, scheduled digest card, history list with 3-day retention indicators), configures periodic digest settings (type `Общий / По теме`, period, selected sources, schedule time), generates a general or thematic digest on demand with a loading state, reads the generated digest snapshot, saves it to favorites, exports it to Markdown or copies a link, or deletes it from the digest menu.

**Why this priority**: Digests are the second flagship tab of UPIVO and already have core backend generation; adding settings persistence, source selection, and deletion completes the full Figma flow.

**Independent Test**: Open `Дайджесты`, update periodic settings (period, default type, source selection, schedule time), generate a thematic digest for a custom topic, verify loading → detail view → bookmark → Markdown export → delete digest via `Меню дайджеста`.

**Acceptance Scenarios**:

1. **Given** an authenticated user on `Дайджесты`, **When** they open `Настройки периодического дайджеста`, select type (`Общий` or `По теме`), period (`Сегодня` / `За неделю`), specific sources, and schedule time (e.g., `20:00`), and tap `Сохранить и собрать`, **Then** settings are persisted and a digest generation flow begins.
2. **Given** a user on `Создание тематического дайджеста`, **When** they submit an empty topic in `По теме` mode, **Then** inline validation (`Введите тему дайджеста`) blocks submission; when they enter a valid topic and submit, `Ожидание генерации дайджеста` is shown until the digest is ready and opens `Тематический дайджест` (or shows `За сегодня нового нет` if no items matched, or `Ошибка генерации` with retry on failure).
3. **Given** a user views `Тематический дайджест`, **When** they open `Поделиться и экспорт`, **Then** they can copy a link to the digest or download it as a `.md` Markdown file (without any unbuilt Telegram-bot option).
4. **Given** a user opens `Меню дайджеста` on a digest and selects `Удалить`, **When** confirmed, **Then** the digest is permanently deleted and removed from `Дайджесты` and `Избранное`.

---

### User Story 5 - Favorites & Folders Management (Priority: P2)

A user manages saved posts and digests across two views (`Статьи | Папки`): viewing all saved items, organizing them into custom folders (plus the system `Без папки` group), choosing a folder via the `Выбор папки` bottom sheet when bookmarking, creating/renaming/deleting folders, searching and filtering inside a folder (`Все | Статьи | Дайджесты`), and removing bookmarks with an Undo toast.

**Why this priority**: Favorites and folders form the third primary tab and rely on the missing folder-deletion endpoint to avoid dead-end folder management.

**Independent Test**: Bookmark a post and a digest, create a new folder, assign an item to it via `Выбор папки`, open the folder, filter by `Статьи` / `Дайджесты`, rename the folder, delete the folder and verify its items remain accessible under `Без папки`, and test unbookmark + Undo.

**Acceptance Scenarios**:

1. **Given** a user taps `BookmarkButton` on a post or digest, **When** saving an item, **Then** `Выбор папки` allows selecting a folder (or `Без папки`) and persists the bookmark; removing a bookmark shows a toast (`Материал убран из избранного`) with `Отменить` that restores it.
2. **Given** a user on `Список папок`, **When** they create a folder (name 1–255 chars, optional description), rename it via `Меню папки`, or delete it via `Удаление папки` confirmation dialog, **Then** the folder list updates immediately, and deleting a folder preserves all its saved items in `Без папки`.
3. **Given** a user opens `Внутри папки`, **When** viewing filter controls, **Then** only `Все`, `Статьи`, and `Дайджесты` are shown (no `С заметкой` tab and no note fields anywhere).

---

### User Story 6 - Sources & Interests Management (Priority: P2)

A user manages their subscribed sources (`Telegram`, `Habr`, `Reddit`, `YouTube` only) from `Мои источники`: adding a source via the multi-step bottom sheet (`Добавление источника` → URL validation & platform auto-detection → `Превью источника` with editable name), viewing source health status (`Активен`, `Синхронизация`, `Ошибка`, `Отключён`), inspecting broken source details (`Детали сломанного источника`) to replace its URL, disable it, or trigger a manual re-check (handling `429` rate limit with countdown timer), and deleting sources with confirmation. Users also view and batch-edit their flat list of interest phrases on `Настройка интересов` → `Редактирование интересов` with duplicate (`409`) handling and unsaved-changes confirmation.

**Why this priority**: Sources and interests directly control what appears in the feed and digests.

**Independent Test**: Add a valid source URL, test invalid URL (`422`) error state, inspect a broken source's details, replace its URL, trigger manual re-check and verify `429` cooldown display, delete a source with confirmation; then open `Настройка интересов`, edit interests on `Редактирование интересов`, test duplicate `409` error and `Выход без сохранения` dialog.

**Acceptance Scenarios**:

1. **Given** a user opens `Добавление источника` and enters a URL, **When** the platform (`Telegram`, `Habr`, `Reddit`, `YouTube`) is auto-detected, **Then** `Превью источника` lets them edit the source name and add it; invalid URLs display `Ошибка ссылки` without closing the sheet.
2. **Given** a source has an error status, **When** the user opens `Детали сломанного источника`, **Then** they see the failure reason and last sync time, and can `Заменить ссылку`, `Отключить источник`, or `Проверить снова`; if rate-limited (`429`), the screen shows a countdown timer and disables retry until the cooldown expires.
3. **Given** a user on `Редактирование интересов`, **When** they add a phrase already in their list (case-insensitive), **Then** an inline duplicate error (`Эта тема уже есть в вашем списке`) is displayed; if they tap back with unsaved changes, `Выход без сохранения` prompts to `Сохранить` or `Не сохранять`.

---

### User Story 7 - Profile, App Settings & Project Info (Priority: P3)

An authenticated user views their profile (`Профиль`), accesses `Источники`, `Интересы`, `Настройки приложения` (font size stepper and link to digest schedule — without theme switcher or push notifications), `О проекте Upivo`, `Документы` (`Конфиденциальность / Условия`), `Сменить пароль`, `Выйти из аккаунта`, and `Удалить аккаунт`.

**Why this priority**: Completes the 4th bottom tab (`Ещё`) and legal/account hygiene requirements.

**Independent Test**: Open `Ещё`, verify profile card (without tariff/quota block), adjust font size in `Настройки приложения` and verify it persists across reload, open `О проекте Upivo` and `Документы`, and verify `Смена пароля`, `Выход`, and `Удалить аккаунт` flows.

**Acceptance Scenarios**:

1. **Given** an authenticated user on `Профиль`, **When** viewing the screen, **Then** their initials, email, navigation rows (`Источники`, `Интересы`, `Настройки приложения`, `О проекте Upivo`), and account actions (`Сменить пароль`, `Выйти из аккаунта`, `Удалить аккаунт`) are displayed, and no tariff/quota cards are rendered.
2. **Given** a user in `Настройки приложения`, **When** they change `Размер шрифта`, **Then** the chosen reading font size applies immediately and persists locally across page reloads; no dark-theme switcher or push-notification toggle is displayed.

---

### Edge Cases

- **Session expiration (`401`)**: When an authenticated user's session expires mid-use, the app displays the `Сессия истекла 401` state with `Войти снова` rather than crashing or looping infinitely.
- **Offline / network failure**: When network requests fail while cached feed data exists locally, the feed displays the `Офлайн-режим с чтением кэша` banner above cached cards; when no cache exists and a 5xx/network error occurs, `Ошибка сервера 500` with `Повторить` is shown.
- **Guest → Authenticated migration conflicts**: When a guest who completed guest onboarding registers a new account from inside the app, they only fill in step 1 (email, password, confirm password, 2 checkboxes); guest-configured sources and interests are automatically migrated (ignoring duplicate `409`/existing conflicts gracefully) and they go directly to `Лента` without repeating onboarding steps 2/3 and 3/3. When signing into an existing account, local guest draft data is cleared without merging into the existing profile.
- **Returning guest**: Once a visitor completes guest onboarding, reopening the app opens `Лента` directly instead of returning to `Приветствие`.
- **Long text and missing metadata**: Missing post titles fall back to `Без названия`; feed card titles clamp to 2 lines; summaries clamp to 250 characters; cluster source counts above 99 display `99+`; cluster related items collapse after 5 items; folder names clamp to 1 line.
- **Rate-limited source re-check (`429`)**: If a user triggers manual source re-check too frequently, the backend returns `429` with a `Retry-After` interval and the UI displays a live countdown timer disabling repeated clicks until it reaches zero.
- **Account deletion & active sessions**: Deleting an account clears the session cookie immediately and ensures any cached tokens are rejected with `401` on subsequent requests.

## Requirements *(mandatory)*

### Functional Requirements

#### Design System & Mobile Shell
- **FR-001**: The frontend MUST implement the exact Figma `Light` semantic color tokens (`#FFFFFF` screen/elevated, `#F6F6F4` card, `#F1F0EC` subtle, `#E4E2DC` default border, `#C84308` primary action, `#A63606` primary pressed, `#FFF3EC` primary soft, `#BE123C` danger/destructive, `#FFE4E6` danger surface, `#FDA4AF` danger border, plus all status and platform colors), `Inter` typography scale (13 styles), border radii (`4/8/12/14/16/24/999px`), and card/overlay shadows.
- **FR-002**: The frontend MUST render strictly as a mobile-first application (`390px` base layout centered on larger viewports) in Light theme only, with zero horizontal scrolling down to `320px`, ≥44×44px interactive tap targets, `Library` icon for Sources, and `Bookmark` icon for all save actions.
- **FR-003**: All UI copy MUST comply with the terminology rules in `docs/DESIGN.md` (no «Кластер», «Ранжирование», «Умная лента», «Разбор - N мин», stars for digests, or raw internal route/task codes).

#### Guest Mode, Auth & Account Lifecycle
- **FR-004**: Unauthenticated users MUST be able to complete a 2-step guest onboarding (`Источники (гость)` → `Интересы и темы (гость)`), after which reopening the app lands directly on `Лента`. In guest mode, the app MUST operate as a full local sandbox in browser storage (`localStorage`) with zero authenticated backend requests: local sources, local interests, local demo feed (with search/filters), local reactions, local bookmarks & folders, 1–2 preloaded demo digests (readable and bookmarkable, without server generation), and `Профиль (гость)` with prompts to register or sign in.
- **FR-005**: Registration MUST require email, password (8–128 chars), password confirmation, and two separate unchecked-by-default 152-FZ consent checkboxes (`Принимаю условия сервиса`, `Даю согласие на обработку персональных данных`, validated on the client without altering the `users` DB table in MVP). After step 1 succeeds, the frontend MUST automatically sign in the user:
  - For a fresh user (not coming from completed guest onboarding), registration proceeds through `Источники` (2/3) → `Интересы и темы` (3/3) → `Лента`.
  - For a user registering from completed guest mode, their locally saved guest sources and interests MUST be migrated automatically to the new account and they MUST go directly to `Лента` without repeating steps 2/3 and 3/3.
  - Signing into an existing account MUST clear local guest sandbox data without merging it into the existing account.
- **FR-006**: The backend MUST provide an authenticated password-change operation (`POST /api/auth/change-password`) verifying the current password and validating the new password (8–128 chars), and an authenticated account-deletion operation (`DELETE /api/auth/me`) that removes the user's account/personal data and clears the session cookie.

#### Feed, Search, Filters & Detail Views
- **FR-007**: The backend `GET /api/feed` operation MUST support free-text search (`q` matching title, summary, body, or source name), multi-platform filtering (multiple `source_type` values), and specific source filtering (multiple `source_id` values) alongside existing pagination (`limit` 1..100, `offset`) and `total` count.
- **FR-008**: The frontend MUST implement full `Лента и поиск` (search bar, `Шторка фильтров`, `Отфильтрованная лента` with active chips and reset, hidden-card `Не интересно` + Undo, skeleton loading, empty feed, end-of-feed, offline cache banner, and 500 error state), `Полный разбор и реакция`, `Разбор кластера и сущности` (showing `Мнение сообщества` only when 3+ comments exist), `Первоисточник открыт`, `404`, and `Источник недоступен`.

#### Digests
- **FR-009**: The backend MUST provide `DELETE /api/digests/{digest_id}` (owner-scoped) and extend digest settings (`GET/PUT /api/digests/settings`) and digest generation (`POST /api/digests/generate`) to support `source_ids` (list of user source IDs to include, empty/null meaning all enabled sources), `default_type` (`general` | `topic`), and `schedule_time` (`HH:MM` format, default `20:00`).
- **FR-010**: The frontend MUST implement the complete `Дайджесты` section (`Дайджесты` hub with `Сегодня / За неделю` and `Все / Общие / По темам` views, `Настройки периодического дайджеста`, `Создание тематического дайджеста` with validation and empty-result state, `Ожидание генерации дайджеста` + error state, `Тематический дайджест`, `Меню дайджеста` with delete, and `Поделиться и экспорт` with copy-link and `.md` export).

#### Favorites & Folders
- **FR-011**: The backend MUST provide `DELETE /api/users/{user_id}/topics/{topic_id}` (owner-scoped) that deletes the folder while keeping all previously linked favorite items intact in the user's favorites (`Без папки`). The backend MUST also support assigning digests to user folders (via a forward Alembic migration on digests/favorites, supporting `folder_id` on saved digests and optional `folder_id` filtering on `GET /api/favorites`) so both posts and digests can be organized in custom folders.
- **FR-012**: The frontend MUST implement the complete `Избранное и папки` section (`Избранное` with `Статьи | Папки` segmented control, `Список папок` with `Без папки` + custom folders, `Создание папки`, `Меню папки`, `Удаление папки` confirmation dialog, `Внутри папки` with search and `Все | Статьи | Дайджесты` filter only, `Выбор папки` bottom sheet, and unbookmark Undo toast). No note creation, editing, display, or `С заметкой` filter may exist in the UI.

#### Sources & Interests
- **FR-013**: The backend MUST provide a lightweight `POST /api/sources/preview` endpoint (validating URL format without external scraping, auto-detecting platform `telegram|habr|reddit|youtube`, and returning the existing source name from the shared `sources` table if present or deriving a display name from the URL, returning `422` on invalid URLs). The backend MUST also extend `SourceLinkResponse` with source health metadata (`status`: `active` | `syncing` | `error` | `disabled`, `last_synced_at`, `error_reason`), extend `PATCH /api/users/{user_id}/sources/{source_id}` to allow updating `url` and `name` in addition to `enabled` (re-validating URL format and returning `422` on invalid URL), and provide `POST /api/users/{user_id}/sources/{source_id}/check` for manual source re-check with per-user/source cooldown returning `429` and `Retry-After` seconds when exceeded.
- **FR-014**: The frontend MUST implement `Мои источники` (only `Telegram`, `Habr`, `Reddit`, `YouTube`; adding via `Добавление источника` → verification → `Превью источника` + error state; broken source details screen with replace URL, disable, and rate-limited re-check; delete confirmation dialog) and `Настройка интересов` → `Редактирование интересов` (flat phrase list, search, duplicate `409` error, unsaved changes confirmation dialog).

#### Profile & Settings
- **FR-015**: The frontend MUST implement `Профиль` (authenticated), `Профиль (гость)`, `Настройки приложения` (local reading font-size stepper + link to digest schedule), `Смена пароля`, `Подтверждение выхода`, `Удаление аккаунта`, `О проекте Upivo`, and `Документы` (`Конфиденциальность / Условия`).

#### Deferred / Out of Scope for MVP (MUST NOT be rendered in UI; tracked for future versions)
- **FR-016**: The following Figma elements are explicitly deferred out of MVP and MUST NOT be rendered in the frontend UI (and MUST be documented as deferred in project docs so they are not forgotten):
  1. OAuth sign-in/registration (`Яндекс`, `VK`, `Подтверждение входа OAuth`).
  2. Email OTP verification (`Подтверждение почты` step 2/4) and the entire `Восстановление пароля` flow (including `Забыли пароль?` link).
  3. Tariffs, quotas, and billing (`Тариф и квоты`, `PlanQuotaCard`, `Pro 299 ₽/мес`, `12/15` source quota badge/limit banner).
  4. Telegram-bot sharing action in `Поделиться и экспорт` and `Push-уведомления` toggle in `Настройки приложения`.
  5. Dark theme and theme switcher (`Светлая / Тёмная / Системная`) in `Настройки приложения`.
  6. Desktop / multi-column responsive layouts beyond the centered `390px` mobile shell.
  7. Post notes and `С заметкой` filter tab (permanently removed from product).

### Key Entities *(include if feature involves data)*

- **User Account**: Authenticated identity (`email`, password hash, session cookie); owns personal sources, interests, folders, favorites, feedback, and digests; can change password or delete account.
- **User Source Subscription**: Link between a user and a shared content source (`Telegram`, `Habr`, `Reddit`, `YouTube`), carrying custom display name, enabled toggle, health `status`, `last_synced_at`, and `error_reason`.
- **Feed Item / Content Cluster**: Shared publication or deduplicated multi-source story with summary, optional deep summary, media, entities, related sources, and optional community opinion (shown at 3+ comments).
- **Digest & Digest Settings**: Immutable snapshot of curated items (general or topic-focused) with favorite flag and 3-day non-favorite retention, governed by user settings (`period_hours`, `max_items`, `source_ids`, `default_type`, `schedule_time`).
- **Folder (Topic) & Favorite**: User-defined folder (`name`, optional `description`) grouping bookmarked posts and digests; deleting a folder detaches items back to `Без папки` without deleting the bookmarks.
- **User Interest**: Flat text phrase used for feed relevance; unique case-insensitively per user.
- **Guest Local Profile**: Browser-persisted draft of sources and interests paired with bundled demo feed data until migrated upon registration/login.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of in-scope Figma screens (all 4 primary tabs, guest onboarding, 3-step registration, login, feed/search/filters/breakdown/reader, digests, favorites/folders, sources, interests, profile/settings, and all in-scope overlays/empty/loading/error states) are implemented with zero "скоро появится" placeholder toasts on active controls.
- **SC-002**: 0 deferred Group C elements (OAuth, OTP/password recovery, tariffs/quotas, Telegram-bot share, push toggle, dark-theme switcher, post notes) appear anywhere in the rendered MVP UI, and all deferred items are documented in `docs/DESIGN.md` (or a dedicated deferred section) for future milestones.
- **SC-003**: Visual inspection against Figma at `390px` viewport verifies exact match of primary/surface/border/danger color tokens, `Inter` typography scale, radii, spacing, and icons with zero horizontal overflow at `320px` and `390px`.
- **SC-004**: All 6 new/extended backend capabilities (`DELETE /topics/{id}`, `GET /feed` search+multi-filters, `DELETE /digests/{id}`, extended digest settings/generation, `change-password` + `DELETE /auth/me`, source health/URL-update/rate-limited check) pass automated backend tests including authorization/owner-isolation checks (`401`/`403`) and database migration verification (`alembic upgrade head` & `alembic check`).
- **SC-005**: A user can complete end-to-end journeys without errors: guest onboarding → demo feed → register → migrated sources/interests → filter feed → open breakdown → generate & export & delete digest → create/rename/delete folder → add/edit/delete source → edit interests → change password → logout.

## Clarifications

### Session 2026-12-20

- **Q1 (Digests in custom folders):** Supported on backend via a small forward Alembic migration so both articles and digests can be assigned to user folders (and filtered by folder).
- **Q2 (Guest mode scope):** Full local sandbox in `localStorage` — guest can use local sources, local interests, local demo feed (search/filters), local reactions, local bookmarks/folders, and 1–2 preloaded demo digests without any backend calls.
- **Q3 (Source URL preview):** Dedicated lightweight `POST /api/sources/preview` backend endpoint (validates format, auto-detects platform, reuses existing name from DB `sources` if already present, otherwise derives from URL; no external network scraping).
- **Q4 (Guest persistence & post-signup flow):** Once guest onboarding is completed, reopening the app opens `Лента` directly (skipping `Приветствие`). Registering from inside guest mode requires only step 1 (email, password, 2 checkboxes), automatically migrates local sources & interests, and lands directly on `Лента` without repeating steps 2/3–3/3. Signing into an existing account clears the guest sandbox without merging.
- **Q5 (152-FZ consent storage):** Enforced via client-side validation blocking registration unless both checkboxes are checked; no `users` DB table columns added in MVP (note: for a future public launch, server-side consent timestamp logging should be revisited under 152-FZ Art. 9(3)).

## Assumptions

- **Existing Backend Contracts**: All existing backend endpoints (`auth`, `feed`, `digests`, `favorites`, `sources`, `topics`, `interests`, `feedback`) remain backward-compatible so existing clients/tests continue to pass.
- **Source Manual Check (`POST .../check`)**: In line with Constitution Principle I (read/HTTP endpoints must not block on heavy external scraping), manual source re-check validates URL/source reachability or triggers a lightweight check/status update with a per-source cooldown (e.g., 60 seconds returning `429` + `Retry-After`) without hanging HTTP workers.
- **Source Health Storage**: Source health fields (`status`, `last_synced_at`, `error_reason`) can be persisted on the shared `Source` or `UserSource` model via a forward Alembic migration, defaulting existing enabled sources to `active` and disabled sources to `disabled`.
- **Guest Demo Data**: Guest mode uses curated, realistic Russian-language demo items matching the Figma card formats (single posts + multi-source cluster) stored statically on the frontend, filtered/annotated by guest-selected platforms where applicable, and never calls authenticated backend endpoints while unauthenticated.
- **Digest Schedule Execution**: `schedule_time` and `default_type` are persisted in digest settings for user configuration and future Celery Beat scheduling; saving settings from `Настройки периодического дайджеста` (`Сохранить и собрать`) persists settings and triggers immediate on-demand generation via `POST /api/digests/generate`.
