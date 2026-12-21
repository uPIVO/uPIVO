# Feature Specification: Universal Source Links & Multi-Feed Support

**Feature Branch**: `feat/007-universal-source-links`

**Created**: 2026-12-21

**Status**: Clarified & Approved

**Input**: User description: "Давай сделаем так, чтобы везде можно было просто скинуть ссылку открытого канала/треда/автора/канала, чтобы юзер не парился. Для тг ещё через `@` чтобы указать можно было" — plus confirmed scope decisions for Habr multi-feed support, Reddit subreddit extraction, immediate SSRF-hardened YouTube channel resolution (channels only), and Telegram public channel/post extraction (rejecting invites).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Paste Any Public Source Link or Telegram `@username` Everywhere (Priority: P1)

A user adding or replacing a source in UPIVO — during onboarding, in the Sources screen, or when replacing a broken source — can paste whichever public link they copied from a browser or messenger (without manually stripping tracking parameters, tab suffixes, or post IDs), or type a Telegram `@username` or Reddit `r/<name>` shorthand directly. The system recognizes the platform automatically, normalizes the link to the parent channel, subreddit, or feed, and attaches it consistently.

**Why this priority**: Reducing link-formatting friction at every entry point is the core user request and removes the main failure point when users set up their feed.

**Independent Test**: Paste representative links for Telegram (`@username`, `t.me/channel`, `t.me/s/channel/123`), Reddit (`r/python`, `old.reddit.com/r/python/hot?utm_source=x`, `reddit.com/r/python/comments/abc123/post_title/`), Habr, and YouTube across onboarding, Add Source, and Replace Broken Source; verify each resolves to the expected canonical source and can be attached without manual editing.

**Acceptance Scenarios**:

1. **Given** an authenticated user on onboarding or the Add Source dialog, **When** they enter `@durov`, `t.me/s/durov/42?single`, or `https://telegram.me/durov/100`, **Then** the system identifies Telegram, normalizes the input to the public channel `https://t.me/durov` with default name `@durov`, and allows saving it.
2. **Given** an authenticated user on onboarding or the Add Source dialog, **When** they enter `r/programming`, `/r/programming`, `https://old.reddit.com/r/programming/top/?t=week`, `https://www.reddit.com/r/programming/comments/1abcde/some_title/`, or `https://www.reddit.com/r/programming/s/xyz123`, **Then** the system identifies Reddit, normalizes the input to the subreddit `https://www.reddit.com/r/programming/` with default name `r/programming`, and allows saving it.
3. **Given** an authenticated user replacing a broken source link, **When** they paste any supported shorthand (`@username`, `r/<name>`) or full public link with extra path/query tails, **Then** the replacement flow applies the exact same parsing and normalization rules as onboarding and Add Source.
4. **Given** a user pastes a link without an explicit `https://` scheme (such as `t.me/channel`, `habr.com/ru/hubs/python/`, `reddit.com/r/rust`, or `youtube.com/@veritasium`) or with surrounding whitespace, **When** they submit it, **Then** the input is accepted without requiring manual scheme entry or trimming.

---

### User Story 2 - Subscribe to Distinct Habr Feeds: Hubs, Authors, Companies, Flows, and General Feed (Priority: P1)

A user interested in a specific part of Habr — a thematic hub, an individual author, a corporate blog, a content flow, or the general articles feed — pastes the Habr page or RSS link they are reading. UPIVO treats each Habr feed kind and target slug as its own distinct shared source rather than collapsing every Habr link into the single general feed, and background synchronization fetches articles specifically from that feed.

**Why this priority**: Collapsing hub, author, company, and flow links into the general Habr feed silently breaks user expectations and makes topic-focused Habr subscriptions impossible.

**Independent Test**: Add one source of each Habr variety (general feed, hub, author, company blog, flow), confirm each creates a separate shared source with its own canonical RSS address and human-readable default name, and verify that subscribing another user via an equivalent URL variant (for example, legacy `/company/<slug>/blog/` vs `/companies/<slug>/articles/`) attaches to the exact same shared source.

**Acceptance Scenarios**:

1. **Given** a user pastes a Habr hub link (`habr.com/ru/hubs/python/`, `habr.com/ru/hubs/python/top/daily/`, `habr.com/ru/hub/python/`, or `habr.com/ru/rss/hubs/python/articles/`), **When** previewing and adding the source, **Then** it resolves to a dedicated hub source backed by `https://habr.com/ru/rss/hubs/python/articles/` and distinct from the general Habr feed.
2. **Given** a user pastes a Habr author link (`habr.com/ru/users/alice/`, `habr.com/ru/users/alice/publications/`, `habr.com/ru/users/alice/publications/articles/`, `habr.com/ru/users/alice/articles/`, or `habr.com/ru/rss/users/alice/articles/`), **When** previewing and adding the source, **Then** it resolves to a dedicated author source backed by `https://habr.com/ru/rss/users/alice/publications/articles/` (never `/publications/all/`).
3. **Given** a user pastes a Habr company or corporate blog link (`habr.com/ru/companies/yandex/`, `habr.com/ru/companies/yandex/articles/`, `habr.com/ru/companies/yandex/profile/`, `habr.com/ru/company/yandex/blog/`, `habr.com/ru/companies/yandex/articles/123456/`, or `habr.com/ru/rss/companies/yandex/articles/`), **When** previewing and adding the source, **Then** it resolves to a dedicated company blog source backed by `https://habr.com/ru/rss/companies/yandex/articles/`.
4. **Given** a user pastes a Habr flow link (`habr.com/ru/flows/develop/`, `habr.com/ru/flows/develop/articles/`, `habr.com/ru/flows/develop/top/`, or `habr.com/ru/rss/flows/develop/articles/`), **When** previewing and adding the source, **Then** it resolves to a dedicated flow source backed by `https://habr.com/ru/rss/flows/develop/articles/`.
5. **Given** a user pastes a Habr general feed link (`habr.com`, `habr.com/ru/`, `habr.com/ru/articles/`, `habr.com/ru/all/`, `habr.com/ru/feed/`, or `habr.com/ru/rss/articles/`), **When** previewing and adding the source, **Then** it resolves to the existing shared general Habr source (`https://habr.com/ru/rss/articles/`) without duplicating existing subscriptions.
6. **Given** a Habr hub, author, company, or flow source is attached and synchronized, **When** background collection runs, **Then** it fetches publications from that source's specific RSS feed rather than skipping it or falling back to the general Habr feed.

---

### User Story 3 - Add YouTube Channels via `@handle` or Custom URL with Immediate Safe Resolution (Priority: P1)

A user copies a YouTube channel link from the address bar — whether it uses `@handle`, `/c/<name>`, `/user/<name>`, a channel tab such as `/@handle/videos` or `/@handle/streams`, `/channel/UC...`, or the official channel RSS feed — and pastes it into UPIVO. For handle and custom URLs, the system resolves the canonical YouTube channel identifier (`UC...`) immediately during preview, attachment, or replacement under strict SSRF protections, so the user gets immediate confirmation (and a readable channel name when available) or an immediate clear error if the channel does not exist.

**Why this priority**: Almost all user-copied YouTube channel URLs today use `@handle`, not raw `UC...` IDs; rejecting `@handle` links makes YouTube effectively unusable for everyday users, while resolving user-supplied URLs over the network introduces a critical security boundary that must be enforced from day one.

**Independent Test**: Submit a YouTube `@handle`, `/@handle/videos`, `/c/<name>`, `/user/<name>`, `/channel/UC...`, and official RSS link; verify all resolve immediately to `https://www.youtube.com/channel/UC...` and attach cleanly. Submit a non-existent handle, a video link, a Shorts link, a playlist link, and SSRF-probe URLs (disallowed hosts, non-HTTPS schemes, redirects to internal addresses); verify all are rejected with safe Russian errors and zero outbound requests to disallowed targets.

**Acceptance Scenarios**:

1. **Given** an authenticated user pastes `https://www.youtube.com/@veritasium`, `youtube.com/@veritasium/videos`, `m.youtube.com/@veritasium/streams`, `https://www.youtube.com/c/ExampleChannel/featured`, or `https://www.youtube.com/user/ExampleUser/live`, **When** previewing, attaching, or replacing a source, **Then** the system resolves the channel immediately to its canonical 24-character `UC...` channel ID, normalizes the URL to `https://www.youtube.com/channel/UC...`, prefills the channel title when available, and saves the source.
2. **Given** an authenticated user pastes `https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx/shorts` or `https://www.youtube.com/feeds/videos.xml?channel_id=UCxxxxxxxxxxxxxxxxxxxxxx`, **When** previewing, attaching, or replacing a source, **Then** the system extracts `UCxxxxxxxxxxxxxxxxxxxxxx` directly without requiring an outbound network lookup and normalizes to `https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx`.
3. **Given** an authenticated user pastes a link to a YouTube video (`/watch?v=...`, `youtu.be/...`, `/shorts/<id>`, `/embed/...`, `/clip/...`, `/live/<id>`), playlist (`/playlist`, `?list=...`), search (`/results`), or the YouTube homepage, **When** they submit it, **Then** the system rejects the input before making any outbound network request and shows a clear Russian error stating that only links to YouTube channels are supported.
4. **Given** an authenticated user pastes a syntactically valid YouTube `@handle` for a channel that does not exist or cannot be resolved within the timeout, **When** previewing, attaching, or replacing a source, **Then** the system returns a clear Russian error explaining that the channel was not found or could not be verified right now, without leaking internal network details.

---

### User Story 4 - Actionable Russian Errors, Preview Integrity & Consistent Deduplication (Priority: P2)

Whenever a user submits an unsupported link, an invalid format, or a duplicate source expressed in a different URL form, every screen in UPIVO shows a specific, human-readable Russian explanation of what went wrong — never overwriting specific reasons with a vague generic error, never leaking English internal error text, and never creating duplicate subscriptions when the same underlying source is pasted in two different formats.

**Why this priority**: Clear feedback tells users how to fix a rejected link (for example, pasting a channel link instead of a video or invite link) on the first try, and reliable deduplication keeps the shared source catalog clean.

**Independent Test**: Submit invalid links (YouTube video, Telegram invite, standalone Habr article, Reddit user profile, unknown domain) in both onboarding and Add Source; verify both screens show the same specific Russian reason. Add the same source twice using two different URL formats per platform; verify deduplication prevents duplicate records and notifies the user cleanly.

**Acceptance Scenarios**:

1. **Given** a user on the onboarding sources screen pastes a rejected link (such as a YouTube video URL, a Telegram invite link `t.me/+abc`, or a Habr single article URL), **When** validation fails, **Then** the onboarding screen displays the specific Russian validation message explaining why that link was rejected (rather than overwriting it with a generic unsupported-platforms message).
2. **Given** a user already subscribed to a source via one URL format (e.g., `@channel`, `r/python`, `habr.com/ru/company/yandex/blog/`, or `youtube.com/@veritasium`), **When** they submit an alternate format of the same source (`t.me/s/channel/99`, `reddit.com/r/Python/comments/123/t/`, `habr.com/ru/companies/yandex/articles/`, or `youtube.com/channel/UC...`) manually in onboarding, Add Source, or Replace Broken Source, **Then** both resolve to the same shared source identity without duplicating the global source or user link, and the server responds with `409 Conflict` and a clear Russian message ("Вы уже подписаны на этот источник"); if the existing subscription is disabled, the response/UI indicates it already exists and offers to re-enable/reconnect it. When a **different** user submits an alternate format, it attaches cleanly to the same existing global source.
3. **Given** a user is on the preview/confirmation step after entering a valid link, **When** reviewing the detected platform and display name before saving, **Then** the system prevents submitting a mismatched platform and canonical URL combination.

---

### User Story 5 - Seamless Guest Mode & Post-Signup Source Migration (Priority: P2)

A guest user configuring sources before creating an account gets the same live server-backed source preview and link-format convenience across Telegram, Habr, Reddit, and YouTube as a registered user (guest entry is not offline-only). When the guest later registers an account, every valid source they added in guest mode migrates cleanly to their new account, silently deduplicating any equivalent aliases without showing false conflict errors.

**Why this priority**: Currently guest-mode local parsing accepts Habr hub URLs and YouTube `@handle` URLs that fail during post-signup migration, and rejects Telegram `@username` and Reddit `r/<name>` shorthands that the server supports.

**Independent Test**: As a guest, add sources using `@username`, `t.me/s/channel/123`, `r/python`, `reddit.com/r/python/comments/abc/title/`, a Habr hub/author/company/flow link, and a YouTube `@handle` channel link; verify guest preview resolves YouTube `@handle` and verifies Habr RSS via the server preview endpoint under per-IP rate limiting, prevents duplicate guest entries across equivalent canonical identities, and after registration migrates all valid guest sources cleanly into the account's Sources list (silently collapsing any duplicate aliases).

**Acceptance Scenarios**:

1. **Given** a guest user on onboarding or Add Source, **When** they enter `@username`, `t.me/channel/123`, `r/python`, `reddit.com/r/python/comments/abc/title/`, any supported Habr feed URL, or a YouTube `@handle`/`/c/`/`/user/` channel link, **Then** guest mode validates and previews the link via the server preview flow using the exact same platform rules, live Habr RSS verification, and YouTube `UC...` resolution as authenticated users (subject to stricter per-IP rate limiting).
2. **Given** a guest user who added valid sources across all four platforms, **When** they complete registration and guest data migration runs, **Then** all valid guest sources are attached to their new account without format-mismatch validation errors, and any duplicate aliases referring to the same canonical source are silently deduplicated without error.
3. **Given** a guest user added a source whose upstream verification fails during migration (e.g., a deleted channel or temporarily unavailable feed), **When** migration runs, **Then** all other valid guest sources still migrate successfully and the user receives clear Russian feedback about any source that could not be migrated.

---

### Edge Cases

- **Whitespace, casing, and trailing noise**: Leading/trailing spaces, mixed-case hosts (`HTTPS://WWW.HABR.COM/...`), mixed-case Telegram usernames or Reddit subreddits, redundant trailing slashes, UTM/tracking query parameters (`?utm_source=...`, `?si=...`, `?fbclid=...`), and `#fragment` anchors are stripped or normalized consistently across all 4 platforms.
- **Telegram invite links vs public post links vs private channel links**:
  - `t.me/+AbCdEf` and `t.me/joinchat/AbCdEf` (including `telegram.me` variants) MUST be rejected with a clear Russian error.
  - `t.me/<username>/<post_id>` and `t.me/s/<username>/<post_id>` (including `?single` or `?comment=123`) MUST extract the parent channel `https://t.me/<username_lower>`.
  - `t.me/<username>/<non_numeric_segment>` (e.g., `t.me/addstickers/...`, `t.me/proxy?...`, `t.me/iv?...`, `t.me/share/...`, `t.me/boost/...`) MUST be rejected rather than misread as a channel.
  - Existing private channel references `t.me/c/<digits>` (with optional post suffix `t.me/c/<digits>/<post_id>`) and marked numeric IDs (`-100<digits>`) MUST be handled consistently across server preview, attach, and replace (stripping `/<post_id>` to the channel identity), while bare words without `@` (e.g., `durov`) are rejected in universal auto-detect inputs with a hint to use `@username` or `t.me/username`.
  - Telegram usernames shorter than 5 characters, longer than 32 characters, or starting with a digit/underscore MUST be rejected identically on client and server.
- **Habr non-feed URLs and tricky paths**:
  - Standalone article URLs without a company scope (`habr.com/ru/articles/123456/`, `habr.com/ru/post/123456/`), news pages (`habr.com/ru/news/`, `habr.com/ru/news/123456/`, `habr.com/ru/rss/news/`), sandbox, search, comments, and settings pages MUST be rejected with a clear Russian error explaining which Habr links are supported (general feed, hub, author, company blog, flow).
  - Author URLs ending in `/publications/all/` or `/rss/users/<login>/articles/` MUST normalize to `/rss/users/<login>/publications/articles/` (never `/publications/all/`, which serves empty HTML instead of RSS on Habr).
  - Legacy singular company paths (`/company/<slug>/`, `/company/<slug>/blog/`) and company article links (`/companies/<slug>/articles/<id>/`) MUST normalize to the plural company RSS feed `/rss/companies/<slug>/articles/`.
  - Mobile Habr host (`m.habr.com`) and `www.habr.com` MUST be accepted alongside `habr.com`.
- **Reddit non-subreddit URLs and mobile links**:
  - `redd.it/<post_id>` short links do not contain a subreddit name and MUST be rejected with a clear Russian error (no outbound resolution).
  - Mobile share links containing a subreddit (`/r/<name>/s/<share_id>`) and post links (`/r/<name>/comments/<id>/...`) MUST extract `r/<name>`.
  - User profile links (`/u/<name>`, `/user/<name>`), multireddits (`/user/<name>/m/<multi>`), homepage (`reddit.com/`), and search (`/search`) MUST be rejected with a clear Russian error.
  - Subreddit names with invalid characters or length outside 1–21 characters MUST be rejected identically on client and server.
- **YouTube tricky paths & security edge cases**:
  - `youtube.com/shorts/<video_id>` MUST be rejected as a video link, whereas `youtube.com/@handle/shorts` and `youtube.com/channel/UC.../shorts` MUST be accepted as channel links (stripping the `/shorts` channel tab).
  - `youtube.com/live/<video_id>` MUST be rejected as a video link, whereas `youtube.com/@handle/live` and `youtube.com/channel/UC.../live` MUST be accepted as channel links (stripping the `/live` channel tab).
  - `youtube.com/@handle/videos?view=0&sort=dd` MUST strip both the `/videos` tab and query parameters before resolution.
  - `youtu.be/...` MUST always be rejected (it only addresses videos/clips, never channels).
  - URLs containing embedded credentials (`https://youtube.com@evil.example/@handle`), non-standard ports (`https://youtube.com:8443/@handle`), punycode/lookalike hosts, or URLs that redirect to a disallowed host or private/loopback/link-local IP MUST be rejected safely before any disallowed network connection occurs.
  - Oversized or slow-streaming responses during YouTube channel resolution MUST abort cleanly at the size limit or total deadline without hanging the request or exhausting server memory.
- **Input length and malformed URLs**:
  - Empty/whitespace-only inputs, strings exceeding the maximum URL length (4096 characters), control characters, and non-HTTP(S) schemes (`javascript:`, `file:`, `ftp:`, `data:`) MUST be rejected immediately with a clear Russian error.

## Clarifications

### Session 2026-12-21

- **Q1 (`FR-012`) — Habr feed verification**: Perform a live outbound HTTP check against the resolved Habr RSS endpoint directly during `preview`, `attach`, and `replace` (under the same SSRF protections, 24-hour Redis cache, and rate limiting as YouTube), so non-existent hubs/authors/companies/flows are caught immediately.
- **Q2 (`FR-020`) — Guest-mode preview**: Guest entry is **not** offline-only; expose the source preview endpoint for unauthenticated guest sessions so guests get immediate server-backed YouTube `@handle` resolution and live Habr RSS verification before registration, guarded by strict per-IP rate limiting and the same SSRF/size/timeout invariants. *(Requires a narrow amendment to Constitution Principle III, which currently permits only auth and health routes to remain public.)*
- **Q3 (`FR-011`) — Habr locale handling**: Normalize `/en/...` and locale-less Habr URLs to `/ru/...` (live verification on 2026-12-21 showed `/en/rss/articles/?fl=en&hl=en` serves the exact same Russian feed as `/ru/rss/articles/`), keeping existing `habr:articles` for the general feed.
- **Q4 (`SR-006`) — Rate limiting and caching**: Enforce **15 network-triggering checks per minute per authenticated user** (returning `429 Too Many Requests` with `Retry-After`) plus a **24-hour Redis cache** of successful YouTube handle→`UC...` resolutions and verified Habr RSS checks (so `preview → attach` and repeated popular feeds do not consume quota twice). Guest unauthenticated preview requests enforce a dedicated per-IP rate limit (same SSRF/cache guarantees; exact threshold finalized in `plan.md`).
- **Q5 (`FR-005`) — Duplicate subscriptions**: Manual onboarding, Add Source, and Replace Broken Source return **`409 Conflict`** with a clear Russian message ("Вы уже подписаны на этот источник") for active subscriptions (and explicitly indicate/offer to re-enable if the subscription is disabled). During post-registration guest migration, duplicate aliases referring to the same canonical source are **silently deduplicated** without reporting a conflict error.

## Requirements *(mandatory)*

### Functional Requirements

#### Universal Input & Cross-Flow Consistency

- **FR-001**: The system MUST apply one unified set of link parsing, validation, live verification, and canonicalization rules across all source entry points: onboarding, adding a source, replacing a broken source, server-side preview/attach/replace operations, and guest-mode source entry (which calls the server preview endpoint per FR-020, keeping local client parsing aligned for instant UX/fallback).
- **FR-002**: All source input fields MUST accept both full URLs (with or without `http://` / `https://` scheme) and platform shorthands (`@username` for Telegram, `r/<name>` or `/r/<name>` for Reddit), trimming surrounding whitespace and never blocking valid shorthands via native browser URL-only format checks.
- **FR-003**: Every validation, resolution, and conflict error returned to the user across all screens (including onboarding) MUST be specific, actionable, and written in Russian; onboarding MUST display the specific rejection reason instead of replacing validation failures with a generic unsupported-platforms message.
- **FR-004**: On the source preview/confirmation step, once a link's platform has been identified, the interface MUST NOT allow submitting a different platform paired with the parsed canonical URL of the detected platform.
- **FR-005**: Any two URL variants or shorthands that represent the same underlying channel, subreddit, or Habr feed MUST resolve to the same canonical shared source identity so that neither global source records nor user subscriptions are duplicated. For manual onboarding, Add Source, and Replace Broken Source, attaching an already active subscription MUST return `409 Conflict` with the Russian message "Вы уже подписаны на этот источник" (and if the user's existing subscription is disabled, indicate that it already exists and offer to re-enable/reconnect it). During post-registration guest migration, duplicate aliases MUST be silently deduplicated without error.
- **FR-006**: When a user subscribes to a source without specifying a custom name, the system MUST provide a clean, human-readable default display name appropriate to the platform and feed type (e.g., `@username` for Telegram, `r/<name>` for Reddit, feed-specific label for Habr, channel title or `@handle` fallback for YouTube).

#### Telegram Link Rules

- **FR-007**: For Telegram, the system MUST accept public channels entered as bare `@username` (bare `@...` without a domain always resolves to Telegram, never YouTube) or as links on `t.me`, `www.t.me`, `telegram.me`, and `www.telegram.me` in the forms `/<username>`, `/s/<username>`, `/<username>/<post_id>`, and `/s/<username>/<post_id>` (ignoring trailing slashes, query parameters, and fragments), where `<username>` begins with a Latin letter and has 5–32 characters `[A-Za-z0-9_]`. All such inputs MUST canonicalize to `https://t.me/<username_lower>`.
- **FR-008**: For Telegram, the system MUST reject invite links (`/+<hash>`, `/joinchat/<hash>`), reserved service paths (`/addstickers/...`, `/share/...`, `/proxy`, `/iv`, `/boost/...`), invalid usernames, and bare words without `@` in universal auto-detect inputs, returning a clear Russian explanation.
- **FR-009**: For existing private numeric Telegram channel references (`t.me/c/<digits>`, `t.me/c/<digits>/<post_id>`, and marked numeric IDs `-100<digits>`), the system MUST behave consistently across preview, attach, replace, and guest mode (stripping any trailing `/<post_id>` to the channel identity and deduplicating by the same canonical representation).

#### Habr Multi-Feed Rules

- **FR-010**: For Habr (`habr.com`, `www.habr.com`, `m.habr.com`), the system MUST support all five feed varieties as separate shared sources, each with its own distinct canonical feed identity and RSS endpoint:
  - **General articles feed**: root/all/articles/feed/RSS general URLs → canonical RSS `https://habr.com/ru/rss/articles/` (preserving the existing shared general feed identity for backwards compatibility).
  - **Hub**: `/hubs/<slug>/...`, legacy `/hub/<slug>/...`, and corresponding RSS URLs (stripping sort/filter tails such as `/top/`, `/top/daily/`, `/articles/`) → canonical RSS `https://habr.com/ru/rss/hubs/<slug>/articles/`.
  - **Author**: `/users/<login>/...` (including `/publications/`, `/publications/articles/`, `/publications/all/`, `/articles/`, and RSS variants) → canonical RSS `https://habr.com/ru/rss/users/<login>/publications/articles/` (explicitly normalizing away `/publications/all/`).
  - **Company / corporate blog**: `/companies/<slug>/...`, legacy `/company/<slug>/...` (including `/blog/`, `/profile/`, `/articles/`, individual company article links `/companies/<slug>/articles/<id>/`, and RSS variants) → canonical RSS `https://habr.com/ru/rss/companies/<slug>/articles/`.
  - **Flow**: `/flows/<slug>/...` (including `/articles/`, `/top/`, and RSS variants) → canonical RSS `https://habr.com/ru/rss/flows/<slug>/articles/`.
- **FR-011**: For Habr, the system MUST normalize `/en/...` and locale-less URLs to `/ru/...` across all five feed varieties, preserving the existing shared general feed key `habr:articles` for `https://habr.com/ru/rss/articles/`.
- **FR-012**: For Habr, during `preview`, `attach`, and `replace`, the system MUST perform a live outbound HTTP verification against the resolved Habr RSS endpoint under the same SSRF protections, bounded timeout/body size, 24-hour Redis cache, and rate-limiting rules as YouTube (`SR-001`–`SR-007`), verifying it returns a valid RSS/XML response (`200` with RSS content, not HTML) and returning a clear Russian error when the feed does not exist or cannot be verified right now.
- **FR-013**: For Habr, the system MUST reject standalone article URLs without a company scope (`/articles/<id>/`, `/post/<id>/`), Habr news URLs (`/news/`, `/news/<id>/`, `/rss/news/` — since Habr has no dedicated news RSS feed), search, sandbox, and settings pages with a clear Russian explanation listing supported Habr link types.
- **FR-014**: Background synchronization for Habr sources MUST fetch publications from each source's specific resolved RSS feed URL (general feed, hub, author, company, or flow), rather than restricting sync to the general articles feed.

#### Reddit Link Rules

- **FR-015**: For Reddit (`reddit.com`, `www.reddit.com`, `old.reddit.com`, `new.reddit.com`, `m.reddit.com`, `sh.reddit.com`, `np.reddit.com`, plus shorthand `r/<name>` and `/r/<name>`), the system MUST accept subreddit links, strip trailing sort/section tails (`/hot`, `/new`, `/top`, `/rising`, `/best`, `/controversial`, `/about`, `/wiki/...`), query parameters, and fragments, and extract the parent subreddit `r/<name>` from post/thread URLs (`/r/<name>/comments/<id>/...`) and mobile share URLs (`/r/<name>/s/<share_id>`). All valid inputs with subreddit name matching 1–21 characters `[A-Za-z0-9_]` MUST canonicalize to `https://www.reddit.com/r/<name_lower>/` with case-insensitive shared identity.
- **FR-016**: For Reddit, the system MUST reject individual threads as standalone sources (extracting the subreddit instead), and MUST reject user profiles (`/u/<name>`, `/user/<name>`), multireddits, homepage, search pages, and opaque `redd.it/<id>` short links with a clear Russian error.

#### YouTube Channel Link & Resolution Rules

- **FR-017**: For YouTube (`youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com`), the system MUST accept ONLY channel links: `/channel/UC...` (exact 24-character `UC` channel ID), `/feeds/videos.xml?channel_id=UC...`, `/@<handle>`, `/c/<name>`, and `/user/<name>`, stripping supported channel tab suffixes (`/videos`, `/shorts`, `/streams`, `/live`, `/playlists`, `/community`, `/posts`, `/podcasts`, `/releases`, `/courses`, `/store`, `/about`, `/featured`, `/search`), query parameters (except `channel_id` on RSS), and fragments.
- **FR-018**: For YouTube, the system MUST reject video, Shorts, live watch, embed, clip, short-domain (`youtu.be/...`), playlist (`/playlist`, non-channel `?list=...`), search (`/results`, `?search_query=...`), feed/hashtag, and homepage URLs before any outbound request, returning a clear Russian error explaining that only YouTube channel links are supported.
- **FR-019**: For authenticated preview, attachment, and source replacement, when the user provides a YouTube `@handle`, `/c/<name>`, or `/user/<name>` link, the system MUST resolve it immediately to its canonical 24-character `UC...` channel ID, normalize the canonical URL to `https://www.youtube.com/channel/UC...`, and prefill the channel's display title when extractable (falling back to `@handle` or the channel ID). Direct `/channel/UC...` and official RSS links MUST extract the `UC...` ID locally without an outbound resolution call.
- **FR-020**: In guest mode (unauthenticated user), the source preview endpoint MUST be accessible without authentication (guest entry is not offline-only) so guests receive immediate server-backed YouTube `@handle`/`/c/`/`/user/` resolution and live Habr RSS verification before registration. Unauthenticated preview calls MUST NOT leak internal state, MUST reuse the same SSRF protections and 24-hour Redis cache, and MUST enforce strict per-IP rate limiting (with `429` + `Retry-After`).
- **FR-021**: During guest-to-account migration after registration, every valid guest source MUST migrate cleanly through the unified server rules, silently deduplicating any aliases that resolve to the same canonical source already attached to the account. If an individual guest source fails resolution or upstream verification, migration MUST continue for all other guest sources and report the failed source(s) to the user in Russian without discarding valid ones.

### Security & Abuse-Prevention Requirements

- **SR-001 (Strict Outbound Host & Scheme Allowlist)**: Server-side outbound source checks MUST only issue requests over `https://` on the standard HTTPS port (443) to exact platform allowlists:
  - YouTube resolution: `youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com`.
  - Habr RSS verification: `habr.com`, `www.habr.com`, `m.habr.com`.
  Any input containing embedded URL credentials (`user:pass@host`), non-standard ports, non-HTTPS schemes, or any other domain/subdomain MUST be rejected before any outbound request.
- **SR-002 (Redirect Chain Validation)**: Outbound resolution and verification MUST NOT follow redirects blindly; they MUST follow redirects manually with a strict cap of at most 5 redirects and MUST re-apply full scheme, platform host allowlist, port, and IP validation on every redirect hop. Any redirect outside the allowlist or exceeding the hop limit MUST fail closed with a safe Russian error.
- **SR-003 (DNS & Non-Public IP Blocking)**: Before opening any outbound connection (for both the initial request and every redirect hop), the resolver/verifier MUST resolve the hostname and block any target resolving to non-public IP ranges — including loopback (`127.0.0.0/8`, `::1`), private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7`), link-local / cloud metadata (`169.254.0.0/16`, `fe80::/10`), multicast, unspecified (`0.0.0.0/8`, `::`), reserved ranges, and IPv4-mapped IPv6 equivalents — and MUST connect only to validated public IP addresses to mitigate DNS rebinding.
- **SR-004 (Proxy Isolation)**: The outbound resolver/verifier MUST NOT implicitly inherit environment proxy settings unless an explicit proxy is intentionally configured for it.
- **SR-005 (Bounded Time & Memory)**: Every outbound YouTube resolution or Habr RSS check MUST enforce a strict total wall-clock deadline (maximum 10 seconds across all hops) and a strict response body size cap (maximum 2 MB, streaming reads aborted early once the channel ID / RSS validity is confirmed or the cap is exceeded).
- **SR-006 (Rate Limiting & Result Caching on Network-Triggering Checks)**:
  - Authenticated endpoints triggering outbound YouTube resolution or Habr RSS verification (`preview`, `attach`, `replace`) MUST enforce a per-user quota of **15 uncached network checks per minute** (returning `429 Too Many Requests` with `Retry-After` and a clear Russian message when exceeded).
  - Unauthenticated (guest) calls to `preview` MUST enforce a dedicated strict per-IP rate limit (returning `429` + `Retry-After` when exceeded; exact IP threshold and trusted-proxy handling finalized in `plan.md`).
  - Successful YouTube `@handle`/`/c/`/`/user/` → `UC...` mappings and successful Habr RSS checks MUST be cached in Redis for **24 hours**, so `preview → attach` sequences and repeated popular sources do not consume quota or re-hit upstream.
- **SR-007 (Error Hygiene)**: Failed outbound lookups (DNS failure, blocked IP/redirect, timeout, rate limit, upstream 4xx/5xx, invalid HTML/RSS payload, missing channel ID) MUST NEVER expose internal hostnames, IP addresses, proxy details, stack traces, or raw upstream payloads in user-facing error responses.

### Key Entities

- **Canonical Source Identity**: The normalized representation of a public content stream shared across all users, consisting of platform (`telegram`, `habr`, `reddit`, `youtube`), unique canonical external identifier (distinct per Habr feed kind/slug, case-insensitive subreddit name for Reddit, 24-character `UC...` channel ID for YouTube, or channel identifier for Telegram), canonical URL, and feed endpoint used for background collection.
- **Source Preview Result**: The transient outcome of validating and normalizing a user-supplied link or shorthand before saving, carrying the detected platform, canonical URL, canonical external identifier, suggested display name, and whether a matching shared source already exists.
- **User Source Subscription**: A user's personal link to a shared source, storing optional custom display name and enabled status while referencing the deduplicated global source.
- **Guest Source Entry**: A locally stored pre-registration source record created during guest onboarding or guest Sources management, conforming to the same platform and canonicalization contract so it migrates cleanly upon account creation.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of documented valid public link variants across all four platforms (Telegram `@username`/channel/post links, all 5 Habr feed varieties, Reddit shorthand/subreddit/post/share links, and YouTube channel `@handle`/`/c/`/`/user/`/`UC...`/RSS links) are accepted and normalized to the expected canonical source identity across onboarding, Add Source, and Replace Broken Source.
- **SC-002**: 100% of documented invalid or disallowed inputs (YouTube videos/Shorts/playlists/homepage/`youtu.be`, Telegram invite links, Habr standalone articles/news, Reddit user profiles/`redd.it`, and unsupported domains) are rejected with a specific, non-generic Russian message across every entry screen, including onboarding.
- **SC-003**: 100% of SSRF security boundary tests (disallowed hosts, non-HTTPS schemes, embedded credentials, non-standard ports, redirects to disallowed hosts or private/loopback/link-local IPs, oversized bodies > 2 MB, and slow/stalled responses > 10 s) fail closed without connecting to any disallowed destination or leaking internal details.
- **SC-004**: Pasting any two equivalent link formats for the same source produces zero duplicate global source records and zero duplicate user subscriptions across all four platforms.
- **SC-005**: 100% of Habr hub, author, company, flow, and general sources fetch articles exclusively from their own respective RSS feed during synchronization (zero cross-feed collapse into the general articles feed).
- **SC-006**: 100% of valid sources added in guest mode across all four platforms migrate cleanly to a newly registered account without format-mismatch rejections.
- **SC-007**: Local/purely syntactic link validation (Telegram, Reddit, direct YouTube `UC...` links) gives instant feedback (under 200 ms); uncached server-side YouTube handle resolution and live Habr RSS verification complete or return a clear timeout error within 10 seconds; and cached repeat checks (`preview → attach` or Redis-cached sources) complete under 200 ms without triggering another upstream call.

## Scope Boundaries & Out of Scope

- **In Scope**: Universal URL and shorthand parsing, canonicalization, deduplication (`409` for manual duplicates, silent dedup during guest migration), preview/attach/replace consistency, Habr multi-feed support (all 5 varieties normalized to `/ru/`, live RSS check on preview/attach/replace, and dedicated sync), Reddit subreddit extraction from posts/shares, immediate SSRF-hardened YouTube channel resolution (channels only), Telegram `@username` and post-link channel extraction, unified Russian error messages across all entry flows, 24-hour Redis caching + rate limiting (15/min per user, strict per-IP for guest preview), and guest preview access + migration.
- **Out of Scope**:
  - Adding new platforms beyond Telegram, Habr, Reddit, and YouTube (no generic RSS/Atom feeds or arbitrary websites).
  - Treating individual Reddit threads, Telegram posts, Habr articles, or YouTube videos/playlists as standalone tracked sources.
  - Joining or resolving private Telegram invite links (`+...`, `joinchat/...`).
  - Outbound resolution for opaque `redd.it/<id>` short links or `youtu.be/<id>` links.
  - Pre-populated curated source catalogs or recommendation presets.

## Assumptions

- **Constitution Principle III exception (ratified in v1.3.0)**: Guest-mode server-backed preview (`POST /api/sources/preview`) is explicitly permitted as a narrow exception in Constitution Principle III (`v1.3.0`), guarded by mandatory strict per-IP rate limiting, Redis caching, SSRF protections (`SR-001`–`SR-007`), and zero exposure of `existing_source_id` or user/internal data to unauthenticated callers.
- Existing `habr:articles` shared source rows in production databases remain valid and continue mapping to the Habr general articles feed without breaking current user subscriptions.
- Habr RSS endpoints (`?limit=N`, `?with_hubs=true&with_tags=true`) remain publicly readable without authentication, and `/ru/rss/users/<login>/publications/articles/` (rather than `/publications/all/`) is the authoritative author RSS endpoint per live verification on 2026-12-21.
- YouTube public channel pages (`/@handle`, `/c/<name>`, `/user/<name>`) expose the canonical `UC...` channel identifier in HTML metadata or canonical URLs for publicly accessible channels.
- Input field placeholders and helper copy across onboarding and Add/Replace Source screens will be updated to reflect the broadened formats (including Telegram `@username` and direct links to channels, hubs, authors, and subreddits).
