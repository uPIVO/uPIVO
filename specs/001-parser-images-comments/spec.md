# Feature Specification: Parser Images and Community Opinion Summaries

**Feature Branch**: `feat/parser-images-comments`

**Created**: 2026-12-02

**Status**: Draft

**Input**: User description: "Добавить поддержку картинок и комментов для парсеров. Картинка только при раскрытии новости. Коммента формировали выжимку 'мнение общества' под выжимкой новости"

## Clarifications

### Session 2026-12-02

- Q: How should parsers cap and select comments for popular publications? → A: Collect up to 50 top-rated comments (with limited reply depth) plus a small batch of recent comments (up to 15 newest not already in the top set). For Telegram, derive each comment's score from its total reaction count (`message.reactions.results`), select reacted comments as `top` (up to 50), and fill any remaining slots up to the cap with recent comments (falling back to the latest 50 if no comments have reactions). Pass selection/recency context so the summarization model can distinguish top-rated vs. recent comments.
- Q: When should background comment refreshes run and trigger Community Opinion regeneration within the 24-hour window? → A: Run staged checks at ~1 hour, ~6 hours, and ~24 hours after publication (then stop polling). Regenerate the Community Opinion summary only when enough new comments have arrived (e.g., at least 5 new comments or +25% growth since the last generation). Note that this schedule is a v1 baseline and will need cost optimization later.
- Q: Should raw collected comments be exposed to users in the API/UI or kept strictly internal? → A: Expose persisted raw comments via the read-facing API and display them in an optional collapsible section beneath the Community Opinion summary (collapsed by default, expandable on demand).
- Q: How should stored images be served with respect to authentication? → A: Serve stored images via public unauthenticated URLs using unguessable identifiers (e.g., UUIDs) from managed media storage; document this as an intentional exception to Constitution Principle III because news images are shared public content rather than personal data.
- Q: What format, size, count, and retention limits should apply to stored images? → A: Accept standard raster formats (`JPEG`, `PNG`, `WebP`), cap at 10 MB per image and 10 images per news item, and defer automatic retention/pruning beyond v1. If media storage becomes full or unavailable during ingestion, log the error and skip image storage gracefully so text ingestion and the rest of the pipeline keep working without breaking.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Preview Image in Feed and Full Image Gallery When Expanded (Priority: P1)

A reader scans the feed as a compact list of headlines, short text, and at most one primary preview image per item or cluster so the feed stays scannable. When the reader expands a single news item or a news cluster, the reader sees all collected images associated with that item or cluster so they can inspect full visual context (charts, screenshots, photos) alongside the summary.

**Why this priority**: Showing one preview image in the feed aids quick recognition without cluttering the list, while revealing all collected images upon expansion gives full visual context when the reader is interested.

**Independent Test**: Can be fully tested by ingesting a news item with multiple attached images, verifying the collapsed feed card shows only one primary preview image, and expanding the item to verify all collected images are displayed reliably even if the original external links later expire.

**Acceptance Scenarios**:

1. **Given** a news item or cluster has one or more collected images, **When** the reader views the collapsed feed, **Then** at most one primary preview image is shown on the feed card.
2. **Given** a news item or cluster has multiple collected images, **When** the reader expands the item or cluster, **Then** all collected images are displayed inside the expanded view.
3. **Given** collected images were saved at ingestion time, **When** the original external image URLs become unavailable or block third-party embedding, **Then** both the feed preview and the expanded view still display the images from the platform's own managed media storage.

---

### User Story 2 - Read "Community Opinion" Summary Beneath the News Summary (Priority: P1)

When a reader expands a news item or a news cluster that has public discussion in its source(s), the reader sees a dedicated **"Community Opinion" ("Мнение общества")** summary block positioned directly beneath the main news summary. For a cluster of multiple related items, the Community Opinion reflects the combined discussion across the cluster's items rather than only a single source.

**Why this priority**: Public comments often surface counterarguments, practical experience, skepticism, or consensus that the article itself omits, directly increasing the analytical value of reading a story in UPIVO.

**Independent Test**: Can be fully tested by ingesting a news item (and a multi-item cluster) with substantive comments, generating the summaries, and verifying that the "Community Opinion" block appears directly under the main news summary with a concise synthesis of commenters' viewpoints.

**Acceptance Scenarios**:

1. **Given** an expanded news item has collected comments sufficient to summarize, **When** the reader opens the item, **Then** a "Community Opinion" summary block appears directly below the main news summary.
2. **Given** an expanded news cluster combines multiple related items that have comments, **When** the reader opens the cluster, **Then** a single unified "Community Opinion" summary block appears below the cluster's main summary, synthesizing reactions across the clustered items.
3. **Given** multiple readers view the same news item or cluster, **When** they open the expanded view, **Then** they see the same shared Community Opinion summary without triggering duplicate comment collection or duplicate summary generation.

---

### User Story 3 - Graceful Handling of Missing Media, Missing Comments, and Low-Signal Discussions (Priority: P2)

Many news items have no images, have comments disabled, have zero comments, or only have trivial noise (e.g., single-emoji or "first!" replies). In these cases, both the feed card and the expanded view remain clean without broken image placeholders or fabricated community opinions.

**Why this priority**: Clean fallback behavior prevents visual brokenness and avoids misleading users with empty or hallucinated "community opinion" blocks.

**Independent Test**: Can be fully tested by ingesting items with (a) no images, (b) an unreachable image URL, (c) zero comments, and (d) only trivial noise comments, and verifying that no broken image icons or misleading Community Opinion blocks are rendered.

**Acceptance Scenarios**:

1. **Given** a news item or cluster has no collected images (or image download failed during ingestion), **When** the reader views it in the feed or expands it, **Then** no broken image placeholder is shown and the text layout remains intact.
2. **Given** a news item or cluster has no comments or lacks enough meaningful comments to summarize, **When** the reader expands it, **Then** the "Community Opinion" block is omitted without inventing opinions.

---

### Edge Cases

- What happens when a single news item or a news cluster contains multiple images? The collapsed feed displays one primary preview image, and the expanded view displays all collected images.
- What happens when a source post contains non-image media (videos, GIFs, stickers, audio, documents)? Non-image media is not treated as a feed image in this feature; if a preview/thumbnail image is unavailable or out of scope, the item simply has no image.
- What happens when an image file exceeds the size limit (10 MB), has an unsupported format (outside `JPEG`/`PNG`/`WebP`), exceeds the per-item limit (10 images), fails to download, or managed media storage is full/unavailable during collection? Ingestion skips saving the image(s), logs the failure without failing text/comment ingestion or breaking the feed, and leaves the item without that media.
- What happens when comments on the source are disabled, empty, or consist only of spam/trivial reactions? No Community Opinion summary is generated, and the UI omits the block.
- What happens when a cluster merges items from both comment-bearing sources (e.g., discussion threads) and comment-less items? The Community Opinion summary is synthesized from whichever clustered items have collected comments.
- What happens when new comments arrive after the initial ingestion of a news item? Background collection runs staged refreshes at ~1 hour, ~6 hours, and ~24 hours after publication (then stops polling) and updates the Community Opinion summary only if enough new comments have arrived (e.g., at least 5 new comments or +25% growth since the last generation).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Source parsers MUST extract image references and collect public comments across the 4 active source types (`telegram`, `reddit`, `habr`, `youtube`) where available. The unimplemented `rss` and `web` stubs are out of scope for v1.
- **FR-002**: System MUST download and store collected images (`JPEG`, `PNG`, `WebP`; max 10 MB per file; max 10 images per news item) in managed media storage during ingestion rather than relying on external hotlinks, and serve them via public unauthenticated URLs using unguessable identifiers (e.g., UUIDs) so images remain accessible and consistent over time (documented as an intentional Constitution Principle III exception since news images are shared public content). If media storage is full or unavailable, ingestion MUST log the error and skip image storage gracefully without failing text or comment ingestion.
- **FR-003**: When a news item or cluster has one or more collected images, the collapsed feed view MUST display at most one primary preview image per item or cluster (omitting any image slot when none exist).
- **FR-004**: When a user expands a news item or cluster, the expanded view MUST display all collected images associated with that item or cluster.
- **FR-005**: Source parsers MUST collect a bounded set of raw public comments associated with each publication (preserving authorship, reply hierarchy, and score/likes/reactions metadata where provided by the source) for the source types in scope (per FR-001): up to 50 top-rated comments (with limited reply depth) plus up to 15 newest comments not already in the top set. For Telegram, comment score is derived from total reaction count; when fewer than 50 comments have reactions (or none do), parsers MUST backfill the remaining slots up to the cap with recent comments.
- **FR-006**: System MUST collect comments during initial item ingestion and run staged background refreshes at ~1 hour, ~6 hours, and ~24 hours after publication (stopping polling after 24 hours); the Community Opinion summary MUST be regenerated only when enough new comments have arrived since the last generation (e.g., at least 5 new comments or +25% growth).
- **FR-007**: System MUST persist raw collected comments linked to their source publication so data remains consistent, auditable, and reusable for summary regeneration without re-fetching from the external source.
- **FR-008**: System MUST generate a shared "Community Opinion" ("Мнение общества") summary from the collected comments for both individual news items and multi-item clusters (passing selection/recency context so the model can distinguish top-rated consensus from recent reactions), and store it as a distinct summary artifact separate from the main news summary.
- **FR-009**: Read-facing views MUST display the "Community Opinion" summary directly beneath the main news summary inside the expanded item or cluster view (omitting the block when no meaningful comment summary exists), and MUST expose persisted raw collected comments via the API and display them in an optional collapsible section beneath the Community Opinion summary (collapsed by default, expandable on demand) when comments exist.
- **FR-010**: System MUST skip generating a Community Opinion summary when a publication or cluster has fewer than a minimum threshold of meaningful comments, and MUST NOT fabricate opinions when comments are absent or uninformative.

### Key Entities *(include if feature involves data)*

- **Feed Item Image**: Represents a visual media asset collected from a publication; includes its association to the source item, a stable internal storage reference/identifier, ordering/primary flag, and basic metadata (dimensions or media type, original source reference). Shared across all users.
- **Source Comment**: Represents a raw public comment collected from a source publication; includes association to the feed item, external comment identifier (for deduplication), text content, optional parent comment reference (for reply threads), author display label, score/likes if available, and source timestamp. Shared across all users.
- **Community Opinion Summary**: Represents the synthesized summary of public discussion ("Мнение общества") for either a single feed item or a content cluster; stored separately from the main news summary, linked to its target item or cluster, with generation metadata (e.g., comment count covered, generation timestamp) to avoid redundant regeneration when inputs have not changed.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 95%+ of feed items/clusters from in-scope sources that contain supported images display 1 primary preview image in the collapsed feed and all collected images in the expanded view, served from managed media storage without external hotlinks.
- **SC-002**: For 95%+ of expanded news items and clusters from in-scope sources that meet the minimum comment threshold, a "Community Opinion" summary appears directly beneath the main news summary.
- **SC-003**: 0% of items without comments or below the minimum comment threshold display a fabricated or empty "Community Opinion" block.
- **SC-004**: Repeatedly opening an expanded news item or cluster by multiple users triggers zero duplicate external source fetches or duplicate summary generations when underlying comments have not changed.

## Assumptions

- **Shared Data Model**: Consistent with the project's core architecture, collected images, raw comments, and Community Opinion summaries belong to the shared global content layer and are never duplicated per user.
- **Minimum Comment Threshold**: A small default minimum (e.g., at least 3 non-trivial comments) is assumed as a reasonable baseline to avoid summarizing 1–2 random replies; exact tuning can be finalized during planning.
- **Per-User Read-State Optimization Deferred**: Because news items and comments are shared globally across users, v1 uses a shared 24-hour freshness window with staged refreshes (~1h, ~6h, ~24h) as a baseline, expected to be cost-optimized later (e.g., skipping refreshes when no unviewed subscribers remain or demand is low).
- **Language**: Community Opinion summaries are produced in the same user-facing language as the main news summaries (Russian).
- **Image Retention Deferred**: Automatic pruning/TTL cleanup of old stored images (e.g., 30–90 days while preserving images referenced by saved digests/favorites) is deferred beyond v1; v1 relies on per-file/per-item caps and graceful degradation if storage fills up.
- **Backend-Only Delivery Scope (v1)**: This feature delivers backend ingestion, storage, AI summarization, and read-facing REST API contracts (`GET /api/feed`, `GET /api/feed/{item_id}`, `GET /media/{storage_key}`). Frontend UI rendering of feed cards, expanded galleries, and collapsible comment sections is out of scope for this specification and will be built in the separate frontend phase.
- **Technical Choices Deferred**: Specific object-storage backend, database schema/migrations, AI adapter prompts, and API/UI component designs are intentionally excluded from this specification and will be decided in `/speckit-plan`.
