# Feature Specification: Manual Personal Feed Pipeline Run

**Feature Branch**: `feat/009-manual-pipeline-run`

**Created**: 2026-12-21

**Status**: Clarified

**Input**: User description: "Allow a registered user to manually trigger the pipeline in personal mode (updating only the current user's active sources) with spam/cost protection via cooldown between runs, covering both backend and frontend (triggering from the feed, showing status/progress, handling cooldown and errors, and automatically refreshing the feed upon completion)."

## Clarifications

### Session 2026-12-21

- Q: What default cooldown duration and per-user daily quota should apply to manual pipeline runs? → A: Default **15-minute cooldown** between runs and **10 runs per day** per user, both environment-configurable.
- Q: Should a completely failed run (`failed`) consume the cooldown or allow an earlier retry? → A: On complete failure (`failed`), **no cooldown is applied** so the user can retry immediately, while the failed run **still counts toward the user's daily quota** (10 runs per day).
- Q: Should a manual run compute or recompute personal relevance scores for already-collected materials when there are no new posts (e.g., after interest changes or subscribing to an already-collected source)? → A: Yes — reuse shared summaries and importance scores, and compute/recompute missing or stale personal relevance scores (after interest changes) within the **15-unit per-run AI cap** for recent materials from the user's active sources; if scores are updated, treat the feed as updated and reload it.
- Q: Does a finished one-time onboarding initial run (`006-onboarding-initial-run`) count toward the manual 15-minute cooldown and 10-runs/day quota? → A: Yes — it counts toward **both** the 15-minute cooldown (when finished in `completed` or `completed_with_warnings`; `failed` still applies no cooldown) and the **10-runs/day quota** (1 of 10), while its own onboarding record remains read-only and unchanged.
- Q: Where is the exact boundary between `failed` (no cooldown, immediate retry) and `completed_with_warnings` (15-minute cooldown) when sources deliver new publications but base AI analysis fails? → A: Record `failed` when **all** active sources fail, the run crashes/times out/exhausts lock retries, **or** base AI analysis (summary/general importance) fails for **all** new publications; record `completed_with_warnings` when at least one source and base AI succeed (or zero new publications exist) and failures affect only a subset of sources or optional stages («Мнение общества» or personal relevance scoring).
- Q: Which window resets the 10-runs/day quota? → A: Fixed **UTC calendar day** (`00:00 UTC`, rendered in the user's local browser timezone), resetting all 10 slots simultaneously.
- Q: Should the user see a completion/warning/failure notice once if a manual run finished while they were away from the feed? → A: Yes — display the terminal outcome notice (`completed_with_warnings` or `failed`, and completion feedback where applicable) **once** on return to the feed using a client-side per-user last-seen run marker, and do not show it again after dismissal or on later visits.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Manual Personal Feed Refresh Trigger (Priority: P1)

A registered (authenticated) user with at least one active source opens the feed and wants fresh materials right away without waiting for periodic background scheduling (which remains disabled by default). The user triggers the manual refresh action from the feed screen, and the system starts a background personal collection and AI-analysis pass scoped exclusively to that user's active sources.

**Why this priority**: This delivers the core product value — giving authenticated users on-demand control to refresh their feed after adding new sources, updating interests, or returning to the app, while keeping periodic scheduled scraping disabled.

**Independent Test**: Sign in as a registered user with at least one active source, trigger the manual refresh action from the feed, and verify that a background pass runs exclusively for that user's active sources, periodic scheduled monitoring stays disabled, and already-ingested shared publications and valid AI results are reused without duplication.

**Acceptance Scenarios**:

1. **Given** an authenticated user with at least one active source is on the feed screen with no active run, no active cooldown, and remaining daily quota, **When** the user triggers the manual feed refresh action, **Then** the request is accepted without blocking the interface and the system starts one background personal collection and AI-analysis pass for that user's active sources only.
2. **Given** another user is subscribed to different sources, **When** the first user triggers a manual refresh, **Then** the second user's sources are not polled and the second user's run state is unaffected.
3. **Given** one of the user's active sources has recent publications already collected and analyzed in the shared catalog, **When** the manual run executes, **Then** shared publications are not duplicated per user and up-to-date shared AI results (summaries and general importance) are reused without repeating unchanged paid AI calls.
4. **Given** a user has no brand-new publications from their sources but has changed their interests or subscribed to an already-collected source, **When** the manual run executes, **Then** the system computes missing or stale personal relevance scores (up to the 15-unit per-run AI cap) for recent materials from the user's active sources, reuses shared AI summaries/importance, and treats updated scores as an updated feed.
5. **Given** periodic scheduled background monitoring is disabled by default, **When** a user triggers a manual refresh and it completes, **Then** periodic monitoring remains disabled and no recurring scheduled jobs are created.

---

### User Story 2 - Live Progress Visibility, Reload Persistence, and Automatic Feed Refresh (Priority: P1)

After triggering a manual refresh, the user immediately sees clear progress feedback on the feed while already-loaded cards remain readable. If the user reloads the page, switches to another section and returns, or signs in from another device, the active run state is restored from the server. As soon as the run finishes, the feed automatically reloads to show newly available materials and clears the in-progress state without a manual page refresh.

**Why this priority**: External source collection and AI analysis take noticeable time. Without visible progress that survives reloads and automatically refreshes the feed upon completion, users cannot tell whether the action worked and are forced to manually reload the page.

**Independent Test**: Trigger a manual refresh on the feed screen, confirm a non-blocking in-progress indicator appears, reload the browser and switch navigation tabs mid-run to confirm persistence, wait for completion, and verify that new materials appear automatically and background status checks stop.

**Acceptance Scenarios**:

1. **Given** a manual run is queued or running and feed items already exist, **When** the user views the feed screen, **Then** existing items remain readable while a non-blocking status indicator shows that the feed is updating, and the manual refresh trigger is disabled until the active run completes.
2. **Given** a manual run is queued or running and the feed currently has zero items, **When** the user views the feed screen, **Then** the feed displays an explicit update-in-progress status and loading placeholders instead of a generic empty-feed prompt.
3. **Given** a manual run is active, **When** the user reloads the page, switches to another section and returns to the feed, or opens the feed in another browser session for the same account, **Then** the interface restores the persisted active status from the server and resumes tracking until completion.
4. **Given** the user is viewing the feed while a manual run is active, **When** the run completes with new materials available, **Then** the feed automatically refreshes to show the updated items while preserving any active search query and selected filters, displays clear completion feedback, and stops periodic status checks.
5. **Given** a manual run completes cleanly with zero new publications found in the user's sources and zero updated personal relevance scores, **When** the feed receives the terminal status, **Then** the in-progress indicator clears, periodic status checks stop, and the user sees a clear Russian message indicating that no new materials were found.
6. **Given** a manual run finishes (including `completed_with_warnings` or `failed`) while the user is away from the feed, **When** the user later returns to the feed, **Then** the terminal notice is shown **once** (tracked per user via a client-side last-seen marker); once dismissed or seen on a later visit, it does not remain pinned and starts no unnecessary status checks.

---

### User Story 3 - Cooldown, Daily Quota, Account Isolation, and Access Boundaries (Priority: P1)

The platform protects AI budgets and external connectors from rapid repeat runs: after a non-failed manual run, a per-user 15-minute cooldown applies, and each user is capped at 10 manual runs per day (both configurable). While a cooldown or daily limit is active, new manual runs are rejected on the server and the feed clearly communicates when refreshing will become available again. Guest users and unauthenticated callers cannot trigger runs or read other users' run states, and concurrent clicks never create duplicate runs.

**Why this priority**: Without strict server-side frequency controls, atomic duplicate protection, and authentication boundaries, manual triggers could cause runaway AI spend, external connector rate-limit blocks, or unauthorized cross-user access.

**Independent Test**: Verify that (a) triggering again during an active run, during the 15-minute cooldown, or after reaching 10 runs in a day is rejected server-side with clear next-available timing in the UI; (b) two concurrent requests start at most one run without double-counting quota; (c) guest mode hides/disables real manual runs and unauthenticated requests are rejected with zero runs started; and (d) repeated feed refreshes never trigger ingestion.

**Acceptance Scenarios**:

1. **Given** a user's previous manual run or one-time onboarding initial run finished in `completed` or `completed_with_warnings` and the 15-minute cooldown window is still active, **When** the user views the feed or attempts another manual run, **Then** the server does not start a new run and returns the remaining cooldown time, and the feed UI disables the trigger and clearly indicates when refreshing will be available again.
2. **Given** the 15-minute cooldown window expires and the user still has remaining daily quota, **When** the next-available time arrives, **Then** the manual refresh action becomes available again without requiring the user to sign out and back in.
3. **Given** a user has already used all 10 allowed runs for the current UTC calendar day (including any failed manual runs and any onboarding initial run executed that UTC day), **When** the user views the feed or attempts another manual run, **Then** the server rejects the request citing the daily limit and the `00:00 UTC` reset time, and the feed UI clearly communicates that the daily refresh limit has been reached and when all 10 slots reset in the user's local time.
4. **Given** an authenticated user double-clicks the refresh button or submits concurrent trigger requests from two browser tabs, **When** the requests reach the server, **Then** the system atomically starts at most one run and does not consume an extra quota slot or duplicate cooldown.
5. **Given** a visitor is using guest mode on the demo feed, **When** the guest views the feed, **Then** the real manual refresh trigger is unavailable and zero server-side trigger or status requests are sent.
6. **Given** an unauthenticated client attempts to trigger a manual run or inspect run status, **When** the request is processed, **Then** access is rejected without exposing account state or initiating background work.
7. **Given** an authenticated user reads, searches, filters, or refreshes the feed screen, **When** feed content or last-run status is loaded, **Then** those operations remain strictly read-only and never trigger source collection or AI analysis.

---

### User Story 4 - Honest Handling of Partial Failures, Complete Failures, Empty Sources, and Onboarding Overlap (Priority: P2)

External sources may fail individually, an entire run may fail or stall, a user may have zero active sources, or the user's one-time onboarding initial run may currently be executing. In every case, the system records the honest outcome, preserves the one-time onboarding invariant, lets users retry immediately after a complete failure (within their daily quota), and displays clear Russian feedback without leaking internal technical details.

**Why this priority**: Honest failure surfacing is required by project governance and prevents infinite loaders, user dead ends after transient external errors, or regressions in the existing onboarding flow.

**Independent Test**: Test five scenarios: (a) one healthy source + one failing source; (b) full run failure followed by immediate retry within the daily quota; (c) zero active sources; (d) attempting a manual refresh while the onboarding initial run is active; and (e) running a manual refresh after onboarding completes while confirming the onboarding run record remains unchanged.

**Acceptance Scenarios**:

1. **Given** a user has multiple active sources and either some (not all) sources fail or optional AI stages («Мнение общества» or personal relevance scoring) fail while at least one source and base AI analysis succeed (or zero new publications were collected), **When** the manual run completes, **Then** the system records `completed_with_warnings`, automatically displays the ready materials in the feed, and shows a non-blocking Russian warning that not all sources or scores could be updated.
2. **Given** a manual run fails completely (`failed`) because all active sources fail, base AI analysis (summary/general importance) fails for all new publications, the worker crashes/exhausts shared-lock retries, or a server-side staleness timeout expires, **When** the failure is recorded, **Then** the in-progress indicator stops, periodic status checks cease, the feed displays a clear non-technical Russian failure notice, and **no cooldown is applied** so the user can retry immediately as long as daily quota remains (with the failed attempt counted toward the 10-runs/day UTC quota).
3. **Given** an authenticated user has zero active sources (none added or all disabled), **When** the user views the feed or attempts a manual refresh, **Then** no source collection or paid AI calls execute, neither cooldown nor daily quota is consumed, and the feed explains that at least one active source must be added or enabled first.
4. **Given** the user's one-time onboarding initial run is currently queued or running, **When** the user views the feed or attempts to trigger a manual refresh, **Then** no duplicate parallel run is started, the feed indicates that synchronization is already underway, and the one-time onboarding invariant remains intact; once that onboarding run reaches a terminal state, it counts toward the user's 15-minute cooldown (for `completed`/`completed_with_warnings`) and daily quota (1 of 10).
5. **Given** another user's pipeline run is currently executing and the shared pipeline execution resource is temporarily busy, **When** the current user triggers a manual refresh, **Then** the run waits and retries automatically a bounded number of times in the background without corrupting shared data, transitioning honestly to `failed` if retries are exhausted.

---

### Edge Cases

- **Immediate retry after `failed` vs. daily quota**: A `failed` run imposes zero cooldown so a user can retry right away after a transient outage, but each `failed` run still consumes 1 of the user's 10 runs for the current UTC calendar day (`00:00 UTC` reset); once 10 runs are reached in that UTC day (whether succeeded or failed), further manual runs are blocked until `00:00 UTC`.
- **Concurrent double-click or multi-tab trigger**: Two simultaneous manual-run requests from the same account MUST be handled atomically so at most one run starts and at most one daily quota slot is consumed.
- **Overlap with one-time onboarding initial run (`006-onboarding-initial-run`)**: Manual runs are an independent persisted entity; executing or failing a manual run MUST NEVER reset, overwrite, or re-enable the one-time onboarding initial run. While an onboarding initial run is active, manual runs are temporarily unavailable. A finished onboarding initial run counts toward the manual 15-minute cooldown (when `completed` or `completed_with_warnings`; not when `failed`) and consumes 1 slot of the current UTC day's 10-run quota.
- **Legacy accounts and `skipped` onboarding accounts**: Registered accounts created before `006-onboarding-initial-run` or accounts whose onboarding initial run was `skipped` can freely use manual runs once they have at least one active source.
- **Zero active sources**: Attempting a manual refresh with zero active sources MUST NOT execute connectors or AI calls and MUST NOT consume cooldown or daily quota.
- **Source changes between manual runs**: Each manual run collects strictly from the user's currently active sources at the moment the run starts.
- **No user interests configured**: Manual runs without user interests remain valid — collection, normalization, entity extraction, story grouping, and common AI analysis (summary, general importance, «Мнение общества») execute cleanly while personal relevance scoring is skipped without error.
- **Stalled or crashed background execution**: If a background run crashes before recording a terminal state, a server-side staleness timeout MUST transition stale `queued`/`running` runs to `failed` so the UI stops tracking and allows an immediate retry (within daily quota).
- **Active search or filters during automatic refresh**: When a manual run completes, automatic feed reload MUST preserve the user's active search query and selected filters.
- **Session expiry or network loss during status tracking**: If the user's session expires while tracking an active run, status checks stop cleanly and standard authentication handling applies without infinite error loops.
- **Narrow mobile viewports (`390px`, `320px`)**: The manual refresh control, progress banner, and cooldown/quota notice MUST NOT cause horizontal overflow and MUST preserve touch targets of at least `44×44px`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST allow any authenticated (registered) user to manually initiate a background content refresh in personal mode scoped strictly to that user's active sources.
- **FR-002**: Initiating a manual run MUST execute asynchronously in the background and MUST NOT block interaction with the feed screen.
- **FR-003**: A personal manual run MUST collect only from the requesting user's active sources while writing newly collected items into the shared global content layer and reusing already-ingested publications and up-to-date shared AI summaries/importance scores so global content is never duplicated per user and unchanged paid AI calls are not repeated. When the user has interests, the run MUST also backfill missing personal relevance scores and recompute stale ones (after interest changes) for recent materials from the user's active sources, bounded by the per-run AI cap.
- **FR-004**: To keep latency and external AI spend predictable, each manual run MUST execute within environment-configurable bounds — defaulting to **at most 5 publications per source** and **at most 15 AI-analyzed units per run** — covering collection, normalization, entity extraction, story grouping, common AI analysis (summary and general importance), Community Opinion («Мнение общества») generation for eligible items, and personal relevance scoring (new, missing, or stale after interest changes) when the user has interests. When interests exist, personal relevance scoring MUST complete before transitioning to `completed`. The run MUST record `failed` when **all** active sources fail, base AI analysis (summary/general importance) fails for **all** new publications, the worker crashes/exhausts shared-lock retries, or staleness timeout expires; it MUST record `completed_with_warnings` when at least one source and base AI succeed (or zero new publications exist) and failures affect only a subset of sources or optional stages («Мнение общества» or personal relevance scoring), without hiding ready materials.
- **FR-005**: The system MUST enforce per-user server-side frequency and quota controls for manual runs, accounting for both manual runs and the one-time onboarding initial run (`006-onboarding-initial-run`):
  - A default **15-minute cooldown** (environment-configurable) applies after a manual run or onboarding initial run finishes in `completed` or `completed_with_warnings`.
  - A default **daily quota of 10 runs per user per UTC calendar day** (resetting all 10 slots simultaneously at `00:00 UTC`, environment-configurable) applies across all started manual runs and any onboarding initial run executed that UTC day.
  - When a manual run or onboarding initial run ends in `failed`, **no cooldown is applied** (the user may retry immediately), **while the failed run still counts toward the user's UTC daily quota**.
- **FR-006**: Whenever a manual run cannot start due to an active cooldown or exhausted daily quota, the server MUST reject the request with the specific blocking reason and the UTC timestamp (or remaining duration) until the next run is allowed, and the feed UI MUST present this clearly in plain Russian using the user's local browser timezone.
- **FR-007**: The system MUST atomically enforce on the server that at most one background content run is active per user at a time (accounting for both manual runs and the one-time onboarding initial run). Concurrent requests and double-clicks MUST NOT start a duplicate run and MUST NOT consume an extra daily quota slot.
- **FR-008**: Manual runs MUST remain a separate persisted record from the one-time onboarding initial run (`006-onboarding-initial-run`): triggering, completing, or failing a manual run MUST NOT alter, reset, or re-enable the account's one-time onboarding initial-run record. Reading the onboarding initial run state solely for overlap blocking, cooldown, and UTC daily-quota calculation MUST NOT mutate it.
- **FR-009**: All operations to trigger a manual run or inspect manual-run status/quota MUST require valid authentication scoped strictly to the requesting user. Guest users and unauthenticated requests MUST NEVER initiate background runs or view another user's run state.
- **FR-010**: Reading the feed and reading manual-run status/quota MUST remain strictly read-only operations and MUST NEVER trigger source collection or AI analysis as a side effect. Periodic scheduled background monitoring MUST remain disabled by default and MUST NOT be enabled by manual runs.
- **FR-011**: If the requesting user has zero active sources at trigger time, the system MUST NOT execute source connectors or paid AI calls, MUST NOT start a cooldown, and MUST NOT deduct from the user's daily quota; the server MUST return a clear non-technical refusal and the feed UI MUST guide the user to add or enable at least one source.
- **FR-012**: The system MUST persist manual-run records server-side per user, including lifecycle state (`queued`, `running`, `completed`, `completed_with_warnings`, `failed`), creation/start/completion timestamps, safe user-facing summary counts (sources processed/failed, new/analyzed materials), non-technical failure/warning category, and server-calculated cooldown and daily-quota availability metadata.
- **FR-013**: The feed screen for authenticated users MUST provide an accessible manual refresh control («Обновить ленту») and accurately render every state: ready to run, queued/running (non-blocking banner above existing cards or loading placeholders when the feed is empty), cooldown active (with time remaining in local time), daily quota exhausted (with `00:00 UTC` reset time rendered in local time), completed with new items or updated personal relevance scores (triggering automatic feed refresh while preserving active search/filters), completed with zero new items/updates, completed with warnings, and failed (allowing immediate retry if daily quota remains). If a run reaches a terminal state while the user is away from the feed, the terminal notice MUST be shown **once** on return (tracked per user via a client-side last-seen run marker) and MUST NOT repeat after dismissal or on later visits. All Russian copy MUST follow `docs/DESIGN.md` terminology and MUST NOT leak internal technical error details.
- **FR-014**: Active run status, cooldown timing, and daily quota state MUST persist across page reloads, navigation tab switches, and cross-session logins by restoring from the server. Periodic status checks MUST stop automatically once a terminal state is reached. Orphaned `queued`/`running` runs MUST transition to `failed` via a server-side staleness timeout, and temporary contention on the shared pipeline execution resource MUST be handled via bounded automatic background retries without masking failures as success.

### Key Entities *(include if feature involves data)*

- **User Manual Run**: Server-side persistent record representing a single manual feed-refresh execution for a user account. Attributes include owning account, lifecycle state (`queued`, `running`, `completed`, `completed_with_warnings`, `failed`), creation/start/completion timestamps, safe user-facing summary counts (sources processed/failed, materials collected/analyzed), and non-technical failure or warning category.
- **User Cooldown & Quota State**: Server-computed availability state for a user's next manual run (accounting for both manual runs and the onboarding initial run), including whether a manual run is currently allowed, blocking reason (`active_run`, `cooldown`, `daily_limit`, `no_active_sources`), cooldown expiration timestamp (when applicable), remaining runs out of the configured UTC daily limit, and next `00:00 UTC` daily quota reset timestamp.
- **Active User Source Subscription**: Existing link between a user account and a shared global source indicating which enabled sources are collected during that user's manual run.
- **Shared Content Unit & Personal Score**: Existing global publications, grouped story units, shared AI summaries/importance scores, and per-user relevance scores populated or reused during the manual run without duplicating global content per user.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of authenticated users with at least one reachable active source, no active cooldown, and remaining daily quota who tap «Обновить ленту» see an explicit update-in-progress indicator within 2 seconds and receive updated feed materials automatically upon completion without manually reloading the page.
- **SC-002**: 100% of repeat triggers during an active run, during the 15-minute cooldown, or after exhausting the 10-runs/day quota — as well as 100% of concurrent duplicate requests (double-clicks, multiple tabs) — result in 0 duplicate runs and 0 cooldown/quota bypasses.
- **SC-003**: 100% of completely failed runs (`failed`) allow immediate retry with 0 cooldown delay while remaining within the 10-runs/day quota, and 100% of failed runs are accurately counted toward the daily quota.
- **SC-004**: 100% of unauthenticated requests and 100% of guest-mode sessions result in 0 server-side manual runs and 0 cross-user state disclosures.
- **SC-005**: 100% of page reloads, tab switches, and re-logins performed during an active manual run or cooldown/quota window accurately restore server state on the feed, and 100% of periodic status checks cease automatically once the run reaches a terminal state.
- **SC-006**: 100% of partial-failure, complete-failure, stalled-run, zero-active-source, and zero-new-items scenarios conclude in a clear Russian UI state with 0 infinite loading indicators and 0 exposed internal technical error details; reusing already-analyzed shared sources produces 0 duplicate global publications, 0 redundant paid AI calls for unchanged items, and 0 activated periodic schedules.

## Assumptions

- **Confirmed Cooldown & Daily Quota Policy**: Manual runs enforce environment-configurable defaults of a **15-minute cooldown** after `completed`/`completed_with_warnings` runs and a **10 runs per UTC calendar day** (`00:00 UTC` simultaneous reset, shown in the user's local browser timezone) per-user quota. Both manual runs and the one-time onboarding initial run (`006-onboarding-initial-run`) count toward this cooldown and UTC daily quota, while the onboarding run record itself is never mutated by manual runs. Completely failed runs (`failed`) apply **no cooldown** (allowing immediate retry) but **still count toward the 10-runs/day UTC quota**. Zero-source refusals and duplicate concurrent triggers consume neither cooldown nor daily quota.
- **Personal Mode Only**: Global system-wide pipeline triggers and admin controls are explicitly out of scope (all registered accounts are equal; no admin role exists).
- **Single UI Entry Point on Feed**: The manual refresh trigger and its status/cooldown feedback live on the feed screen. Adding separate triggers on the «Мои источники» screen or auto-running on every source addition is out of scope.
- **Consistent Safe Per-Run Bounds**: Manual runs default to the same conservative environment-configurable bounds established in `006-onboarding-initial-run` (up to **5 publications per source** and **15 AI-analyzed units per run**, including «Мнение общества» and personal relevance scoring) to keep latency and AI spend predictable.
- **Isolation from Onboarding Initial Run**: The existing one-time onboarding initial run (`006-onboarding-initial-run`) retains its independent per-account one-time invariant and read-only status record from the perspective of manual runs; manual runs only read its status/timestamps for overlap blocking, cooldown, and UTC daily quota calculation.
- **UI Terminology & `docs/DESIGN.md` Synchronization**: All user-facing Russian copy follows `docs/DESIGN.md` (avoiding forbidden terms such as «кластер» or «ранжирование»). Because `docs/DESIGN.md` currently lacks manual-refresh states, updating the screen/state registry (and Figma prototype if needed) is scheduled after specification and plan approval, outside the Specify stage.
- **Technical Choices Deferred to Plan**: Specific API routes/status codes, database schema/migrations, staleness timeout thresholds, background queue/lock topology, status refresh transport/interval, and frontend state structure (including the exact client-side storage key for last-seen terminal run notifications) are intentionally excluded from this specification and will be designed during `/speckit-plan`.
