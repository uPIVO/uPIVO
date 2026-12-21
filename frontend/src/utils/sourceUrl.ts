import type { SupportedPlatform } from '@/types/api';

export interface ParsedLocalSource {
  platform: SupportedPlatform;
  canonicalUrl: string;
  name: string;
}

export type ParseLocalSourceResult =
  | { ok: true; value: ParsedLocalSource }
  | { ok: false; error: string };

const UNSUPPORTED_MESSAGE =
  'Поддерживаются ссылки Telegram, Habr, Reddit и YouTube';

function normalizeInputUrl(raw: string): URL | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }

  const withProtocol = /^https?:\/\//i.test(trimmed)
    ? trimmed
    : `https://${trimmed}`;

  try {
    const parsed = new URL(withProtocol);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return null;
    }
    if (!parsed.hostname.includes('.')) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function parseLocalSourceUrl(rawUrl: string): ParseLocalSourceResult {
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return { ok: false, error: 'Введите ссылку на источник' };
  }

  const parsed = normalizeInputUrl(trimmed);
  if (!parsed) {
    return { ok: false, error: 'Введите корректную ссылку' };
  }

  const host = parsed.hostname.toLowerCase().replace(/^www\./, '');
  const segments = parsed.pathname.split('/').filter(Boolean);

  if (host === 't.me' || host === 'telegram.me') {
    const handle = segments[0] === 's' ? segments[1] : segments[0];
    if (!handle || !/^[A-Za-z0-9_]{3,}$/.test(handle)) {
      return {
        ok: false,
        error: 'Укажите ссылку на Telegram-канал, например https://t.me/channel',
      };
    }
    return {
      ok: true,
      value: {
        platform: 'telegram',
        canonicalUrl: `https://t.me/${handle}`,
        name: `@${handle}`,
      },
    };
  }

  if (host === 'habr.com') {
    if (segments.length === 0) {
      return {
        ok: false,
        error: 'Укажите ссылку на раздел, хаб или блог Habr',
      };
    }
    const cleanPath = segments.join('/');
    const lastSegment = segments[segments.length - 1];
    return {
      ok: true,
      value: {
        platform: 'habr',
        canonicalUrl: `https://habr.com/${cleanPath}`,
        name: `Habr · ${lastSegment}`,
      },
    };
  }

  if (host === 'reddit.com' || host === 'old.reddit.com') {
    if (segments[0] !== 'r' || !segments[1] || !/^[A-Za-z0-9_]{2,}$/.test(segments[1])) {
      return {
        ok: false,
        error: 'Укажите ссылку на сабреддит, например https://reddit.com/r/programming',
      };
    }
    const subreddit = segments[1];
    return {
      ok: true,
      value: {
        platform: 'reddit',
        canonicalUrl: `https://www.reddit.com/r/${subreddit}`,
        name: `r/${subreddit}`,
      },
    };
  }

  if (host === 'youtube.com' || host === 'm.youtube.com') {
    const isChannel =
      (segments[0] === 'channel' && Boolean(segments[1]) && /^UC[A-Za-z0-9_-]+$/.test(segments[1])) ||
      (segments[0]?.startsWith('@') && segments[0].length > 1) ||
      ((segments[0] === 'c' || segments[0] === 'user') && Boolean(segments[1]));

    if (!isChannel) {
      return {
        ok: false,
        error:
          'Укажите ссылку на канал YouTube, например https://youtube.com/channel/UC...',
      };
    }

    const name = segments[0]?.startsWith('@')
      ? segments[0]
      : segments[1] ?? 'YouTube';
    return {
      ok: true,
      value: {
        platform: 'youtube',
        canonicalUrl: `https://www.youtube.com/${segments.slice(0, 2).join('/')}`,
        name,
      },
    };
  }

  return { ok: false, error: UNSUPPORTED_MESSAGE };
}
