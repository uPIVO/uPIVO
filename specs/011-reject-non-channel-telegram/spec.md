# Feature Specification: Reject Non-Channel Telegram Sources

**Feature Branch**: `feat/011-reject-non-channel-telegram`
**Created**: 2026-12-22
**Status**: Clarified (Ready for Plan)
**Input**: User description: "Reject non-channel Telegram sources (personal user accounts, bots, basic groups, and supergroups/megagroups) so only Telegram broadcast channels are allowed across preview, add, replace, guest onboarding completion, and collection."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Reject Non-Channel Public Telegram Links Before Saving (Priority: P1)

A user (guest or authenticated) pastes a public Telegram link or handle (`@username`, `t.me/<username>`, `t.me/s/<username>`, `telegram.me/<username>`, or a post link) while adding a source, replacing an existing source's link, or setting up sources during onboarding. If the link points to a personal Telegram user account, a bot, a public group/supergroup, or a nonexistent username, the system rejects it before saving and explains in Russian why it cannot be added. If the link points to a public Telegram broadcast channel, the system accepts it and displays the channel's title.

**Why this priority**: Users are currently able to add personal Telegram accounts (and other non-channel targets) as sources, which violates product intent, pollutes the shared catalog, and fails or misbehaves during collection. Blocking invalid targets at entry prevents bad data and gives immediate feedback.

**Independent Test**: Can be fully tested by submitting one valid public broadcast channel, one personal user account, one bot, one public supergroup, and one nonexistent username through source preview, source creation, source URL replacement, and guest onboarding completion, verifying that only the broadcast channel succeeds and the others return clear Russian errors without creating catalog entries.

**Acceptance Scenarios**:

1. **Given** a guest or authenticated user enters a public Telegram broadcast channel link (e.g., `@telegram` or `https://t.me/telegram`), **When** the system previews or saves the source, **Then** the link is accepted, normalized to its canonical public channel URL, and its verified channel title is returned as the default display name.
2. **Given** a guest or authenticated user enters a personal Telegram user account link or handle, **When** they preview, add, replace a source link, or submit guest onboarding, **Then** the system rejects the request with a clear Russian message stating that personal Telegram accounts cannot be added and only public channels are supported, and does not persist the source.
3. **Given** a guest or authenticated user enters a Telegram bot link or handle, **When** they preview, add, replace, or submit guest onboarding, **Then** the system rejects the request with a clear Russian message stating that Telegram bots are not supported, and does not persist the source.
4. **Given** a guest or authenticated user enters a public Telegram group or supergroup link, **When** they preview, add, replace, or submit guest onboarding, **Then** the system rejects the request with a clear Russian message stating that Telegram groups and supergroups are not supported and only channels can be added, and does not persist the source.
5. **Given** a guest or authenticated user enters a syntactically valid but nonexistent Telegram username, **When** they preview, add, replace, or submit guest onboarding, **Then** the system rejects the request with a clear Russian message stating that the Telegram channel was not found, and does not persist the source.

---

### User Story 2 - Enforce Broadcast-Channel-Only Collection (Priority: P2)

When the system resolves or synchronizes a Telegram source in the background or on manual check—whether specified by public username or by private numeric channel identifier (`-100...` or `t.me/c/<id>`)—it accepts only Telegram broadcast channels. If the resolved Telegram target is a personal account, bot, basic group, or supergroup (including when discovered through the account's dialog list), collection refuses to ingest messages and marks the sync as failed honestly.

**Why this priority**: Private channel identifiers cannot be verified publicly before saving, and a previously valid username or legacy catalog row might resolve to a non-channel or supergroup. Enforcing broadcast-only rules in the collector closes the gap between entry validation and ingestion, aligning collection with documented product behavior.

**Independent Test**: Can be fully tested by invoking Telegram channel resolution and source synchronization against mocked/test Telegram entities representing a broadcast channel, a supergroup, a basic group, a personal user, and a bot (both via direct lookup and via dialog lookup for private IDs), verifying that only the broadcast channel succeeds and all others fail without saving posts.

**Acceptance Scenarios**:

1. **Given** a Telegram source resolves to a broadcast channel, **When** collection runs, **Then** the channel is resolved and its posts are collected normally.
2. **Given** a Telegram source (public link or private channel identifier) resolves to a supergroup, basic group, personal user account, or bot, **When** collection runs, **Then** resolution rejects the target as not a broadcast channel, no messages are ingested, and the sync result is recorded as failed without masking the error.
3. **Given** a private channel identifier is looked up in the authorized account's dialog list, **When** a matching dialog is a supergroup or basic group rather than a broadcast channel, **Then** the lookup ignores or rejects it and does not treat it as a valid channel.

---

### User Story 3 - Safe, Bounded, and Honest Handling of Verification Outages and Abuse (Priority: P3)

Public Telegram verification protects the platform against outbound request abuse (SSRF, disallowed redirects, oversized responses, excessive traffic) and handles external Telegram failures honestly without misclassifying outages as user input errors. Repeat checks for the same channel reuse cached verification results so normal preview-then-add flows do not double-count user quota.

**Why this priority**: Public source preview is accessible to unauthenticated guests as well as signed-in users. Expanding outbound verification to Telegram web pages must preserve strict security boundaries and reliable UX under rate limits or temporary Telegram outages.

**Independent Test**: Can be fully tested by simulating cached repeat lookups, rate-limit exhaustion, disallowed redirect targets, private/internal IP resolution, and temporary Telegram unavailability / stripped HTML responses, verifying that abuse vectors are blocked, cache hits avoid redundant fetches, and outages are never reported as "not found" or "personal account".

**Acceptance Scenarios**:

1. **Given** a user previews a public Telegram channel and immediately confirms adding it, **When** the add request runs within the cache validity window, **Then** the cached verification result is reused without performing a second external lookup or consuming additional uncached verification quota.
2. **Given** Telegram's public web page is temporarily unreachable, times out, returns a rate-limit/forbidden error, or returns unexpected stripped markup, **When** a user attempts to verify a public Telegram link, **Then** the system does NOT misclassify the link as nonexistent or as a personal account, and surfaces an honest temporary-unavailability outcome.
3. **Given** an unauthenticated guest requests source preview for a Telegram link, **When** the preview completes, **Then** no internal user state or existing catalog identifiers are exposed, and per-IP rate limits apply with retry guidance when exceeded.
4. **Given** an outbound verification request encounters a redirect to a disallowed host or resolves to a non-public/internal network address, **When** the verification executes, **Then** the request is blocked and no internal network data is accessed or leaked.

---

### Edge Cases

- **Broadcast channel with web feed preview disabled**: Some public broadcast channels disable the `/s/<username>` web message feed (causing `/s/` to redirect), while the primary `t.me/<username>` page still displays channel metadata and subscriber count. Classification MUST inspect the primary `t.me/<username>` page so valid broadcast channels with web feed preview disabled are still accepted.
- **Bots with low usage**: Telegram bots below the monthly active user threshold omit the monthly users counter on their public page, showing only the handle and bot-start action. They MUST still be accurately classified and rejected as bots.
- **Nonexistent usernames returning HTTP success**: Telegram serves an HTTP success page with placeholder markup (and a contact-style page title) for unoccupied usernames instead of a standard "not found" error. Classification MUST rely on structural page cues rather than HTTP status or page title alone.
- **Personal user accounts vs. nonexistent usernames**: Both personal accounts and nonexistent usernames display a message-sending action and similar page titles, but personal accounts include a user display name and handle while nonexistent usernames show placeholder markup without an entity title. They MUST be distinguished cleanly so users receive accurate feedback.
- **Silent rate limiting / stripped responses**: Under heavy traffic, Telegram may return an HTTP success status with empty or stripped markup lacking normal page markers. Such responses MUST be treated as temporary verification unavailability rather than "not found" or "personal account".
- **Private channel identifiers (`-100...`, `t.me/c/<id>`)**: Private channels have no public web preview page. They MUST NOT be rejected solely for lacking a public page; they pass structural validation at entry and are enforced as broadcast-only during collection.
- **Invite links and reserved paths**: Telegram invite links (`t.me/+...`, `t.me/joinchat/...`) and reserved Telegram system paths (`t.me/share`, `t.me/addstickers`, `t.me/proxy`, etc.) MUST continue to be rejected immediately during syntactic validation without making any external network request.
- **Replacing an existing source URL**: When a user replaces an existing source's URL with a non-channel Telegram link, the rejection MUST leave the user's existing source link unchanged.
- **Direct guest onboarding submission**: If a guest onboarding completion request submits a non-channel Telegram link directly (bypassing the UI preview step), the backend MUST still verify and reject it before creating a guest workspace or persisting any sources.
- **URL variants of the same channel**: Different public URL forms for the same channel (`@ChannelName`, `https://t.me/channelname`, `https://t.me/s/channelname/123`, `https://telegram.me/channelname`) MUST normalize to the same canonical identifier and share the same verification cache entry.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST accept only Telegram broadcast channels as valid Telegram sources across all source-entry flows: source preview, adding a source, replacing a source URL, and guest onboarding completion.
- **FR-002**: For every syntactically valid public Telegram link or handle (`@username`, `t.me/<username>`, `t.me/s/<username>`, `telegram.me/<username>`, including post links), the system MUST verify the target entity type against its primary public Telegram web page (`https://t.me/<username>`) before returning a successful preview or persisting the source.
- **FR-003**: System MUST reject public Telegram targets classified as personal user accounts, bots, basic groups, supergroups, or nonexistent usernames, and MUST NOT persist them to the shared source catalog or attach them to any user.
- **FR-004**: When rejecting a public Telegram target, the system MUST return a clear, specific Russian user-facing validation message distinguishing the rejection reason (personal account, bot, group/supergroup, or channel not found) and instructing the user to provide a public Telegram broadcast channel.
- **FR-005**: When a public Telegram broadcast channel passes verification, the system MUST return its canonical channel URL, normalized identifier, and resolved channel display title (falling back to `@username` if a display title is absent).
- **FR-006**: Public Telegram verification MUST enforce the same outbound security and abuse-prevention controls used for existing external source verification: allowlisted Telegram web hosts (`t.me`, `telegram.me`) over HTTPS only, manual validated redirects within a bounded hop limit, blocking all non-public/internal network addresses, bounded response size and timeout, explicit `Accept-Language: en-US,en;q=0.9` header, per-user / per-IP rate limiting with retry-after guidance, and TTL caching in the existing shared cache: **24 hours** for verified `broadcast_channel`, **15 minutes** for confirmed rejections (`personal_user`, `bot`, `group_or_supergroup`, `not_found`), and **no caching** for `unavailable`. No separate database blocklist table is introduced.
- **FR-007**: Unauthenticated guest access to source preview for Telegram links MUST preserve existing privacy and fail-closed authentication guarantees: no database queries, no disclosure of existing catalog IDs or internal state, and immediate rejection of invalid or expired credentials without falling back to guest mode.
- **FR-008**: When Telegram's public web page is temporarily unreachable, rate-limits the server, or returns an unexpected/stripped response, the system MUST NOT misclassify the target as a non-channel or nonexistent username, and MUST **fail closed** everywhere (preview, add, replace, and guest onboarding completion): return temporary unavailability (`503`) with a clear Russian message asking to retry later, refuse to save the unverified link, and never cache the `unavailable` outcome.
- **FR-009**: Private Telegram channel identifiers (`-100...` and `t.me/c/<id>`) MUST bypass public web verification at input time (after passing syntactic validation) and MUST be enforced as broadcast-only during Telegram collection.
- **FR-010**: During Telegram channel resolution and collection (including dialog lookup for private channel identifiers), the system MUST accept only Telegram broadcast channels and MUST reject personal user accounts, bots, basic groups, and supergroups as a **permanent non-retryable failure** (fail-fast on the first attempt without Celery retries), recording the error honestly in `sources.sync_status = 'error'` and `sources.last_error` without ingesting messages or masking the failure.
- **FR-011**: Existing non-channel Telegram sources already stored in the catalog prior to this feature MUST be removable via a dedicated release/maintenance script supporting `--dry-run` and `--apply`: inside a transaction, delete only confirmed non-channel rows (and their dependent records cleanly per schema cascades), while **skipping** any `unavailable` or network-error targets without deleting them. No live network calls may run inside Alembic migrations.
- **FR-012**: Frontend source-entry flows (adding a source, replacing a source link, and onboarding source setup for both guests and authenticated users) MUST display the server-provided Russian rejection message clearly to the user and MUST NOT add rejected Telegram targets to the user's source list or guest state.
- **FR-013**: Syntactically invalid Telegram inputs, invite links (`+...`, `joinchat/...`), and reserved Telegram system paths MUST continue to be rejected immediately without performing any external network request.

### Key Entities

- **Telegram Source Candidate**: A user-supplied Telegram reference normalized into either a public username candidate (requiring public entity verification) or a private numeric channel identifier (verified during collection).
- **Telegram Entity Classification**: The outcome of inspecting a public Telegram page: `broadcast_channel` (accepted), `personal_user`, `bot`, `group_or_supergroup`, `not_found` (all rejected with distinct user-facing reasons), or `unavailable` (indeterminate due to outage, rate limit, or stripped markup).
- **Shared Source**: A global catalog record representing a single verified channel (or structurally valid private channel identifier) referenced by one or more user subscriptions without duplicating content.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of tested non-channel public Telegram inputs (personal user accounts, bots, public groups/supergroups, and nonexistent usernames) are rejected before persistence across preview, add, replace, and guest onboarding completion flows.
- **SC-002**: 100% of tested valid public Telegram broadcast channels (including channels with web feed preview disabled) pass verification and display their resolved channel title within 3 seconds under normal network conditions.
- **SC-003**: 100% of non-channel Telegram targets (personal accounts, bots, basic groups, and supergroups) encountered during synchronization are rejected without ingesting any messages and surface an honest failed status.
- **SC-004**: 0% of simulated Telegram outage, rate-limit, or stripped-response scenarios are misclassified as a personal account, bot, group, or nonexistent channel.
- **SC-005**: Consecutive preview-then-add of the same public Telegram broadcast channel executes only 1 external verification request within the cache window, and 100% of outbound security negative scenarios (disallowed redirect hosts, non-public IP targets, excessive uncached requests) are blocked.

## Assumptions

- Public Telegram web pages (`t.me` / `telegram.me`) remain accessible from the backend server without authentication and continue to expose distinguishable structural cues for broadcast channels, bots, groups/supergroups, personal accounts, and nonexistent usernames when requested with a consistent English locale header.
- Expanding the public source preview outbound host allowlist to include Telegram web hosts (`t.me`, `telegram.me`) is captured in approved `ADR-0004` (`docs/adr/0004-telegram-tme-allowlist-source-preview.md`), complementing `ADR-0001`.
- Existing rate-limit budgets configured for external source verification are reused for Telegram public verification without introducing separate per-platform quotas.
- No new database tables are required (negative verification caching uses existing Redis with a 15-minute TTL; permanent collector errors reuse existing `sources.sync_status` and `sources.last_error`). A single schema-only forward Alembic migration aligns `ON DELETE CASCADE` on 5 pre-existing foreign keys referencing `sources.id` / `feed_items.id` (no live network calls in migrations).
- Private Telegram channel identifiers (`-100...`, `t.me/c/<id>`) cannot be verified anonymously over public HTTP and are verified exclusively by the authenticated Telegram collector during synchronization.
