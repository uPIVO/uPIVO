import type { SupportedPlatform } from '@/types/api';

export interface ParsedLocalSource {
  platform: SupportedPlatform;
  canonicalUrl: string;
  externalId: string;
  name: string;
  needsServerResolution?: boolean;
}

export type ParseLocalSourceResult =
  | { ok: true; value: ParsedLocalSource }
  | { ok: false; error: string };

export const SOURCE_ERROR_MESSAGES = {
  EMPTY: 'Укажите ссылку на источник.',
  INVALID_FORMAT:
    'Некорректный формат ссылки. Укажите публичную ссылку Telegram, Habr, Reddit или YouTube.',
  UNSUPPORTED_DOMAIN:
    'Неподдерживаемая ссылка. Поддерживаются только Telegram, Habr, Reddit и YouTube.',
  BARE_TELEGRAM_WORD:
    'Чтобы добавить Telegram-канал по имени, укажите его через @ (например, @durov) или ссылку https://t.me/durov.',
  TELEGRAM_INVITE:
    'Пригласительные ссылки Telegram не поддерживаются. Укажите публичный канал вида @username или https://t.me/username.',
  TELEGRAM_INVALID:
    'Некорректная ссылка на канал Telegram. Укажите публичный канал вида @username или https://t.me/username (5–32 символа, начинается с латинской буквы).',
  HABR_ARTICLE:
    'Отдельные статьи Habr нельзя отслеживать как источник. Укажите общую ленту, хаб (/hubs/...), автора (/users/...), блог компании (/companies/...) или поток (/flows/...).',
  HABR_NEWS:
    'Лента новостей Habr не поддерживается. Укажите общую ленту статей, хаб, автора, блог компании или поток.',
  HABR_UNSUPPORTED_PATH:
    'Эта страница Habr не поддерживается как лента. Поддерживаются общая лента, хабы, авторы, блоги компаний и потоки.',
  REDDIT_SHORT_LINK:
    'Короткие ссылки redd.it не содержат названия сабреддита. Откройте пост и скопируйте ссылку вида https://www.reddit.com/r/name/.',
  REDDIT_INVALID:
    'Некорректная ссылка Reddit. Укажите сабреддит вида r/name или ссылку https://www.reddit.com/r/name/.',
  YOUTUBE_INVALID:
    'Для YouTube поддерживаются только ссылки на каналы (например, youtube.com/@handle или youtube.com/channel/UC...).',
} as const;

const MAX_INPUT_LENGTH = 4096;
const EXPLICIT_SCHEME_RE = /^[a-zA-Z][a-zA-Z0-9+.-]*:/;
const HTTP_SCHEME_RE = /^https?:\/\//i;
const DIGITS_RE = /^[0-9]+$/;
const POSITIVE_INT_RE = /^[1-9][0-9]*$/;
const MARKED_TG_ID_RE = /^-100[0-9]+$/;
const TG_USERNAME_RE = /^[A-Za-z][A-Za-z0-9_]{4,31}$/;
const HABR_SLUG_RE = /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$/;
const REDDIT_NAME_RE = /^[A-Za-z0-9_]{1,21}$/;
const YT_CHANNEL_ID_RE = /^UC[\w-]{22}$/;
const HABR_FEED_TAILS = new Set(['articles', 'top', 'all', 'best']);

const TELEGRAM_HOSTS = new Set([
  't.me',
  'www.t.me',
  'telegram.me',
  'www.telegram.me',
]);

const TELEGRAM_RESERVED_SEGMENTS = new Set([
  'addemoji',
  'addlist',
  'addstickers',
  'addtheme',
  'bg',
  'boost',
  'c',
  'contact',
  'giftcode',
  'invoice',
  'iv',
  'joinchat',
  'login',
  'nft',
  'proxy',
  's',
  'setlanguage',
  'share',
  'socks',
]);

const HABR_HOSTS = new Set(['habr.com', 'www.habr.com', 'm.habr.com']);

const REDDIT_HOSTS = new Set([
  'reddit.com',
  'www.reddit.com',
  'old.reddit.com',
  'new.reddit.com',
  'm.reddit.com',
  'sh.reddit.com',
  'np.reddit.com',
]);

const REDDIT_SORT_TAILS = new Set([
  'hot',
  'new',
  'top',
  'rising',
  'best',
  'controversial',
  'about',
]);

const YOUTUBE_HOSTS = new Set([
  'youtube.com',
  'www.youtube.com',
  'm.youtube.com',
  'music.youtube.com',
]);

const YOUTUBE_CHANNEL_TABS = new Set([
  'about',
  'community',
  'courses',
  'featured',
  'live',
  'playlists',
  'podcasts',
  'posts',
  'releases',
  'search',
  'shorts',
  'store',
  'streams',
  'videos',
]);

const YOUTUBE_REJECTED_FIRST_SEGMENTS = new Set([
  'watch',
  'shorts',
  'live',
  'embed',
  'clip',
  'playlist',
  'results',
  'feed',
  'hashtag',
  'redirect',
  'shop',
]);

const TG_CHANNEL_ID_OFFSET = 1_000_000_000_000n;

function hasControlChars(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code <= 0x1f || code === 0x7f) {
      return true;
    }
  }
  return false;
}

function isValidHabrSlug(raw: string): boolean {
  return HABR_SLUG_RE.test(raw) && !raw.includes('..');
}

function normalizeInputUrl(raw: string): URL | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }

  let hasExplicitHttp = false;
  const schemeMatch = EXPLICIT_SCHEME_RE.exec(trimmed);
  if (schemeMatch) {
    if (HTTP_SCHEME_RE.test(trimmed)) {
      hasExplicitHttp = true;
    } else {
      // Allow host:port/... without scheme (e.g. habr.com:443/ru/articles/),
      // while still rejecting schemes like javascript:, file:, ftp:, data:.
      const rest = trimmed.slice(schemeMatch[0].length);
      if (!/^\d+(?:[/?#]|$)/.test(rest)) {
        return null;
      }
    }
  }

  const withProtocol = hasExplicitHttp ? trimmed : `https://${trimmed}`;
  const isHttp = /^http:\/\//i.test(withProtocol);
  const afterScheme = withProtocol.replace(/^https?:\/\//i, '');
  const authority = afterScheme.split(/[/?#]/, 1)[0] ?? '';

  if (!authority || authority.includes('@')) {
    return null;
  }

  if (authority.includes(':')) {
    const colonIdx = authority.lastIndexOf(':');
    const portPart = authority.slice(colonIdx + 1);
    const allowedPort = isHttp ? '80' : '443';
    if (portPart !== allowedPort || authority.indexOf(':') !== colonIdx) {
      return null;
    }
  }

  try {
    const parsed = new URL(withProtocol);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return null;
    }
    if (parsed.username || parsed.password) {
      return null;
    }
    if (parsed.port) {
      const allowedPort = parsed.protocol === 'http:' ? '80' : '443';
      if (parsed.port !== allowedPort) {
        return null;
      }
    }
    if (!parsed.hostname.includes('.') || /\s/.test(parsed.hostname)) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function parseTelegramSegments(segments: string[]): ParseLocalSourceResult {
  if (segments.length === 0) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
  }

  const first = segments[0];
  const firstLower = first.toLowerCase();

  if (first.startsWith('+') || firstLower === 'joinchat') {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVITE };
  }

  if (firstLower === 'c') {
    if (segments.length !== 2 && segments.length !== 3) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
    }
    const digits = segments[1];
    if (!POSITIVE_INT_RE.test(digits)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
    }
    if (segments.length === 3 && !DIGITS_RE.test(segments[2])) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
    }
    const markedId = `-${(TG_CHANNEL_ID_OFFSET + BigInt(digits)).toString()}`;
    return {
      ok: true,
      value: {
        platform: 'telegram',
        canonicalUrl: markedId,
        externalId: markedId,
        name: markedId,
        needsServerResolution: false,
      },
    };
  }

  let handle: string;
  if (firstLower === 's') {
    if (segments.length !== 2 && segments.length !== 3) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
    }
    handle = segments[1];
    if (segments.length === 3 && !DIGITS_RE.test(segments[2])) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
    }
  } else {
    if (segments.length !== 1 && segments.length !== 2) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
    }
    handle = first;
    if (segments.length === 2 && !DIGITS_RE.test(segments[1])) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
    }
  }

  const lower = handle.toLowerCase();
  if (TELEGRAM_RESERVED_SEGMENTS.has(lower) || !TG_USERNAME_RE.test(handle)) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
  }

  return {
    ok: true,
    value: {
      platform: 'telegram',
      canonicalUrl: `https://t.me/${lower}`,
      externalId: lower,
      name: `@${lower}`,
      needsServerResolution: false,
    },
  };
}

function parseHabrSegments(rawSegments: string[]): ParseLocalSourceResult {
  let segs = rawSegments;
  if (segs.length > 0) {
    const lead = segs[0].toLowerCase();
    if (lead === 'ru' || lead === 'en') {
      segs = segs.slice(1);
    }
  }

  const lower = segs.map((s) => s.toLowerCase());
  const seg0 = lower[0];
  const hasRss = seg0 === 'rss';
  const rest = hasRss ? segs.slice(1) : segs;
  const restLower = hasRss ? lower.slice(1) : lower;
  const r0 = restLower[0];
  const r1 = restLower[1];
  const r2 = restLower[2];
  const r3 = restLower[3];

  if (
    r0 === 'news' ||
    (r0 === 'articles' && r1 === 'news') ||
    ((r0 === 'companies' ||
      r0 === 'company' ||
      r0 === 'hubs' ||
      r0 === 'hub' ||
      r0 === 'flows') &&
      r2 === 'news') ||
    (r0 === 'users' &&
      ((restLower.length === 3 && r2 === 'news') ||
        (restLower.length === 4 && (r2 === 'news' || r3 === 'news'))))
  ) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_NEWS };
  }

  if (
    !hasRss &&
    r0 === 'post' &&
    rest[1] &&
    DIGITS_RE.test(rest[1])
  ) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_ARTICLE };
  }
  if (r0 === 'articles' && rest[1] && DIGITS_RE.test(rest[1])) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_ARTICLE };
  }

  // 1. General articles feed
  if (restLower.length === 0) {
    return {
      ok: true,
      value: {
        platform: 'habr',
        canonicalUrl: 'https://habr.com/ru/rss/articles/',
        externalId: 'habr:articles',
        name: 'Habr',
        needsServerResolution: false,
      },
    };
  }

  const kind = restLower[0];

  if (
    (kind === 'articles' &&
      (restLower.length === 1 ||
        restLower[1] === 'top' ||
        restLower[1] === 'all')) ||
    (kind === 'all' &&
      (restLower.length === 1 ||
        restLower[1] === 'top' ||
        restLower[1] === 'all' ||
        restLower[1] === 'best')) ||
    (!hasRss && kind === 'feed' && restLower.length === 1) ||
    (hasRss && kind === 'best' && restLower.length === 1)
  ) {
    return {
      ok: true,
      value: {
        platform: 'habr',
        canonicalUrl: 'https://habr.com/ru/rss/articles/',
        externalId: 'habr:articles',
        name: 'Habr',
        needsServerResolution: false,
      },
    };
  }

  // 2. Hub feed
  if ((kind === 'hubs' || kind === 'hub') && rest.length >= 2) {
    const rawSlug = rest[1];
    if (!isValidHabrSlug(rawSlug)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
    }
    const tail = restLower.slice(2);
    const validTail =
      tail.length === 0 ||
      tail[0] === 'articles' ||
      tail[0] === 'top' ||
      tail[0] === 'all' ||
      tail[0] === 'best';
    if (!validTail) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
    }
    const slug = rawSlug.toLowerCase();
    return {
      ok: true,
      value: {
        platform: 'habr',
        canonicalUrl: `https://habr.com/ru/rss/hubs/${slug}/articles/`,
        externalId: `habr:hub:${slug}`,
        name: `Habr · Хаб ${slug}`,
        needsServerResolution: false,
      },
    };
  }

  // 3. Author feed (strictly /publications/articles/)
  if (kind === 'users' && rest.length >= 2) {
    const rawLogin = rest[1];
    if (!isValidHabrSlug(rawLogin)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
    }
    const tail = restLower.slice(2);
    const validTail =
      tail.length === 0 ||
      (tail.length === 1 &&
        (tail[0] === 'publications' ||
          tail[0] === 'articles' ||
          tail[0] === 'posts')) ||
      (tail.length === 2 &&
        tail[0] === 'publications' &&
        (tail[1] === 'articles' || tail[1] === 'all'));
    if (!validTail) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
    }
    const login = rawLogin.toLowerCase();
    return {
      ok: true,
      value: {
        platform: 'habr',
        canonicalUrl: `https://habr.com/ru/rss/users/${login}/publications/articles/`,
        externalId: `habr:user:${login}`,
        name: `Habr · @${login}`,
        needsServerResolution: false,
      },
    };
  }

  // 4. Company / blog feed
  if ((kind === 'companies' || kind === 'company') && rest.length >= 2) {
    const rawSlug = rest[1];
    if (!isValidHabrSlug(rawSlug)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
    }
    const tail = restLower.slice(2);
    const validTail =
      tail.length === 0 ||
      (tail.length === 1 && tail[0] === 'profile') ||
      (tail[0] === 'blog' &&
        (tail.length === 1 || (tail.length === 2 && DIGITS_RE.test(tail[1])))) ||
      (tail[0] === 'articles' &&
        (tail.length === 1 ||
          (tail.length >= 2 &&
            (DIGITS_RE.test(tail[1]) || HABR_FEED_TAILS.has(tail[1])))));
    if (!validTail) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
    }
    const slug = rawSlug.toLowerCase();
    return {
      ok: true,
      value: {
        platform: 'habr',
        canonicalUrl: `https://habr.com/ru/rss/companies/${slug}/articles/`,
        externalId: `habr:company:${slug}`,
        name: `Habr · ${slug}`,
        needsServerResolution: false,
      },
    };
  }

  // 5. Flow feed
  if (kind === 'flows' && rest.length >= 2) {
    const rawSlug = rest[1];
    if (!isValidHabrSlug(rawSlug)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
    }
    const tail = restLower.slice(2);
    const validTail =
      tail.length === 0 ||
      tail[0] === 'articles' ||
      tail[0] === 'top' ||
      tail[0] === 'all' ||
      tail[0] === 'best';
    if (!validTail) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
    }
    const slug = rawSlug.toLowerCase();
    return {
      ok: true,
      value: {
        platform: 'habr',
        canonicalUrl: `https://habr.com/ru/rss/flows/${slug}/articles/`,
        externalId: `habr:flow:${slug}`,
        name: `Habr · Поток ${slug}`,
        needsServerResolution: false,
      },
    };
  }

  return { ok: false, error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH };
}

function parseRedditSegments(segments: string[]): ParseLocalSourceResult {
  if (segments.length < 2 || segments[0].toLowerCase() !== 'r') {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.REDDIT_INVALID };
  }

  const subreddit = segments[1];
  if (!REDDIT_NAME_RE.test(subreddit)) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.REDDIT_INVALID };
  }

  const tail = segments.slice(2);
  if (tail.length > 0) {
    const tail0 = tail[0].toLowerCase();
    const isSort = tail.length === 1 && REDDIT_SORT_TAILS.has(tail0);
    const isWiki = tail0 === 'wiki';
    const isComments = tail0 === 'comments' && tail.length >= 2;
    const isShare = tail0 === 's' && tail.length === 2;
    if (!isSort && !isWiki && !isComments && !isShare) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.REDDIT_INVALID };
    }
  }

  const lower = subreddit.toLowerCase();
  return {
    ok: true,
    value: {
      platform: 'reddit',
      canonicalUrl: `https://www.reddit.com/r/${lower}/`,
      externalId: lower,
      name: `r/${lower}`,
      needsServerResolution: false,
    },
  };
}

function parseYouTubeUrl(
  segments: string[],
  searchParams: URLSearchParams,
): ParseLocalSourceResult {
  if (segments.length === 0) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
  }

  const firstLower = segments[0].toLowerCase();

  if (
    segments.length === 2 &&
    firstLower === 'feeds' &&
    segments[1].toLowerCase() === 'videos.xml'
  ) {
    const channelId = searchParams.get('channel_id') ?? '';
    if (!YT_CHANNEL_ID_RE.test(channelId)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
    }
    return {
      ok: true,
      value: {
        platform: 'youtube',
        canonicalUrl: `https://www.youtube.com/channel/${channelId}`,
        externalId: channelId,
        name: channelId,
        needsServerResolution: false,
      },
    };
  }

  if (YOUTUBE_REJECTED_FIRST_SEGMENTS.has(firstLower)) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
  }

  const trimmedSegments =
    segments.length >= 2 &&
    YOUTUBE_CHANNEL_TABS.has(segments[segments.length - 1].toLowerCase())
      ? segments.slice(0, -1)
      : segments;

  if (
    trimmedSegments.length === 2 &&
    trimmedSegments[0].toLowerCase() === 'channel'
  ) {
    const channelId = trimmedSegments[1];
    if (!YT_CHANNEL_ID_RE.test(channelId)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
    }
    return {
      ok: true,
      value: {
        platform: 'youtube',
        canonicalUrl: `https://www.youtube.com/channel/${channelId}`,
        externalId: channelId,
        name: channelId,
        needsServerResolution: false,
      },
    };
  }

  if (trimmedSegments.length === 1 && trimmedSegments[0].startsWith('@')) {
    const rawHandle = trimmedSegments[0].slice(1);
    let handle: string;
    try {
      handle = decodeURIComponent(rawHandle);
    } catch {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
    }
    if (!handle || /[\s/]/.test(handle)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
    }
    return {
      ok: true,
      value: {
        platform: 'youtube',
        canonicalUrl: `https://www.youtube.com/@${handle}`,
        externalId: `@${handle.toLowerCase()}`,
        name: `@${handle}`,
        needsServerResolution: true,
      },
    };
  }

  if (
    trimmedSegments.length === 2 &&
    (trimmedSegments[0].toLowerCase() === 'c' ||
      trimmedSegments[0].toLowerCase() === 'user')
  ) {
    const kind = trimmedSegments[0].toLowerCase();
    const customName = trimmedSegments[1];
    if (!customName || /[\s/]/.test(customName)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
    }
    return {
      ok: true,
      value: {
        platform: 'youtube',
        canonicalUrl: `https://www.youtube.com/${kind}/${customName}`,
        externalId: `${kind}:${customName.toLowerCase()}`,
        name: customName,
        needsServerResolution: true,
      },
    };
  }

  return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
}

export function parseLocalSourceUrl(rawUrl: string): ParseLocalSourceResult {
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.EMPTY };
  }

  if (
    trimmed.length > MAX_INPUT_LENGTH ||
    hasControlChars(trimmed) ||
    trimmed.includes('\\')
  ) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.INVALID_FORMAT };
  }

  // Shorthands without URL scheme
  if (!EXPLICIT_SCHEME_RE.test(trimmed) && !/\s/.test(trimmed)) {
    if (MARKED_TG_ID_RE.test(trimmed)) {
      if (BigInt(trimmed) < -TG_CHANNEL_ID_OFFSET) {
        return {
          ok: true,
          value: {
            platform: 'telegram',
            canonicalUrl: trimmed,
            externalId: trimmed,
            name: trimmed,
            needsServerResolution: false,
          },
        };
      }
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
    }

    if (/^\+[A-Za-z0-9_-]+$/.test(trimmed) || /^joinchat\/[^\s]+$/i.test(trimmed)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVITE };
    }

    if (trimmed.startsWith('@') && !trimmed.includes('/')) {
      const handle = trimmed.slice(1);
      const lower = handle.toLowerCase();
      if (TELEGRAM_RESERVED_SEGMENTS.has(lower) || !TG_USERNAME_RE.test(handle)) {
        return { ok: false, error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID };
      }
      return {
        ok: true,
        value: {
          platform: 'telegram',
          canonicalUrl: `https://t.me/${lower}`,
          externalId: lower,
          name: `@${lower}`,
          needsServerResolution: false,
        },
      };
    }

    if (/^\/?r\//i.test(trimmed)) {
      const withoutQuery = trimmed.split(/[?#]/, 1)[0] ?? '';
      const segments = withoutQuery.split('/').filter(Boolean);
      return parseRedditSegments(segments);
    }

    if (/^[A-Za-z0-9_]+$/.test(trimmed)) {
      return { ok: false, error: SOURCE_ERROR_MESSAGES.BARE_TELEGRAM_WORD };
    }
  }

  const parsed = normalizeInputUrl(trimmed);
  if (!parsed) {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.INVALID_FORMAT };
  }

  const host = parsed.hostname.toLowerCase();
  const segments = parsed.pathname.split('/').filter(Boolean);

  if (TELEGRAM_HOSTS.has(host)) {
    return parseTelegramSegments(segments);
  }

  if (HABR_HOSTS.has(host)) {
    return parseHabrSegments(segments);
  }

  if (host === 'redd.it' || host === 'www.redd.it') {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.REDDIT_SHORT_LINK };
  }

  if (REDDIT_HOSTS.has(host)) {
    return parseRedditSegments(segments);
  }

  if (host === 'youtu.be' || host === 'www.youtu.be') {
    return { ok: false, error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID };
  }

  if (YOUTUBE_HOSTS.has(host)) {
    return parseYouTubeUrl(segments, parsed.searchParams);
  }

  return { ok: false, error: SOURCE_ERROR_MESSAGES.UNSUPPORTED_DOMAIN };
}

export function canonicalSourceKey(
  type: SupportedPlatform,
  url: string,
): string {
  const parsed = parseLocalSourceUrl(url);
  if (parsed.ok) {
    return `${parsed.value.platform}:${parsed.value.externalId.toLowerCase()}`;
  }
  return `${type}:${url.trim().toLowerCase().replace(/\/+$/, '')}`;
}
