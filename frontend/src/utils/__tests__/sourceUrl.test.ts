import { describe, expect, it } from 'vitest';
import {
  canonicalSourceKey,
  parseLocalSourceUrl,
  SOURCE_ERROR_MESSAGES,
} from '../sourceUrl';

describe('parseLocalSourceUrl', () => {
  describe('common pre-parse validation', () => {
    it('rejects empty or whitespace input', () => {
      expect(parseLocalSourceUrl('')).toEqual({
        ok: false,
        error: SOURCE_ERROR_MESSAGES.EMPTY,
      });
      expect(parseLocalSourceUrl('   \t\n  ')).toEqual({
        ok: false,
        error: SOURCE_ERROR_MESSAGES.EMPTY,
      });
    });

    it('rejects overlong, control-char, backslash, userinfo, bad-scheme, and non-standard port inputs', () => {
      const invalidInputs = [
        `https://t.me/${'a'.repeat(4096)}`,
        'https://t.me/du\nrov',
        'https://t.me/durov\u0000',
        'https://t.me\\durov',
        'javascript:alert(1)',
        'file:///etc/passwd',
        'ftp://t.me/durov',
        'https://user:pass@t.me/durov',
        'https://evil.com@t.me/durov',
        'https://t.me:8443/durov',
        'http://t.me:8080/durov',
      ];
      for (const input of invalidInputs) {
        const res = parseLocalSourceUrl(input);
        expect(res, `expected failure for ${input}`).toEqual({
          ok: false,
          error: SOURCE_ERROR_MESSAGES.INVALID_FORMAT,
        });
      }
    });

    it('allows standard ports (:443 for https, :80 for http)', () => {
      expect(parseLocalSourceUrl('https://t.me:443/durov')).toEqual({
        ok: true,
        value: {
          platform: 'telegram',
          canonicalUrl: 'https://t.me/durov',
          externalId: 'durov',
          name: '@durov',
          needsServerResolution: false,
        },
      });
      expect(parseLocalSourceUrl('http://t.me:80/durov')).toEqual({
        ok: true,
        value: {
          platform: 'telegram',
          canonicalUrl: 'https://t.me/durov',
          externalId: 'durov',
          name: '@durov',
          needsServerResolution: false,
        },
      });
      expect(parseLocalSourceUrl('habr.com:443/ru/articles/')).toEqual({
        ok: true,
        value: {
          platform: 'habr',
          canonicalUrl: 'https://habr.com/ru/rss/articles/',
          externalId: 'habr:articles',
          name: 'Habr',
          needsServerResolution: false,
        },
      });
    });

    it('rejects unknown domains', () => {
      expect(parseLocalSourceUrl('https://example.com/feed')).toEqual({
        ok: false,
        error: SOURCE_ERROR_MESSAGES.UNSUPPORTED_DOMAIN,
      });
    });
  });

  describe('Telegram', () => {
    it.each([
      ['@Durov', 'https://t.me/durov', 'durov', '@durov'],
      ['https://t.me/durov', 'https://t.me/durov', 'durov', '@durov'],
      ['t.me/Durov', 'https://t.me/durov', 'durov', '@durov'],
      ['https://www.telegram.me/s/durov', 'https://t.me/durov', 'durov', '@durov'],
      ['https://t.me/durov/12345?single', 'https://t.me/durov', 'durov', '@durov'],
      ['https://t.me/s/durov/12345?comment=99#top', 'https://t.me/durov', 'durov', '@durov'],
      ['https://t.me/c/1234567890', '-1001234567890', '-1001234567890', '-1001234567890'],
      ['t.me/c/1234567890/42', '-1001234567890', '-1001234567890', '-1001234567890'],
      ['-1001234567890', '-1001234567890', '-1001234567890', '-1001234567890'],
    ])('parses %s canonically', (input, canonicalUrl, externalId, name) => {
      expect(parseLocalSourceUrl(input)).toEqual({
        ok: true,
        value: {
          platform: 'telegram',
          canonicalUrl,
          externalId,
          name,
          needsServerResolution: false,
        },
      });
    });

    it('rejects invite links', () => {
      for (const input of [
        'https://t.me/+AbCdEf123',
        'https://t.me/joinchat/AbCdEf123',
        '+AbCdEf123',
        'joinchat/AbCdEf123',
      ]) {
        expect(parseLocalSourceUrl(input), input).toEqual({
          ok: false,
          error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVITE,
        });
      }
    });

    it('rejects bare words without @', () => {
      expect(parseLocalSourceUrl('durov')).toEqual({
        ok: false,
        error: SOURCE_ERROR_MESSAGES.BARE_TELEGRAM_WORD,
      });
    });

    it('rejects reserved service paths, short/invalid usernames, and extra tails', () => {
      for (const input of [
        'https://t.me/addstickers/pack',
        'https://t.me/share/url',
        'https://t.me/proxy',
        'https://t.me/iv',
        'https://t.me/boost/channel',
        '@ab',
        '@12345',
        '@_channel',
        `@${'a'.repeat(33)}`,
        'https://t.me/durov/extra',
        'https://t.me/durov/123/extra',
        'https://t.me/c/0/12',
        '-1000',
      ]) {
        expect(parseLocalSourceUrl(input), input).toEqual({
          ok: false,
          error: SOURCE_ERROR_MESSAGES.TELEGRAM_INVALID,
        });
      }
    });
  });

  describe('Habr (5 feed kinds)', () => {
    it.each([
      // General
      ['https://habr.com/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['https://habr.com/en/articles/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['habr.com/ru/all/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['https://m.habr.com/ru/feed/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['https://habr.com/ru/rss/best/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['https://habr.com/ru/rss/all/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['https://habr.com/ru/articles/all/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['https://habr.com/ru/all/all/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['https://habr.com/ru/all/best/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      ['https://habr.com/ru/rss/all/top/', 'https://habr.com/ru/rss/articles/', 'habr:articles', 'Habr'],
      // Hub
      ['https://habr.com/en/hubs/Python/top/daily/?fl=en', 'https://habr.com/ru/rss/hubs/python/articles/', 'habr:hub:python', 'Habr · Хаб python'],
      ['https://habr.com/ru/hub/typescript/', 'https://habr.com/ru/rss/hubs/typescript/articles/', 'habr:hub:typescript', 'Habr · Хаб typescript'],
      ['https://habr.com/ru/rss/hubs/python/articles/', 'https://habr.com/ru/rss/hubs/python/articles/', 'habr:hub:python', 'Habr · Хаб python'],
      // Author
      ['https://habr.com/en/users/Alice/', 'https://habr.com/ru/rss/users/alice/publications/articles/', 'habr:user:alice', 'Habr · @alice'],
      ['https://habr.com/ru/users/alice/publications/all/', 'https://habr.com/ru/rss/users/alice/publications/articles/', 'habr:user:alice', 'Habr · @alice'],
      ['https://habr.com/ru/rss/users/alice/publications/articles/', 'https://habr.com/ru/rss/users/alice/publications/articles/', 'habr:user:alice', 'Habr · @alice'],
      // Company
      ['https://habr.com/ru/companies/yandex/articles/', 'https://habr.com/ru/rss/companies/yandex/articles/', 'habr:company:yandex', 'Habr · yandex'],
      ['https://habr.com/en/companies/yandex/profile/', 'https://habr.com/ru/rss/companies/yandex/articles/', 'habr:company:yandex', 'Habr · yandex'],
      ['https://habr.com/ru/company/yandex/blog/123456/', 'https://habr.com/ru/rss/companies/yandex/articles/', 'habr:company:yandex', 'Habr · yandex'],
      ['https://habr.com/ru/companies/yandex/articles/789012/', 'https://habr.com/ru/rss/companies/yandex/articles/', 'habr:company:yandex', 'Habr · yandex'],
      ['https://habr.com/ru/companies/yandex/articles/all/', 'https://habr.com/ru/rss/companies/yandex/articles/', 'habr:company:yandex', 'Habr · yandex'],
      ['https://habr.com/ru/companies/yandex/articles/best/', 'https://habr.com/ru/rss/companies/yandex/articles/', 'habr:company:yandex', 'Habr · yandex'],
      // Flow
      ['https://habr.com/en/flows/develop/articles/', 'https://habr.com/ru/rss/flows/develop/articles/', 'habr:flow:develop', 'Habr · Поток develop'],
      ['https://habr.com/ru/rss/flows/admin/', 'https://habr.com/ru/rss/flows/admin/articles/', 'habr:flow:admin', 'Habr · Поток admin'],
    ])('parses %s canonically', (input, canonicalUrl, externalId, name) => {
      expect(parseLocalSourceUrl(input)).toEqual({
        ok: true,
        value: {
          platform: 'habr',
          canonicalUrl,
          externalId,
          name,
          needsServerResolution: false,
        },
      });
    });

    it('rejects standalone articles', () => {
      for (const input of [
        'https://habr.com/ru/articles/123456/',
        'https://habr.com/en/post/654321/',
      ]) {
        expect(parseLocalSourceUrl(input), input).toEqual({
          ok: false,
          error: SOURCE_ERROR_MESSAGES.HABR_ARTICLE,
        });
      }
    });

    it('rejects news feeds', () => {
      for (const input of [
        'https://habr.com/ru/news/',
        'https://habr.com/ru/rss/news/',
        'https://habr.com/ru/rss/articles/news/',
        'https://habr.com/ru/companies/yandex/news/',
        'https://habr.com/ru/rss/companies/yandex/news/',
        'https://habr.com/ru/hubs/python/news/',
        'https://habr.com/ru/rss/hubs/python/news/',
        'https://habr.com/ru/users/alice/news/',
        'https://habr.com/ru/flows/develop/news/',
        'https://habr.com/ru/rss/flows/develop/news/',
      ]) {
        expect(parseLocalSourceUrl(input), input).toEqual({
          ok: false,
          error: SOURCE_ERROR_MESSAGES.HABR_NEWS,
        });
      }
    });

    it('rejects unsupported Habr paths', () => {
      for (const input of [
        'https://habr.com/ru/users/alice/comments/',
        'https://habr.com/ru/users/alice/bookmarks/',
        'https://habr.com/ru/companies/yandex/vacancies/',
        'https://habr.com/ru/hubs/python/authors/',
        'https://habr.com/ru/flows/develop/hubs/',
        'https://habr.com/ru/hubs/',
        'https://habr.com/ru/search/',
        'https://habr.com/ru/sandbox/',
      ]) {
        expect(parseLocalSourceUrl(input), input).toEqual({
          ok: false,
          error: SOURCE_ERROR_MESSAGES.HABR_UNSUPPORTED_PATH,
        });
      }
    });
  });

  describe('Reddit', () => {
    it.each([
      ['r/Python', 'https://www.reddit.com/r/python/', 'python', 'r/python'],
      ['r/python/top', 'https://www.reddit.com/r/python/', 'python', 'r/python'],
      ['r/python?t=week', 'https://www.reddit.com/r/python/', 'python', 'r/python'],
      ['/r/typescript/', 'https://www.reddit.com/r/typescript/', 'typescript', 'r/typescript'],
      ['https://reddit.com/r/react', 'https://www.reddit.com/r/react/', 'react', 'r/react'],
      ['https://www.reddit.com/r/rust/top/?t=week', 'https://www.reddit.com/r/rust/', 'rust', 'r/rust'],
      ['https://old.reddit.com/r/golang/comments/abc123/my_post/', 'https://www.reddit.com/r/golang/', 'golang', 'r/golang'],
      ['https://new.reddit.com/r/webdev/wiki/index', 'https://www.reddit.com/r/webdev/', 'webdev', 'r/webdev'],
      ['https://m.reddit.com/r/node/new/', 'https://www.reddit.com/r/node/', 'node', 'r/node'],
      ['https://sh.reddit.com/r/linux/s/XYZ123', 'https://www.reddit.com/r/linux/', 'linux', 'r/linux'],
      ['https://np.reddit.com/r/programming/hot/', 'https://www.reddit.com/r/programming/', 'programming', 'r/programming'],
    ])('parses %s canonically', (input, canonicalUrl, externalId, name) => {
      expect(parseLocalSourceUrl(input)).toEqual({
        ok: true,
        value: {
          platform: 'reddit',
          canonicalUrl,
          externalId,
          name,
          needsServerResolution: false,
        },
      });
    });

    it('rejects redd.it short links', () => {
      expect(parseLocalSourceUrl('https://redd.it/abc123')).toEqual({
        ok: false,
        error: SOURCE_ERROR_MESSAGES.REDDIT_SHORT_LINK,
      });
    });

    it('rejects users, homepage, search, invalid names, and unknown tails', () => {
      for (const input of [
        'https://www.reddit.com/u/spez',
        'https://www.reddit.com/user/spez',
        'https://www.reddit.com/',
        'https://www.reddit.com/search?q=test',
        `r/${'a'.repeat(22)}`,
        'https://www.reddit.com/r/python/unknown',
      ]) {
        expect(parseLocalSourceUrl(input), input).toEqual({
          ok: false,
          error: SOURCE_ERROR_MESSAGES.REDDIT_INVALID,
        });
      }
    });
  });

  describe('YouTube', () => {
    const channelId = 'UC1234567890123456789012';

    it('parses direct /channel/UC... and official RSS without server resolution', () => {
      for (const input of [
        `https://www.youtube.com/channel/${channelId}`,
        `https://m.youtube.com/channel/${channelId}/videos`,
        `https://music.youtube.com/channel/${channelId}/live`,
        `https://www.youtube.com/feeds/videos.xml?channel_id=${channelId}`,
      ]) {
        expect(parseLocalSourceUrl(input), input).toEqual({
          ok: true,
          value: {
            platform: 'youtube',
            canonicalUrl: `https://www.youtube.com/channel/${channelId}`,
            externalId: channelId,
            name: channelId,
            needsServerResolution: false,
          },
        });
      }
    });

    it('parses @handle, /c/, and /user/ with tab trimming and needsServerResolution: true', () => {
      expect(parseLocalSourceUrl('https://www.youtube.com/@Veritasium/shorts')).toEqual({
        ok: true,
        value: {
          platform: 'youtube',
          canonicalUrl: 'https://www.youtube.com/@Veritasium',
          externalId: '@veritasium',
          name: '@Veritasium',
          needsServerResolution: true,
        },
      });
      expect(parseLocalSourceUrl('youtube.com/c/Computerphile/posts')).toEqual({
        ok: true,
        value: {
          platform: 'youtube',
          canonicalUrl: 'https://www.youtube.com/c/Computerphile',
          externalId: 'c:computerphile',
          name: 'Computerphile',
          needsServerResolution: true,
        },
      });
      expect(parseLocalSourceUrl('https://www.youtube.com/user/numberphile/playlists')).toEqual({
        ok: true,
        value: {
          platform: 'youtube',
          canonicalUrl: 'https://www.youtube.com/user/numberphile',
          externalId: 'user:numberphile',
          name: 'numberphile',
          needsServerResolution: true,
        },
      });
      expect(parseLocalSourceUrl('https://www.youtube.com/@кинопоиск')).toEqual({
        ok: true,
        value: {
          platform: 'youtube',
          canonicalUrl: 'https://www.youtube.com/@кинопоиск',
          externalId: '@кинопоиск',
          name: '@кинопоиск',
          needsServerResolution: true,
        },
      });
    });

    it('rejects videos, Shorts, live/<id>, embed, clip, youtu.be, playlists, search, and homepage', () => {
      for (const input of [
        'https://youtu.be/dQw4w9WgXcQ',
        'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        'https://www.youtube.com/shorts/abc123',
        'https://www.youtube.com/live/abc123',
        'https://www.youtube.com/embed/abc123',
        'https://www.youtube.com/clip/abc123',
        'https://www.youtube.com/playlist?list=PL123',
        'https://www.youtube.com/results?search_query=news',
        'https://www.youtube.com/',
        'https://www.youtube.com/channel/NOT_A_VALID_ID',
        'https://www.youtube.com/feeds/videos.xml?channel_id=bad',
      ]) {
        expect(parseLocalSourceUrl(input), input).toEqual({
          ok: false,
          error: SOURCE_ERROR_MESSAGES.YOUTUBE_INVALID,
        });
      }
    });
  });

  describe('canonicalSourceKey', () => {
    it('produces identical keys for aliases of the same source', () => {
      expect(canonicalSourceKey('telegram', '@Durov')).toBe(
        canonicalSourceKey('telegram', 'https://t.me/s/durov/123?single'),
      );
      expect(canonicalSourceKey('telegram', 't.me/c/1234567890/42')).toBe(
        canonicalSourceKey('telegram', '-1001234567890'),
      );
      expect(canonicalSourceKey('habr', 'https://habr.com/en/hubs/Python/top/daily/')).toBe(
        canonicalSourceKey('habr', 'https://habr.com/ru/rss/hubs/python/articles/'),
      );
      expect(canonicalSourceKey('reddit', 'r/Python')).toBe(
        canonicalSourceKey('reddit', 'https://old.reddit.com/r/python/comments/abc/title/'),
      );
      expect(
        canonicalSourceKey('youtube', 'https://www.youtube.com/channel/UC1234567890123456789012'),
      ).toBe(
        canonicalSourceKey(
          'youtube',
          'https://www.youtube.com/feeds/videos.xml?channel_id=UC1234567890123456789012',
        ),
      );
    });
  });
});
