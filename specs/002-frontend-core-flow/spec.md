# Feature Specification: Frontend Core Flow (Auth, Feed, Breakdown, Reader)

**Feature Branch**: `feat/002-frontend-core-flow`

**Created**: 2026-12-11

**Status**: Draft

**Input**: User description: "Implement the mobile-first frontend for the 5-screen core flow from the Figma prototype: Welcome, Email Sign-In, Feed, Full Item Breakdown with Reactions, and In-App Source Reader."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Sign In to Access Personal Feed (Priority: P1)

A returning user opens UPIVO on a mobile viewport, sees the Welcome screen introducing the product with a preview card, taps "Войти" to open the Email Sign-In screen, enters their email and password, and lands on their personal Feed.

**Why this priority**: All feed, bookmark, and reaction data is user-scoped and requires an authenticated session; without sign-in, no subsequent screen can load live user content.

**Independent Test**: Open the app as an unauthenticated user, navigate from Welcome to Email Sign-In, submit valid credentials, and verify that the user is redirected to the Feed screen and stays signed in across page reloads.

**Acceptance Scenarios**:

1. **Given** an unauthenticated user opens the app, **When** the Welcome screen renders, **Then** the user sees the UPIVO brand mark, headline, description, static preview card, and two bottom actions ("Создать аккаунт" and "Войти").
2. **Given** the user is on the Welcome screen, **When** they tap "Войти", **Then** the Email Sign-In screen opens with a back button, email field, password field with show/hide toggle, "Забыли пароль?" action, primary "Войти" button, and OAuth placeholder buttons ("Yandex", "VK").
3. **Given** the user is on the Email Sign-In screen, **When** they enter valid credentials and tap "Войти", **Then** the system authenticates the user, stores the session, and navigates to the Feed screen.
4. **Given** the user enters invalid credentials on the Email Sign-In screen, **When** they tap "Войти", **Then** the form displays an inline error state below the field without clearing the entered email, allowing the user to retry.
5. **Given** an already authenticated user opens the app, **When** the app loads, **Then** the user goes directly to the Feed screen without seeing the Welcome screen again.

---

### User Story 2 - Browse Personal Feed and Give Quick Feedback (Priority: P1)

An authenticated user scrolls through their personal Feed of single publications and multi-source clusters, bookmarks interesting items, and leaves positive or negative reactions directly from feed cards.

**Why this priority**: Scanning the feed and reacting to items is the primary daily value of UPIVO.

**Independent Test**: Sign in as a user with feed items, verify that both cluster and single-source cards render with their metadata, toggle a bookmark and a reaction on a card, and confirm that the updated states persist after reloading the feed.

**Acceptance Scenarios**:

1. **Given** an authenticated user opens the Feed screen, **When** feed data finishes loading, **Then** the screen displays the top bar ("Лента" with search and filter controls), a vertical list of feed cards, an end-of-feed card at the bottom, and the bottom tab bar with "Лента" active.
2. **Given** a feed item is a multi-source cluster, **When** its card renders, **Then** it displays the cluster badge ("Кластер · N источников"), bookmark toggle, title, short summary, relative publication time, and reaction buttons.
3. **Given** a feed item is a single publication, **When** its card renders, **Then** it displays the source badge (e.g., Habr, Telegram, Reddit, YouTube), bookmark toggle, title, short summary, relative publication time, and reaction buttons.
4. **Given** the user taps the bookmark button on a card, **When** the request completes, **Then** the bookmark icon reflects the saved or unsaved state and persists across reloads.
5. **Given** the user taps a positive or negative reaction button on a card, **When** the request completes, **Then** the active reaction is highlighted; tapping the already active reaction removes it, and tapping the opposite reaction switches it.
6. **Given** the user's feed has no items or they reach the end of available items, **When** the list finishes, **Then** the end-of-feed state is shown with a clear message and the "Добавить источник" placeholder button.

---

### User Story 3 - Read Full AI Breakdown and React (Priority: P2)

A user taps any card in the Feed to open the Full Breakdown screen ("Разбор"), reads the structured AI summary and metadata, updates their bookmark or reaction if needed, and decides whether to open the original article.

**Why this priority**: The breakdown screen delivers the core AI synthesis value before the user commits time to reading the full original post.

**Independent Test**: Tap a feed card, verify that the Full Breakdown screen loads the item's details (source badge, date, title, AI summary block, bookmark/reaction bar, and "Открыть первоисточник" CTA), toggle a reaction, navigate back to the Feed, and verify the reaction state stays synchronized.

**Acceptance Scenarios**:

1. **Given** the user is on the Feed screen, **When** they tap a feed card (outside the bookmark/reaction buttons), **Then** the Full Breakdown screen opens with a back button.
2. **Given** the opened item is a single publication, **When** the Full Breakdown screen loads, **Then** it displays the TopBar ("Разбор"), source badge, publication metadata, full title, the "Ключевые выводы ИИ" card, bookmark and reaction bar, and the primary "Открыть первоисточник" button.
3. **Given** the opened item is a multi-source cluster, **When** the Full Breakdown screen loads, **Then** it displays the cluster breakdown layout: TopBar ("Разбор новости" with bookmark and placeholder share/more icons), "Объединено · N источников" badge, title, summary card, entity/tag chips (when present), and the "Источники (N)" list where each source card shows source name, title, relative time, and an external-link action.
4. **Given** the user toggles a bookmark or reaction on the Full Breakdown screen, **When** they tap the back button to return to the Feed, **Then** the corresponding card in the Feed reflects the updated bookmark and reaction state and the Feed preserves its loaded items and scroll position.

---

### User Story 4 - Read Original Article in In-App Reader (Priority: P2)

From the Full Breakdown screen, a user taps "Открыть первоисточник" to open the In-App Reader screen, reads the full article text and attached images inside the app, and can either return via "Готово" or open the external source URL in a new browser tab.

**Why this priority**: Completes the 5-screen core reading loop without forcing the user out of the app when full text is available, while still providing direct access to the external original.

**Independent Test**: From the Full Breakdown screen, tap "Открыть первоисточник", verify that the In-App Reader displays the top bar ("Готово", source domain, external-link button), article heading, metadata, body text, and images (when present), then tap "Готово" to return to the Breakdown screen.

**Acceptance Scenarios**:

1. **Given** the user is on the Full Breakdown screen, **When** they tap "Открыть первоисточник", **Then** the In-App Reader screen opens displaying a top bar with "Готово", the source domain/URL label, and an external-open action button.
2. **Given** the item has full text and/or images, **When** the In-App Reader renders, **Then** it displays the source badge, article title, author/date metadata, divider, full readable body text, and associated images.
3. **Given** the user taps the external-open button in the top bar, **When** triggered, **Then** the original external URL opens in a new browser tab safely.
4. **Given** the user taps "Готово", **When** triggered, **Then** the app navigates back to the Full Breakdown screen.

---

### Edge Cases

- **Expired or invalid session (401)**: If any authenticated request returns unauthorized, the app clears the stored session from `localStorage` and redirects directly to the Email Sign-In screen (`Вход по почте`) with a brief message ("Сессия истекла, войдите снова").
- **Loading states**: Feed list, Full Breakdown, and In-App Reader show clear loading placeholders/skeletons while data is being fetched, and the Sign-In button shows a disabled/loading state during submission to prevent duplicate requests.
- **Network or server errors**: If loading the feed or an item fails, the screen displays a concise Russian error message with a "Повторить" retry action instead of a blank screen.
- **Missing full body text in Reader**: If an item has no `body_text` stored, the In-App Reader displays the available summary and a clear prompt/button to open the original URL in a new browser tab.
- **Unimplemented secondary controls**: Tapping placeholder controls ("Создать аккаунт", "Забыли пароль?", OAuth "Yandex"/"VK", Feed search/filter icons, "Добавить источник", and inactive bottom tabs "Дайджест", "Избранное", "Ещё") does not break navigation or throw errors; they provide calm, non-destructive feedback (e.g., a brief "Скоро появится" toast or disabled/placeholder view).
- **Direct URL access**: Opening a breakdown or reader route directly while unauthenticated redirects to Sign-In; opening an unknown item ID displays a not-found state with a way back to the Feed.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The application MUST implement the 5 screens of the core mobile flow: Welcome (`Приветствие`), Email Sign-In (`Вход по почте`), Feed (`Лента`), Full Breakdown (`Разбор`), and In-App Source Reader (`Первоисточник`).
- **FR-002**: The layout MUST target a mobile viewport (`390px` width) with a centered mobile container on wider screens, preserving `44×44px` minimum touch targets and `48–52px` primary button heights.
- **FR-003**: The Welcome screen MUST display the brand identity, value proposition, static cluster preview card, and navigation to Email Sign-In via "Войти".
- **FR-004**: The Email Sign-In screen MUST validate non-empty email and password inputs, allow toggling password visibility, authenticate against the backend, persist the authenticated session, and display inline Russian error messages on failure.
- **FR-005**: The Feed screen MUST fetch and render the authenticated user's feed items, distinguishing multi-source clusters from single-source items, automatically loading the next page on scroll without inventing extra buttons outside the Figma prototype, and preserving loaded items and scroll position in application state when returning from Breakdown.
- **FR-006**: Users MUST be able to toggle bookmarks and positive/negative reactions on items from both the Feed screen and the Full Breakdown screen, with state synchronized across both screens and persisted to the backend.
- **FR-007**: The Full Breakdown screen MUST render the single-item layout ("Разбор" with source badge, metadata, title, "Ключевые выводы ИИ", bookmark/reaction bar, and "Открыть первоисточник" CTA) for single publications, and the cluster layout ("Разбор новости" with "Объединено · N источников" badge, title, summary card, entity chips when present, and "Источники (N)" list) for multi-source clusters.
- **FR-008**: The In-App Source Reader screen MUST render `body_text` and AI summaries as plain text preserving paragraphs/line breaks (bullet list for AI takeaways, no raw HTML execution), display attached images when available, show the source domain and "Готово" back action in the header, and provide an external-link button that opens `original_url` in a new tab.
- **FR-009**: Secondary controls outside the 5-screen core flow (registration, password recovery, OAuth buttons, feed search/filter, "Добавить источник", and the "Дайджест", "Избранное", "Ещё" tabs) MUST be rendered according to the prototype as safe, non-breaking placeholders.
- **FR-010**: All user-facing UI copy MUST be in natural Russian without AI-slop phrasing, matching the Figma prototype labels and `docs/DESIGN.md` guidelines.
- **FR-011**: The visual design MUST use the light palette, `Inter` typography, spacing, and border radii defined in the Figma prototype (`shadcn/ui` Zinc Light tokens).

### Key Entities

- **User Session**: Represents the signed-in user's authentication token, user identifier, and email address.
- **Feed Item**: Represents a single publication or multi-source cluster in the feed, including title, AI summary, source metadata, cluster count, publication timestamp, bookmark state, and user reaction state.
- **Item Detail**: Extends a Feed Item with full article text (`body_text`), author, attached images, original external URL, and (for clusters) entity/tag chips and `related_items` source entries.

## Clarifications

### Session 2026-12-11

- Q: How should Breakdown and Reader handle multi-source clusters? → A: Clusters use the dedicated cluster breakdown layout ("Разбор новости", "Объединено · N источников" badge, summary card, entity chips, and "Источники (N)" list with source cards and external links); single publications use the standard "Разбор" layout leading to In-App Reader.
- Q: Should extra backend fields (`tags`, `related_items`, `community_opinion`) be rendered on single-item Breakdown? → A: Strictly follow the Figma prototype (no extra `tags`, `related_items`, or `community_opinion` blocks on single-item Breakdown; entity chips and `related_items` appear only in the cluster breakdown layout).
- Q: How should `body_text` and AI takeaways be rendered? → A: Plain text preserving paragraphs and line breaks (bulleted list for AI takeaways), without raw HTML execution.
- Q: How should feed pagination and scroll restoration work? → A: Do not invent extra UI buttons outside Figma; load next pages automatically on scroll and preserve loaded feed items and scroll position in Redux when returning from Breakdown.
- Q: Where is the Bearer token stored and where does `401` redirect? → A: Store session in `localStorage`; on `401`, clear session and redirect directly to Email Sign-In with a "Сессия истекла" notice.
- **User Reaction & Bookmark**: User-specific state linked to a feed item or cluster (bookmarked boolean and optional positive/negative reaction).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A user with an existing account can navigate from Welcome through Sign-In, open a feed item's Full Breakdown, and open the In-App Reader in under 30 seconds with zero broken transitions.
- **SC-002**: 100% of bookmark and reaction toggles performed on either the Feed or Full Breakdown screen remain synchronized between screens and persist after a full page reload.
- **SC-003**: All 5 screens render cleanly at `390×844` with zero horizontal overflow and all interactive controls meeting the `44×44px` minimum touch target size.
- **SC-004**: Every asynchronous screen (Sign-In submission, Feed, Full Breakdown, In-App Reader) handles loading, empty, and error states gracefully without unhandled runtime errors.

## Assumptions

- Target users already have an account created in the backend (or a seeded demo account); full registration and password recovery flows are out of scope for this 5-screen iteration.
- Only mobile viewport (`390px`, light theme) is in scope; desktop-specific layouts and dark mode are deferred.
- External source websites (Habr, Reddit, Telegram, etc.) block iframe embedding, so the In-App Reader renders stored `body_text` and images from the backend with a direct button to open `original_url` in a new tab.
- Search, filtering, source management, Digest, Favorites tab, and More tab are intentionally stubbed as placeholders in this iteration.
