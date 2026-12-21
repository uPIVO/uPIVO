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
  clearGuestState,
  DEFAULT_FONT_SIZE_PX,
  GUEST_STORAGE_KEY,
  isGuestOnboarded,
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
    expect(isGuestOnboarded()).toBe(false);
    expect(loadGuestState().sources).toEqual([]);

    const updated = updateGuestState((curr) => ({
      ...curr,
      onboarded: true,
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
    expect(isGuestOnboarded()).toBe(true);
    expect(loadGuestState().interests).toEqual([{ id: -1, text: 'TypeScript' }]);

    localStorage.setItem(GUEST_STORAGE_KEY, '{broken json');
    expect(loadGuestState().onboarded).toBe(false);
    expect(loadGuestState().sources).toEqual([]);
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
      onboarded: true,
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
    });
    expect(localStorage.getItem(GUEST_STORAGE_KEY)).toBeNull();
  });

  it('discards guest draft cleanly', () => {
    updateGuestState((curr) => ({ ...curr, onboarded: true }));
    expect(localStorage.getItem(GUEST_STORAGE_KEY)).not.toBeNull();
    discardGuestDraft();
    expect(localStorage.getItem(GUEST_STORAGE_KEY)).toBeNull();
    clearGuestState();
  });

  it('stops migration on AbortError and retains unmigrated guest items', async () => {
    saveGuestState({
      ...loadGuestState(),
      onboarded: true,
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
      onboarded: true,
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
    });
    const retained = loadGuestState();
    expect(retained.sources.map((s) => s.url)).toEqual([
      'https://habr.com/ru/hubs/fail/',
    ]);
    expect(retained.interests.map((i) => i.text)).toEqual(['Rust']);
  });
});
