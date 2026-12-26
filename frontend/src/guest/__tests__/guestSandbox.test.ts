import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { axiosCanceledError, axiosHttpError, axiosResponse } from '@/test/httpMock';
import {
  DEMO_DIGESTS_LIST,
  DEMO_DIGEST_DETAILS,
  DEMO_FEED_DETAILS,
  DEMO_FEED_ITEMS,
} from '../demoData';
import { discardGuestDraft, migrateGuestDataToAccount } from '../guestMigration';
import {
  addGuestSourceLink,
  createGuestFolder,
  findGuestSourceDuplicate,
  getGuestFoldersList,
  renameGuestFolder,
  updateGuestSourceLink,
} from '../guestSandboxHelpers';
import {
  clearGuestState,
  DEFAULT_FONT_SIZE_PX,
  GUEST_STORAGE_KEY,
  isDemoModeActive,
  loadFontSizePx,
  loadGuestState,
  loadOfflineFeedCache,
  nextGuestNegativeId,
  saveFontSizePx,
  saveGuestState,
  saveOfflineFeedCache,
  updateGuestState,
} from '../guestStorage';

describe('Guest sandbox storage, demo data, and migration', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('persists and updates guest state safely and handles corrupt JSON', () => {
    expect(isDemoModeActive()).toBe(false);
    expect(loadGuestState().sources).toEqual([]);

    const updated = updateGuestState((curr) => ({
      ...curr,
      demoMode: true,
      sources: [
        {
          id: nextGuestNegativeId(curr.sources),
          type: 'telegram',
          url: 'https://t.me/test_chan',
          name: 'Test Chan',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
      ],
      interests: [{ id: -1, text: 'TypeScript' }],
    }));

    expect(updated.sources[0]?.id).toBe(-1);
    expect(isDemoModeActive()).toBe(true);
    expect(loadGuestState().interests).toEqual([{ id: -1, text: 'TypeScript' }]);

    localStorage.setItem(GUEST_STORAGE_KEY, '{broken json');
    expect(loadGuestState().demoMode).toBe(false);
    expect(loadGuestState().sources).toEqual([]);
  });

  it('does not treat legacy onboarded: true without demoMode as Demo Mode', () => {
    localStorage.setItem(
      GUEST_STORAGE_KEY,
      JSON.stringify({ onboarded: true, sources: [], interests: [] }),
    );
    expect(isDemoModeActive()).toBe(false);
    expect(loadGuestState().demoMode).toBe(false);
  });

  it('clamps and persists reading font size and offline feed cache', () => {
    expect(loadFontSizePx()).toBe(DEFAULT_FONT_SIZE_PX);
    expect(saveFontSizePx(26)).toBe(20);
    expect(loadFontSizePx()).toBe(20);
    expect(saveFontSizePx(10)).toBe(14);
    expect(loadFontSizePx()).toBe(14);

    saveOfflineFeedCache(DEMO_FEED_ITEMS);
    const cache = loadOfflineFeedCache();
    expect(cache?.items).toHaveLength(DEMO_FEED_ITEMS.length);
  });

  it('provides demo data without forbidden UI terminology', () => {
    expect(DEMO_FEED_ITEMS.length).toBeGreaterThanOrEqual(5);
    const cluster = DEMO_FEED_ITEMS.find((item) => item.is_cluster);
    expect(cluster).toBeDefined();
    expect(cluster?.related_sources.length).toBeGreaterThanOrEqual(3);
    expect(DEMO_FEED_DETAILS[cluster?.id ?? 0]?.comments?.length).toBeGreaterThanOrEqual(3);
    expect(DEMO_DIGESTS_LIST).toHaveLength(2);
    expect(Object.keys(DEMO_DIGEST_DETAILS)).toHaveLength(2);

    const serialized = JSON.stringify({
      items: DEMO_FEED_ITEMS,
      details: DEMO_FEED_DETAILS,
      digests: DEMO_DIGEST_DETAILS,
    }).toLowerCase();

    expect(serialized).not.toContain('кластер');
    expect(serialized).not.toContain('умная лента');
    expect(serialized).not.toContain('ранжирован');
    expect(serialized).not.toContain('vc.ru');
  });

  it('migrates guest sources and interests ignoring 409 conflicts and clears storage', async () => {
    saveGuestState({
      ...loadGuestState(),
      demoMode: true,
      sources: [
        {
          id: -1,
          type: 'telegram',
          url: 'https://t.me/one',
          name: 'One',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
        {
          id: -2,
          type: 'habr',
          url: 'https://habr.com/ru/hubs/ts/',
          name: 'TS Hub',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
      ],
      interests: [
        { id: -1, text: 'React' },
        { id: -2, text: 'Duplicate' },
      ],
    });

    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse({ source_id: 10 }, 201))
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Already exists' }, 409))
      .mockResolvedValueOnce(axiosResponse({ id: 20, text: 'React' }, 201))
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Duplicate' }, 409));

    const result = await migrateGuestDataToAccount(7);

    expect(result).toEqual({
      migratedSources: 1,
      migratedInterests: 1,
      failedSources: 0,
      failedInterests: 0,
      failedSourceDetails: [],
    });
    expect(localStorage.getItem(GUEST_STORAGE_KEY)).toBeNull();
  });

  it('discards guest draft cleanly', () => {
    updateGuestState((curr) => ({ ...curr, demoMode: true }));
    expect(localStorage.getItem(GUEST_STORAGE_KEY)).not.toBeNull();
    discardGuestDraft();
    expect(localStorage.getItem(GUEST_STORAGE_KEY)).toBeNull();
    clearGuestState();
  });

  it('stops migration on AbortError and retains unmigrated guest items', async () => {
    saveGuestState({
      ...loadGuestState(),
      demoMode: true,
      sources: [
        {
          id: -1,
          type: 'telegram',
          url: 'https://t.me/one',
          name: 'One',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
        {
          id: -2,
          type: 'habr',
          url: 'https://habr.com/ru/hubs/ts/',
          name: 'TS Hub',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
      ],
      interests: [{ id: -1, text: 'React' }],
    });

    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse({ source_id: 10 }, 201))
      .mockRejectedValueOnce(axiosCanceledError());

    await expect(migrateGuestDataToAccount(7)).rejects.toBeTruthy();

    const retained = loadGuestState();
    expect(retained.sources.map((s) => s.url)).toEqual([
      'https://habr.com/ru/hubs/ts/',
    ]);
    expect(retained.interests.map((i) => i.text)).toEqual(['React']);
  });

  it('retains non-409 failed guest items in localStorage and counts them', async () => {
    saveGuestState({
      ...loadGuestState(),
      demoMode: true,
      sources: [
        {
          id: -1,
          type: 'telegram',
          url: 'https://t.me/ok',
          name: 'OK',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
        {
          id: -2,
          type: 'habr',
          url: 'https://habr.com/ru/hubs/fail/',
          name: 'Fail',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
      ],
      interests: [{ id: -1, text: 'Rust' }],
    });

    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse({ source_id: 10 }, 201))
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Server Error' }, 500))
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Server Error' }, 500));

    const result = await migrateGuestDataToAccount(7);

    expect(result).toEqual({
      migratedSources: 1,
      migratedInterests: 0,
      failedSources: 1,
      failedInterests: 1,
      failedSourceDetails: [
        {
          name: 'Fail',
          url: 'https://habr.com/ru/hubs/fail/',
          reason: 'Server Error',
          status: 500,
        },
      ],
    });
    const retained = loadGuestState();
    expect(retained.sources.map((s) => s.url)).toEqual([
      'https://habr.com/ru/hubs/fail/',
    ]);
    expect(retained.interests.map((i) => i.text)).toEqual(['Rust']);
  });

  it('deduplicates guest sources via canonicalSourceKey and surfaces active vs disabled duplicates', () => {
    const created = addGuestSourceLink('habr', 'https://habr.com/en/hubs/Python/', 'Python');
    expect(created.enabled).toBe(true);

    const dupActive = addGuestSourceLink(
      'habr',
      'https://habr.com/ru/rss/hubs/python/articles/',
      'Python RSS',
    );
    expect(dupActive.source_id).toBe(created.source_id);
    expect(dupActive.enabled).toBe(true);
    expect(loadGuestState().sources).toHaveLength(1);

    updateGuestSourceLink(created.source_id, { enabled: false });
    const dupDisabled = findGuestSourceDuplicate(
      'habr',
      'https://habr.com/ru/hubs/python/top/daily/',
    );
    expect(dupDisabled?.source_id).toBe(created.source_id);
    expect(dupDisabled?.enabled).toBe(false);
  });

  it('updates guest source type alongside url and name on replace', () => {
    const created = addGuestSourceLink('telegram', 'https://t.me/durov', '@durov');
    const updated = updateGuestSourceLink(created.source_id, {
      type: 'reddit',
      url: 'https://www.reddit.com/r/typescript/',
      name: 'r/typescript',
    });

    expect(updated?.type).toBe('reddit');
    expect(updated?.canonical_url).toBe('https://www.reddit.com/r/typescript/');
    expect(updated?.name).toBe('r/typescript');
    expect(loadGuestState().sources[0]?.type).toBe('reddit');
  });

  it('silently deduplicates active and disabled 409 conflicts while retaining 422/429/503 with Russian details', async () => {
    saveGuestState({
      ...loadGuestState(),
      demoMode: true,
      sources: [
        {
          id: -1,
          type: 'telegram',
          url: 'https://t.me/active_dup',
          name: 'Active Dup',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
        {
          id: -2,
          type: 'telegram',
          url: 'https://t.me/disabled_dup',
          name: 'Disabled Dup',
          enabled: false,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
        {
          id: -3,
          type: 'habr',
          url: 'https://habr.com/ru/rss/hubs/missing/articles/',
          name: 'Missing Hub',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
        {
          id: -4,
          type: 'youtube',
          url: 'https://www.youtube.com/@ratelimited',
          name: '@ratelimited',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
        {
          id: -5,
          type: 'youtube',
          url: 'https://www.youtube.com/@timeout',
          name: '@timeout',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
        {
          id: -6,
          type: 'reddit',
          url: 'https://www.reddit.com/r/python/',
          name: 'r/python',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-20T10:00:00Z',
        },
      ],
      interests: [],
    });

    vi.spyOn(httpClient, 'request')
      .mockRejectedValueOnce(
        axiosHttpError(
          {
            detail: 'Вы уже подписаны на этот источник',
            code: 'source_already_subscribed',
            existing_source_id: 1,
            existing_enabled: true,
          },
          409,
        ),
      )
      .mockRejectedValueOnce(
        axiosHttpError(
          {
            detail: 'Этот источник уже добавлен, но отключён. Включите его повторно.',
            code: 'source_already_exists_disabled',
            existing_source_id: 2,
            existing_enabled: false,
          },
          409,
        ),
      )
      .mockRejectedValueOnce(
        axiosHttpError(
          {
            detail:
              'Лента Habr не найдена или недоступна по этой ссылке. Проверьте название хаба, автора, компании или потока.',
          },
          422,
        ),
      )
      .mockRejectedValueOnce(
        axiosHttpError(
          {
            detail: 'Слишком много проверок источников. Попробуйте снова через 12 сек.',
            retry_after_seconds: 12,
          },
          429,
        ),
      )
      .mockRejectedValueOnce(
        axiosHttpError(
          {
            detail: 'Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту.',
          },
          503,
        ),
      )
      .mockResolvedValueOnce(axiosResponse({ source_id: 99 }, 201));

    const result = await migrateGuestDataToAccount(7);

    expect(result.migratedSources).toBe(1);
    expect(result.failedSources).toBe(3);
    expect(result.failedSourceDetails).toEqual([
      {
        name: 'Missing Hub',
        url: 'https://habr.com/ru/rss/hubs/missing/articles/',
        reason:
          'Лента Habr не найдена или недоступна по этой ссылке. Проверьте название хаба, автора, компании или потока.',
        status: 422,
      },
      {
        name: '@ratelimited',
        url: 'https://www.youtube.com/@ratelimited',
        reason: 'Слишком много проверок источников. Попробуйте снова через 12 сек.',
        status: 429,
      },
      {
        name: '@timeout',
        url: 'https://www.youtube.com/@timeout',
        reason: 'Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту.',
        status: 503,
      },
    ]);
    expect(loadGuestState().sources.map((s) => s.url)).toEqual([
      'https://habr.com/ru/rss/hubs/missing/articles/',
      'https://www.youtube.com/@ratelimited',
      'https://www.youtube.com/@timeout',
    ]);
  });

  it('ignores legacy folder description in localStorage and omits it from guest folder helpers', () => {
    localStorage.setItem(
      GUEST_STORAGE_KEY,
      JSON.stringify({
        demoMode: true,
        folders: [
          { id: -1, name: 'Архив', description: 'Старое описание' },
          { id: -2, name: 'Без описания' },
        ],
      }),
    );

    const loaded = loadGuestState();
    expect(loaded.folders).toEqual([
      { id: -1, name: 'Архив' },
      { id: -2, name: 'Без описания' },
    ]);
    for (const folder of loaded.folders) {
      expect('description' in folder).toBe(false);
    }

    const listed = getGuestFoldersList(loaded);
    expect(listed).toHaveLength(2);
    for (const folder of listed) {
      expect('description' in folder).toBe(false);
    }

    const created = createGuestFolder('  Новая папка  ');
    expect(created.name).toBe('Новая папка');
    expect('description' in created).toBe(false);

    const renamed = renameGuestFolder(created.id, '  Обновлённая  ');
    expect(renamed.name).toBe('Обновлённая');
    expect('description' in renamed).toBe(false);
  });
});
