# Phase 1 Data Model: Universal Source Links & Multi-Feed Support

**Feature**: `007-universal-source-links` | **Date**: 2026-12-21

---

## 1. Database Schema Compatibility (No Alembic Migration Required)

Existing PostgreSQL tables (`sources`, `user_sources`, `feed_items`) satisfy all requirements of `007-universal-source-links` without schema changes:

| Table | Relevant Columns & Constraints | Compatibility with `007-universal-source-links` |
|---|---|---|
| `sources` | `type` (`source_type` enum: `telegram`, `habr`, `reddit`, `youtube`, ...), `name VARCHAR(255)`, `canonical_url TEXT`, `external_id VARCHAR(512)` | All 4 platforms already exist in `source_type`. Max Habr `external_id` length is 141 chars (`<= 512`). |
| `sources` constraints | `ck_sources_youtube_habr_external_id_required`: `type NOT IN ('youtube', 'habr') OR external_id IS NOT NULL` | Satisfied: every Habr feed variety produces a non-null `external_id` (`habr:...`); every YouTube channel produces a 24-char `UC...` `external_id`. |
| `sources` unique indexes | `uq_sources_habr_external_id (external_id) WHERE type = 'habr'`; `uq_sources_youtube_external_id (external_id) WHERE type = 'youtube'`; `uq_sources_reddit_external_id (external_id) WHERE type = 'reddit'`; `uq_sources_telegram_external_id (type, external_id) WHERE type = 'telegram'` | Supports distinct shared Habr rows per feed variety (`habr:articles`, `habr:hub:<slug>`, `habr:user:<login>`, `habr:company:<slug>`, `habr:flow:<slug>`) while preserving legacy `habr:articles` rows untouched. |
| `user_sources` | `UNIQUE (user_id, source_id)`, `enabled BOOLEAN NOT NULL DEFAULT true`, `display_name VARCHAR(255) NULL` | Supports per-user deduplication, disabled-link detection (`enabled=false`), one-click re-enable (`PATCH {enabled: true}`), and custom display names. |
| `feed_items` | `UniqueConstraint("source_id", "external_id", name="uq_feed_items_source_external")` | Uniqueness is scoped by `source_id`, so overlapping articles across Habr feeds (e.g. `habr:articles` and `habr:hub:python`) persist independently without constraint collision. |

---

## 2. Canonical Source Identity Rules (All 4 Platforms)

### Common Pre-Parse Validation (Server & Client)
- Trim leading/trailing whitespace.
- Reject empty string, length `> 4096`, ASCII control characters (`\x00`–`\x1f`, `\x7f`), backslashes (`\`) in URL authority/path, embedded URL credentials (`user:pass@host`), non-standard ports (only implicit or `:443` for `https`, `:80` for `http` user input before upgrading to `https`), and non-HTTP(S) schemes (`javascript:`, `file:`, `ftp:`, `data:`, etc.).
- Inputs without a scheme that match a supported host or shorthand are accepted without requiring manual `https://` entry.
- All outbound server fetches strictly use `https://` on port `443`.

### 2.1 Telegram (`platform = "telegram"`)

- **Allowed hosts**: `t.me`, `www.t.me`, `telegram.me`, `www.telegram.me` (case-insensitive).
- **Username rule**: `^[A-Za-z][A-Za-z0-9_]{4,31}$` (5–32 chars, starts with Latin letter).
- **Reserved service segments (always rejected as channel username)**: `addemoji`, `addlist`, `addstickers`, `addtheme`, `bg`, `boost`, `c`, `contact`, `giftcode`, `invoice`, `iv`, `joinchat`, `login`, `nft`, `proxy`, `s`, `setlanguage`, `share`, `socks`.
- **Accepted inputs**:
  1. Bare `@<username>` (bare `@...` without domain always resolves to Telegram, never YouTube) → `canonical_url = "https://t.me/<username_lower>"`, `default_name = "@<username_lower>"`, `preview_external_id = "<username_lower>"`, DB `Source.external_id = None` (populated later on first Telethon sync; lookup key in `sources` is `(type='telegram', canonical_url)`).
  2. `<host>/<username>`, `<host>/s/<username>`, `<host>/<username>/<post_id>`, `<host>/s/<username>/<post_id>` (where `<post_id>` matches `^[0-9]+$`; query params `?single`, `?comment=...` and `#fragment` stripped) → same canonical identity as (1).
  3. Bare marked numeric ID `-100<digits>` (`^-100[0-9]+$` with `int(val) < -1_000_000_000_000`) or `<host>/c/<digits>` or `<host>/c/<digits>/<post_id>` (`<digits>` positive integer, optional numeric `<post_id>`) → `marked_id = -(1_000_000_000_000 + int(digits))` → `canonical_url = str(marked_id)` (e.g. `"-1001234567890"`), `default_name = str(marked_id)`, `preview_external_id = str(marked_id)`, DB `Source.external_id = None`.
- **Rejected inputs**:
  - Invite links: `/+<hash>`, `/joinchat/<hash>` (both URL and bare `+...` / `joinchat/...`).
  - Reserved service paths (`/addstickers/...`, `/share/...`, `/proxy`, `/iv`, `/boost/...`, etc.).
  - Non-numeric trailing segment (e.g., `t.me/channel/extra`) or extra path depth (`> 2` segments after stripping `/s/`).
  - Bare words without `@` (e.g. `durov`) in universal user-facing inputs (`preview`, `attach`, `replace`, frontend). *(Internal `normalize_channel_source(..., allow_bare_username=True)` retains compatibility for non-HTTP connector callers/tests; user-facing flows pass `allow_bare_username=False`.)*
  - Usernames `< 5` or `> 32` chars or starting with digit/underscore.
- **Outbound network check**: None (local syntactic validation only, `< 200 ms`).

### 2.2 Habr (`platform = "habr"`) — 5 Feed Varieties

- **Allowed hosts**: `habr.com`, `www.habr.com`, `m.habr.com` (case-insensitive).
- **Locale normalization (`FR-011`)**: Strip optional leading path segment `ru` or `en` (case-insensitive); strip query params (`?fl=en&hl=en`, `?utm_*`, etc.) and `#fragment`; always canonicalize RSS URL to `https://habr.com/ru/...`.
- **Slug / login rule**: `^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$` (length 1–128, must not contain `..`, must not be `.` or `..`), lowercased into `<slug>` / `<login>`.
- **Feed kinds**:

| Feed Kind | `external_id` | `canonical_url` (RSS endpoint) | Default Fallback Name | Accepted Normalized Paths (after stripping optional `ru`/`en`) |
|---|---|---|---|---|
| General articles | `habr:articles` | `https://habr.com/ru/rss/articles/` | `Habr` | `[]`, `["articles"]`, `["articles", "top", ...]`, `["all"]`, `["all", "top", ...]`, `["feed"]`, `["rss"]`, `["rss", "all"]`, `["rss", "best"]`, `["rss", "articles"]`, `["rss", "articles", "all"]`, `["rss", "articles", "top", ...]` |
| Hub | `habr:hub:<slug>` | `https://habr.com/ru/rss/hubs/<slug>/articles/` | `Habr · Хаб <slug>` | `["hubs", "<slug>"]`, `["hubs", "<slug>", "articles"\|"top"\|"all"\|"best", ...]`, legacy `["hub", "<slug>", ...]`, `["rss", "hubs"\|"hub", "<slug>", ...]` |
| Author | `habr:user:<login>` | `https://habr.com/ru/rss/users/<login>/publications/articles/` | `Habr · @<login>` | `["users", "<login>"]`, `["users", "<login>", "publications"]`, `["users", "<login>", "publications", "articles"\|"all"]`, `["users", "<login>", "articles"\|"posts"]`, `["rss", "users", "<login>", ...]` (always normalizing away `/publications/all/`) |
| Company / blog | `habr:company:<slug>` | `https://habr.com/ru/rss/companies/<slug>/articles/` | `Habr · <slug>` | `["companies", "<slug>"]`, `["companies", "<slug>", "profile"\|"blog"]`, `["companies", "<slug>", "articles"]`, `["companies", "<slug>", "articles", "<digits>"\|"top", ...]`, legacy `["company", "<slug>", ...]` (incl. `/blog/`, `/blog/<digits>/`, `/profile/`), `["rss", "companies"\|"company", "<slug>", ...]` |
| Flow | `habr:flow:<slug>` | `https://habr.com/ru/rss/flows/<slug>/articles/` | `Habr · Поток <slug>` | `["flows", "<slug>"]`, `["flows", "<slug>", "articles"\|"top"\|"all"\|"best", ...]`, `["rss", "flows", "<slug>", ...]` |

- **Default name resolution**:
  - For `habr:articles`: always `"Habr"`.
  - For `hub`, `user`, `company`, `flow`: clean RSS `<channel><title>` extracted during live verification (trimmed, stripped of leading `"Хабр / "` if present, truncated to 255 chars) when available, otherwise the deterministic fallback label above.
- **Explicitly rejected Habr paths (`FR-013`)**:
  - Standalone articles without company scope: `/articles/<digits>/...`, `/post/<digits>/...`.
  - News anywhere: `/news/...`, `/rss/news/...`, `/companies/<slug>/news/...`, `/hubs/<slug>/news/...`, `/flows/<slug>/news/...`.
  - Author non-publication tabs: `/users/<login>/comments/...`, `/users/<login>/bookmarks/...`, `/users/<login>/favorites/...`, `/users/<login>/followers/...`, `/users/<login>/following/...`.
  - Company non-blog tabs: `/companies/<slug>/vacancies/...`, `/companies/<slug>/workers/...`, `/companies/<slug>/fans/...`.
  - Hub/flow non-article sub-tabs: `/hubs/<slug>/authors/...`, `/hubs/<slug>/companies/...`, `/flows/<slug>/hubs/...`, `/flows/<slug>/authors/...`, `/flows/<slug>/companies/...`.
  - Directory roots without target slug (`/hubs/`, `/users/`, `/companies/`, `/flows/`), `/search/...`, `/sandbox/...`, `/settings/...`, `/auth/...`.
- **Outbound network check (`FR-012`)**: Live SSRF-hardened GET against `canonical_url`, cached in Redis for 24h (`upivo:src:habr:v1:<external_id>`). Validates HTTP `200`, non-HTML `Content-Type`, and safe XML parse (`<rss><channel>...</channel></rss>`).

### 2.3 Reddit (`platform = "reddit"`)

- **Allowed hosts**: `reddit.com`, `www.reddit.com`, `old.reddit.com`, `new.reddit.com`, `m.reddit.com`, `sh.reddit.com`, `np.reddit.com` (case-insensitive).
- **Subreddit name rule**: `^[A-Za-z0-9_]{1,21}$`.
- **Accepted inputs**:
  - Shorthand: `r/<name>`, `/r/<name>` (with optional trailing `/`).
  - URLs: `<host>/r/<name>` optionally followed by:
    - sort/section tail: `/hot`, `/new`, `/top`, `/rising`, `/best`, `/controversial`, `/about` (exact 3 segments), or `/wiki/...` (`>= 3` segments);
    - post/thread path: `/comments/<post_id>/...` (`>= 4` segments) → extracts parent subreddit `<name>`;
    - mobile share path: `/s/<share_id>` (exact 4 segments) → extracts parent subreddit `<name>`.
  - Strip all query parameters (`?t=week`, `?utm_source=...`) and `#fragment`.
- **Canonical identity**:
  - `external_id = "<name_lower>"`
  - `canonical_url = "https://www.reddit.com/r/<name_lower>/"`
  - `default_name = "r/<name_lower>"`
- **Rejected inputs (`FR-016`)**: `redd.it/<id>`, `/u/<name>`, `/user/<name>`, multireddits (`/user/<name>/m/<multi>`), homepage `/`, `/search`, invalid subreddit names (`len < 1` or `len > 21` or disallowed chars), unknown `/r/<name>/<unexpected>` tails.
- **Outbound network check**: None (local syntactic validation only, `< 200 ms`).

### 2.4 YouTube (`platform = "youtube"`)

- **Allowed hosts**: `youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com` (case-insensitive).
- **Channel ID rule**: `^UC[\w-]{22}$` (exact 24 characters).
- **Supported channel tab suffixes (stripped if last segment)**: `about`, `community`, `courses`, `featured`, `live`, `playlists`, `podcasts`, `posts`, `releases`, `search`, `shorts`, `store`, `streams`, `videos`.
- **Accepted inputs**:
  1. Direct `/channel/<UC...>` (with optional single channel tab suffix; exact 2 segments after stripping tab; query & fragment stripped) → local extraction, **no outbound network call**.
  2. Official RSS `/feeds/videos.xml?channel_id=<UC...>` on an allowlisted YouTube host (no userinfo, standard port) → local extraction, **no outbound network call**.
  3. Handle `/@<handle>` (with optional single channel tab suffix; exact 1 segment after stripping tab; `<handle>` matches `^[A-Za-z0-9_.-]{3,30}$` or non-empty safe handle segment without whitespace/slashes) → `lookup_url = "https://www.youtube.com/@<handle>"` → **requires immediate SSRF-hardened resolution** (Redis-cached 24h).
  4. Custom/legacy `/c/<name>` or `/user/<name>` (with optional single channel tab suffix; exact 2 segments after stripping tab) → `lookup_url = "https://www.youtube.com/<kind>/<name>"` → **requires immediate SSRF-hardened resolution** (Redis-cached 24h).
- **Canonical identity (after resolution for 3–4, or local for 1–2)**:
  - `external_id = "<UC...>"`
  - `canonical_url = "https://www.youtube.com/channel/<UC...>"`
  - `default_name`: extracted channel title (HTML-unescaped, stripped of `" - YouTube"`, max 255 chars), falling back to `@<handle>` / `<name>` / `<UC...>`.
- **Rejected inputs before any outbound request (`FR-018`)**:
  - `youtu.be/...` (always video/clip short domain).
  - First path segment in `{"watch", "shorts", "live", "embed", "clip", "playlist", "results", "feed", "hashtag", "redirect", "shop"}` (note: `/shorts/<id>` and `/live/<id>` are rejected because `first` is `shorts`/`live`, while `/@handle/shorts` and `/channel/UC.../live` are accepted because `shorts`/`live` is the trailing tab segment!).
  - Homepage (`/`) or `?search_query=...` or `?list=...` on non-channel URLs.
  - Extra unexpected path segments after channel identifier + optional tab.
  - Disallowed hosts, userinfo, non-standard ports, non-HTTP(S) schemes.

---

## 3. Redis Key Model & TTLs

| Purpose | Key Pattern | Value Format | TTL | Failure Fallback |
|---|---|---|---|---|
| YouTube lookup cache | `upivo:src:yt:v1:<kind>:<value_lower>` (`kind` in `handle\|c\|user`) | JSON `{"channel_id": "UC...", "title": "..."}` | `86400s` (24h) | Catch `RedisError`, treat as cache miss |
| Habr RSS verification cache | `upivo:src:habr:v1:<external_id>` | JSON `{"rss_url": "https://habr.com/ru/rss/...", "title": "..."}` | `86400s` (24h) | Catch `RedisError`, treat as cache miss |
| Auth user uncached verification quota | `upivo:rl:src_verify:user:<user_id>` | Integer counter (Lua `INCR` + `EXPIRE`) | `60s` (limit `15`) | Thread-safe bounded in-memory limiter (max 10k keys) |
| Guest IP uncached verification quota | `upivo:rl:src_verify:ip:<client_ip>` | Integer counter (Lua `INCR` + `EXPIRE`) | `60s` (limit `8`) | Thread-safe bounded in-memory limiter (max 10k keys) |
| Guest IP total preview quota | `upivo:rl:src_preview:ip:<client_ip>` | Integer counter (Lua `INCR` + `EXPIRE`) | `60s` (limit `30`) | Thread-safe bounded in-memory limiter (max 10k keys) |

---

## 4. State Transitions

### 4.1 Source Attachment & Replacement (`POST` / `PATCH`)
```text
[User enters raw URL / shorthand]
   │
   ▼
[Local syntactic parse & SSRF pre-check] ──invalid──► 422 (specific Russian reason, 0 outbound calls)
   │ valid
   ▼
[Needs live verification? (Habr RSS or YouTube @handle /c/ /user/)]
   ├── No (Telegram, Reddit, YouTube UC.../RSS) ──► [Resolved Canonical Identity]
   └── Yes ─► [Redis 24h cache hit?]
                 ├── Hit  ──► [Resolved Canonical Identity] (0 quota consumed)
                 └── Miss ──► [Check rate limit (user 15/min or guest IP 8/min)]
                                 ├── Exceeded ──► 429 + Retry-After
                                 └── Allowed  ──► [SSRF-hardened HTTPS fetch (<=10s, <=2MB, <=5 hops)]
                                                     ├── 404/410/invalid RSS/no UC id ──► 422
                                                     ├── timeout/5xx/blocked redirect ──► 503
                                                     └── OK ──► [Write 24h Redis cache] ──► [Resolved Identity]
   │
   ▼ (outside HTTP I/O — short DB transaction)
[Lookup shared Source by (type, external_id) or (type, canonical_url)]
   ├── Not found ─► INSERT Source (savepoint race-safe)
   └── Found     ─► Reuse existing shared Source
   │
   ▼
[Check UserSource(user_id, target_source.id)]
   ├── Exists & enabled=True  ──► 409 {code: "source_already_subscribed", existing_source_id, existing_enabled: true}
   ├── Exists & enabled=False ──► 409 {code: "source_already_exists_disabled", existing_source_id, existing_enabled: false}
   │                              └── UI offers "Включить источник" ──► PATCH {enabled: true} ──► 200 Active
   └── Not exists ──► INSERT UserSource (POST: 201) or relink UserSource.source_id (PATCH: 200)
```

### 4.2 Guest Preview & Post-Registration Migration
```text
[Guest enters URL in Onboarding / AddSourceSheet]
   │
   ▼
[Local pre-check (parseLocalSourceUrl)] ──obvious invalid──► instant Russian error (<5ms, 0 network)
   │ syntactically valid
   ▼
[POST /api/sources/preview (no cookie)] ──► guest IP rate limits (30/min total, 8/min uncached)
   │ 200 {platform, canonical_url, external_id, name, existing_source_id: null}
   ▼
[Deduplicate against localStorage guest.sources by canonical identity]
   ├── Exists & enabled=True  ──► show "Вы уже подписаны на этот источник"
   ├── Exists & enabled=False ──► offer "Включить источник" (updateGuestSourceLink enabled=true)
   └── New ──► store canonical {type, url: canonical_url, name} in localStorage
   │
   ▼ (on signup — migrateGuestDataToAccount)
[For each guest source sequentially: POST /api/users/{user_id}/sources]
   ├── 201 Created ──► migratedSources++
   ├── 409 Conflict (active or disabled) ──► silently deduplicated (dropped from remainingSources)
   ├── AbortError ──► persist remaining unmigrated items, rethrow
   └── 422 / 429 / 503 / 500 / network ──► keep in remainingSources, append {name, url, reason, status}
                                           to failedSourceDetails, CONTINUE loop for remaining sources
```
