# Feature Specification: One-Time Initial Content Run After Onboarding

**Feature Branch**: `feat/006-onboarding-initial-run`

**Created**: 2026-12-21

**Status**: Clarified

**Input**: User description: "При регистрации нового аккаунта один раз автоматически запускать первичный прогон сбора и AI по завершению онбординга (на /onboarding/interests при переходе в ленту, только для авторизованного пользователя, не для гостя), без включения периодического мониторинга (SCHEDULED_PIPELINE_ENABLED=false остаётся выключенным, Celery Beat пуст). На экране ленты (/feed) должно быть явно видно, что первичный прогон в процессе, и UI должен обновляться при завершении (или ошибке / пропуске), показывая появившиеся материалы."

## Clarifications

### Session 2026-12-21

- Q: Какие AI-стадии и дефолтные лимиты задаём для одноразового первичного прогона? → A: **Включить «Мнение общества» (`community_opinion`)** для публикаций с достаточным числом комментариев и установить строгие конфигурируемые лимиты по умолчанию: **до 5 публикаций на источник** и **до 15 AI-единиц на прогон** (`5/15`).
- Q: Как обрабатывать занятую блокировку пайплайна и сбой первичного прогона? → A: Автоматический bounded backoff-повтор при занятой блокировке (`PipelineLockBusy`) + **ограниченная кнопка «Повторить»** на баннере ленты (до **2** ручных повторов, только пока ни один первичный прогон аккаунта не завершился успешно).
- Q: Запускать ли первичный прогон при регистрации из гостевого режима с переносом источников? → A: **Да** — если при регистрации гостя перенесён хотя бы 1 активный источник, запускается тот же однократный первичный прогон (с единым серверным инвариантом «не более одного автоматического прогона на аккаунт»).
- Q: Как поступаем, если на шаге онбординга источников 0? → A: **Запретить переход дальше с 0 источников на `/onboarding/sources`** (блокировать кнопку «Продолжить» до добавления хотя бы 1 источника и обновить текст пустого блока). На сервере сохранить защитный контракт: прямой вызов завершения онбординга с 0 активных источников не тратит AI и фиксирует `skipped`.
- Q: Ждать ли завершения персональной оценки релевантности перед статусом `completed` и автообновлением ленты? → A: **Да** — если у пользователя заданы интересы, первичный прогон дожидается завершения персональной оценки релевантности до перехода в `completed`; при частичном сбое только этой стадии (или «Мнения общества») прогон завершается с `completed_with_warnings`, не скрывая уже готовые карточки.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Automatic One-Time Initial Run on Onboarding Completion (Priority: P1)

A newly registered user completes onboarding by adding one or more sources and proceeding past the interests step to the feed (via either «Перейти в ленту» or «Пропустить»). Immediately upon finishing onboarding, the platform automatically launches a single, one-time background pass of content collection and AI analysis for that user's active sources so the user quickly receives real analyzed materials in their feed — while periodic scheduled background monitoring remains disabled.

**Why this priority**: This delivers the primary product and live-demonstration value: a newly registered user lands in a working feed populated from their own chosen sources without manual operator intervention and without turning on continuous background scraping.

**Independent Test**: Can be fully tested by registering a new account, adding at least one valid source during onboarding, tapping «Перейти в ленту» or «Пропустить» on the interests step, and verifying that a single background collection and AI run executes for that user's sources while periodic scheduled monitoring remains inactive.

**Acceptance Scenarios**:

1. **Given** a newly registered authenticated user has added at least one active source during onboarding and is on the interests step, **When** the user taps «Перейти в ленту», **Then** the user transitions immediately to the feed and the platform starts one background initial run for that user's active sources.
2. **Given** a newly registered authenticated user has added at least one active source and chooses not to add interests, **When** the user taps «Пропустить» on the interests step, **Then** the user transitions immediately to the feed and the platform still starts the same one-time background initial run.
3. **Given** periodic scheduled background monitoring is disabled by default, **When** a new user completes onboarding and their initial run finishes, **Then** periodic monitoring stays disabled and no recurring background collection is scheduled.
4. **Given** a newly registered user adds a source whose recent publications were already collected and analyzed for another user, **When** the initial run executes, **Then** shared publications and valid AI results are reused without duplicating global content or repeating unchanged paid AI calls.

---

### User Story 2 - Live Progress Visibility and Automatic Feed Refresh (Priority: P1)

After completing onboarding and landing on the feed screen, the user sees an explicit indicator that initial synchronization is underway rather than a misleading empty feed. While the run executes — even if the user reloads the page, switches to another tab and returns, or reopens the app — the feed continues showing the real persisted run status. As soon as the run finishes, the feed automatically updates to display the newly available materials and clears the in-progress state without requiring a manual page reload.

**Why this priority**: External source collection and AI analysis take noticeable time. Without visible progress feedback that survives reloads and automatically refreshes the feed upon completion, users see an empty screen and assume onboarding broke.

**Independent Test**: Can be fully tested by completing onboarding for a new account, observing the in-progress indicator on the feed, reloading the browser mid-run to confirm persistence, and waiting for the run to complete to verify that new materials appear automatically without manual refresh.

**Acceptance Scenarios**:

1. **Given** an authenticated user's initial run is queued or in progress and no feed items exist yet, **When** the user views the feed screen, **Then** the feed displays an explicit initial-synchronization status banner and loading placeholders instead of the generic empty-feed prompt.
2. **Given** an authenticated user's initial run is queued or in progress and some shared items from their sources are already present in the feed, **When** the user views the feed screen, **Then** existing items remain readable while a non-blocking status banner indicates that initial synchronization is still underway.
3. **Given** an authenticated user's initial run is still active, **When** the user reloads the page, navigates to another section and returns to the feed, or signs in from another browser session, **Then** the feed restores the persisted in-progress status from the server and resumes tracking completion.
4. **Given** the user is viewing the feed while the initial run is active, **When** the run completes with available materials, **Then** the feed automatically reloads to display the new materials, replaces the in-progress indicator with completion feedback, and stops background status checks.
5. **Given** the initial run finishes with zero available materials in the user's feed (neither newly collected nor reused from the shared catalog), **When** the feed updates, **Then** the in-progress indicator clears and the feed displays a clear empty-result message instead of spinning indefinitely.
6. **Given** the initial run already reached a completed state and the user has seen or dismissed the completion feedback, **When** the user visits the feed in later sessions, **Then** the feed loads normally with no in-progress banner and no status polling.

---

### User Story 3 - Strict One-Time Guard, Guest Isolation, and Read-Only Feed Boundary (Priority: P1)

The automatic initial run is strictly scoped to newly registered authenticated accounts and executes at most once per account. Guest onboarding, unauthenticated visitors, double-clicks, direct revisits to onboarding screens, subsequent logins, and ordinary feed reads never trigger duplicate or unauthorized collection or AI runs.

**Why this priority**: Preventing unauthorized or repeatable UI triggers protects external AI budgets, prevents connector abuse, preserves authentication boundaries, and upholds the platform's separation between read-only feed views and background ingestion.

**Independent Test**: Can be fully tested by (a) completing guest onboarding and verifying zero server-side trigger calls, (b) calling initial-run trigger/status actions without valid authentication and verifying rejection, (c) triggering onboarding completion twice concurrently and revisiting the interests screen afterward to verify only one run ever starts, and (d) refreshing the feed repeatedly to verify no ingestion starts on read.

**Acceptance Scenarios**:

1. **Given** a guest user completes guest onboarding via «Перейти в ленту» or «Пропустить», **When** the guest lands on the demo feed, **Then** no server-side initial run is requested or started and no real synchronization status banner appears.
2. **Given** an unauthenticated visitor attempts to trigger or inspect an initial run, **When** the request is received, **Then** the system rejects access without exposing account state or initiating background work.
3. **Given** an authenticated user double-clicks «Перейти в ленту», submits concurrent completion requests from multiple tabs, or later navigates back to the onboarding interests screen, **When** onboarding completion is triggered again, **Then** the system does not start a second automatic run and idempotently returns the existing run state.
4. **Given** an authenticated user opens, searches, filters, or refreshes the feed screen, **When** feed data or run status is fetched, **Then** the read operation returns only persisted data and never triggers source collection or AI analysis.

---

### User Story 4 - Honest Handling of Partial Errors, Failures, Lock Contention, and Empty Setup (Priority: P2)

External sources may fail individually, an entire run may fail due to provider or worker issues, another pipeline run may temporarily hold the execution lock, or a user may finish onboarding without adding any sources. In every non-happy-path outcome, the system records the honest outcome and displays clear, user-friendly Russian feedback on the feed without leaking internal errors or leaving the user stuck on an infinite loader.

**Why this priority**: Honest failure surfacing is mandatory under project governance and prevents confusing or dead-end states during real onboarding and live defense demonstrations.

**Independent Test**: Can be fully tested by running scenarios with (a) one failing source plus one healthy source, (b) full run failure, (c) lock contention against an already-running pipeline pass, and (d) onboarding completion with zero sources, verifying persisted server state and corresponding user-facing feed UI in each case.

**Acceptance Scenarios**:

1. **Given** a user added multiple sources and one source fails while another succeeds during the initial run, **When** the run finishes, **Then** the feed automatically displays the materials collected from the healthy source(s) alongside a clear non-blocking warning that not all sources could be updated.
2. **Given** the initial run fails completely due to an external source error, AI provider error, or worker interruption, **When** the feed refreshes its status, **Then** the in-progress indicator stops and the feed displays an honest failure notice in plain user-facing language without internal technical details.
3. **Given** another pipeline run is already executing when a new user completes onboarding, **When** the initial run encounters lock contention, **Then** the system follows the defined contention policy without corrupting shared data and reflects the exact state honestly on the feed.
4. **Given** an authenticated user directly invokes onboarding completion with zero active sources (bypassing the UI guard on the sources step), **When** the request is processed, **Then** no source collection or paid AI calls execute, the server records `skipped`, and the feed displays the standard prompt to add sources.

---

### Edge Cases

- **Concurrent double-click or multi-tab completion**: Two simultaneous completion requests for the same new account MUST be serialized/guarded atomically so at most one initial run is scheduled.
- **Re-visiting onboarding screens after completion**: Manually opening onboarding routes after the initial run has already started or finished MUST NOT re-trigger an automatic run.
- **Accounts created before this feature**: Existing registered users who already completed registration prior to this feature MUST NOT unexpectedly trigger an automatic initial run when logging in or opening the feed.
- **Reloading or leaving the feed mid-run**: Reloading the browser (`F5`), switching bottom navigation tabs, or re-logging in on another device MUST preserve the real server-side status of the run until completion.
- **Guest-to-account migration bypassing the interests step**: A guest user who sets up sources/interests locally and registers migrates those settings and lands directly on the feed; if at least one active source was migrated, the system triggers the same one-time initial run on registration (governed by the same per-account one-time invariant).
- **Stalled or crashed background execution**: If a background run crashes unexpectedly before recording a terminal state, status monitoring MUST NOT spin indefinitely; a server-side staleness timeout MUST transition stale `queued`/`running` runs to `failed`, allowing the feed to stop polling and offer the bounded retry action.
- **Active search or filter during automatic refresh**: If the user starts typing a search query or applies filters on the feed while the initial run finishes, the automatic feed refresh MUST preserve the user's current search/filter state rather than silently discarding it.
- **All sources valid but empty**: If every configured source responds without error yet contains zero eligible publications, the run completes cleanly (not as a failure), stops progress tracking, and shows a clear empty-feed explanation.
- **No interests added during onboarding**: Skipping interests is valid; collection, normalization, grouping, and general AI analysis (summary and general importance) still run cleanly, while personal relevance scoring simply reflects the absence of user interests.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: When an authenticated user completes the onboarding interests step (via either «Перейти в ленту» or «Пропустить»), the system MUST record onboarding completion and, if the user has at least one active source and has not previously triggered an initial run, initiate exactly one asynchronous initial collection and AI analysis pass for that user's active sources.
- **FR-002**: Triggering the initial run on onboarding completion MUST NOT block navigation to the feed screen; collection and AI analysis MUST execute asynchronously in the background.
- **FR-003**: The system MUST enforce atomically on the server that the automatic onboarding initial run is triggered at most once per user account. Duplicate clicks, concurrent requests, revisiting onboarding screens, or future logins MUST NOT enqueue a second automatic run and MUST idempotently report the account's current initial-run state.
- **FR-004**: Guest users and unauthenticated requests MUST NEVER trigger a server-side initial run or read another user's initial-run status. All actions to initiate or inspect an initial run MUST require valid authentication scoped strictly to the requesting user.
- **FR-005**: Periodic scheduled background monitoring MUST remain disabled by default; enabling or executing the one-time onboarding initial run MUST NOT enable recurring scheduled collection or register periodic background jobs.
- **FR-006**: The initial run MUST collect only from the triggering user's active sources while writing collected items into the shared global content layer and reusing already-ingested publications and up-to-date AI summaries/importance scores so shared content is never duplicated per user and unchanged paid AI calls are not repeated.
- **FR-007**: To keep onboarding latency and external AI spend predictable, the initial run MUST execute within environment-configurable bounds — defaulting to **at most 5 publications per source** and **at most 15 AI-analyzed units per run** — across collection, normalization, entity extraction, story grouping, common AI analysis (summary and general importance), **Community Opinion («Мнение общества»)** generation for eligible items meeting the comment threshold, and personal relevance scoring (when the user has interests). When interests are configured, the run MUST wait for personal relevance scoring to finish before transitioning to `completed`; partial failure of relevance scoring or Community Opinion generation MUST record `completed_with_warnings` while still displaying already-ready materials.
- **FR-008**: The system MUST persist the user's initial-run lifecycle state server-side — covering at minimum `not_started`, `queued`/`running`, `completed`, `completed_with_warnings`, `skipped`, and `failed`, together with timestamps and safe user-facing summary metadata (such as source/item counts and a non-technical status reason) — so the state survives browser reloads, tab switches, and re-login.
- **FR-009**: Reading the feed and reading initial-run status MUST remain strictly read-only operations and MUST NEVER initiate source collection or AI analysis as a side effect.
- **FR-010**: While an authenticated user's initial run is queued or running, the feed screen MUST clearly show that initial synchronization is in progress (displaying initial-synchronization loading placeholders when the feed has no items yet, or a non-blocking status banner above existing items if shared items already exist), periodically check for status updates while active, and automatically reload the feed upon completion so newly collected and analyzed materials appear without a manual page refresh.
- **FR-011**: Once the initial run reaches a terminal state (`completed`, `completed_with_warnings`, `skipped`, or `failed`), the feed MUST stop periodic status checks, display clear Russian user-facing feedback matching the outcome (aligned with the product UI glossary in `docs/DESIGN.md` and exposing zero internal infrastructure, database, or secret details), and allow completion notices to dismiss cleanly so they do not stay permanently pinned across future sessions.
- **FR-012**: On the onboarding sources step (`/onboarding/sources`), the UI MUST prevent advancing to the interests step while the user has zero added sources (disabling «Продолжить» and updating empty-state copy so it does not claim sources can be added later during onboarding). Server-side, if onboarding completion is invoked directly with zero active sources, the system MUST NOT execute source collection or paid AI calls, MUST permanently record `skipped`, and the feed MUST display the standard prompt to add sources. Additionally, when a guest user registers and migrates local guest settings directly to the feed with at least one active source, the system MUST trigger the same one-time initial run governed by `FR-003`.
- **FR-013**: When an initial run encounters partial source failures, full run failure, worker interruption (detected via a server-side staleness timeout transitioning stuck `queued`/`running` runs to `failed`), or pipeline lock contention from another active run, the system MUST record the honest outcome (never masking failures as success) and avoid infinite loading on the feed. On pipeline lock contention, the background task MUST automatically re-queue with bounded backoff; if the run ends in `failed` (or exhausts lock retries), the feed banner MUST offer a bounded manual retry action («Повторить»), capped at **2 manual retries** per account and available only while the account has no completed initial run (`completed` or `completed_with_warnings`).

### Key Entities *(include if feature involves data)*

- **User Initial Run**: Per-account persistent record tracking the one-time onboarding initial pass. Attributes include owning account, lifecycle state (`not_started`, `queued`, `running`, `completed`, `completed_with_warnings`, `skipped`, `failed`), creation/start/completion timestamps, safe user-facing summary counts (sources processed/failed, materials collected/analyzed), non-technical skip/failure reason category, and optional bounded retry metadata if retries are permitted.
- **Active User Source Subscription**: Existing association between a user account and a shared global source indicating which sources belong to that user and are currently enabled; determines the exact sources collected during the user's initial run.
- **Shared Content Unit & Personal Score**: Existing global publications, grouped story clusters, shared AI summaries, general importance scores, and per-user relevance scores populated or reused during the initial run without duplicating source content per user.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of newly registered authenticated users with at least one reachable active source who complete the onboarding interests step see an explicit initial-synchronization indicator on the feed within 2 seconds of arrival and see collected, analyzed materials appear automatically upon run completion without manually refreshing the page.
- **SC-002**: 100% of duplicate onboarding-completion triggers (double-clicks, concurrent requests, revisiting onboarding steps, subsequent logins) and 100% of guest onboarding completions result in 0 duplicate or unauthorized background runs.
- **SC-003**: 100% of page reloads, tab switches, or re-logins performed while an initial run is in progress accurately restore the persisted in-progress state on the feed, and 100% of status checks cease automatically once the run reaches a terminal state.
- **SC-004**: 0 recurring scheduled background collection runs are activated or executed when periodic monitoring is disabled, both before and after onboarding initial runs.
- **SC-005**: 100% of failure, partial-source-failure, empty-source, lock-contention, and zero-source scenarios conclude in a clear, user-readable Russian state on the feed with 0 infinite loading spinners and 0 exposed internal technical error details.
- **SC-006**: When a new user subscribes to sources whose recent items are already present and analyzed in the shared catalog, 0 duplicate global publications are stored and 0 redundant paid AI calls are made for unchanged analyzed units.

## Assumptions

- **AI Scope & Default Limits (Confirmed)**: The initial run executes collection, normalization, entity extraction, story grouping, common AI analysis (summary + general importance), Community Opinion («Мнение общества») generation for eligible items meeting the comment threshold, and personal relevance scoring (when user interests exist), bounded by environment-configurable defaults of **5 publications per source** and **15 AI-analyzed units per run**.
- **Sources Requirement & Guest-Migration Policy (Confirmed)**: `/onboarding/sources` requires at least 1 added source to proceed («Продолжить» disabled at 0 sources); direct server-side completion with 0 active sources permanently records `skipped` without running connectors or AI. Guest-to-account registration with at least 1 migrated active source also triggers the same one-time initial run (subject to the identical per-account guard).
- **Lock Contention, Staleness & Retry Policy (Confirmed)**: Lock contention triggers bounded automatic backoff retries in the background; a server-side staleness timeout transitions orphaned `queued`/`running` runs to `failed`; manual retry («Повторить») on the feed banner is allowed up to **2 times** only while the account has no successful initial run (`completed` or `completed_with_warnings`).
- **Server-Side Persistence & Existing Accounts**: Initial-run state is stored server-side per account so reloading the feed (`F5`) or signing in from another session preserves accuracy and enforces the one-time invariant. Pre-existing accounts registered before this feature have no automatic run triggered retroactively when visiting the feed.
- **Personal Relevance & Community Opinion Completion Semantics (Confirmed)**: When user interests exist, personal relevance scoring completes inside the initial run before transitioning to `completed`; if relevance scoring or Community Opinion generation partially fails while common cards are ready, the run concludes as `completed_with_warnings` so already-ready items are immediately visible.
- **UI Terminology & Visual Consistency**: All Russian user-facing text on the feed follows `docs/DESIGN.md` (using terms like «Первичная синхронизация» and «Объединено из N источников», and avoiding forbidden terms such as «кластер» or «ранжирование»).
- **Technical Choices Deferred**: Specific HTTP endpoint contracts, database schema/migrations, background task topology, status refresh transport/interval, and frontend state architecture are intentionally excluded from this specification and will be designed during `/speckit-plan`.
