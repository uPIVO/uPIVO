import type { AxiosResponse } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { axiosResponse } from '@/test/httpMock';
import type { FeedItemListItem } from '@/types/api';
import { loginThunk } from '../authSlice';
import {
  loadFeedPage,
  matchesFeedFilters,
  resetFeedFilters,
  setFeedFilters,
} from '../feedSlice';
import { createAppStore } from '../index';

function makeCard(
  id: number,
  overrides: Partial<FeedItemListItem> = {},
): FeedItemListItem {
  return {
    id,
    title: `Новость #${id}`,
    summary: `Выжимка #${id}`,
    published_at: '2026-12-26T10:00:00Z',
    source: { id: 1, name: 'Habr', type: 'habr' },
    original_url: `https://habr.com/ru/articles/${id}/`,
    is_cluster: false,
    cluster_id: null,
    items_count: 1,
    related_sources: [],
    preview_image: null,
    ...overrides,
  };
}

async function createAuthedStore() {
  vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
    axiosResponse({
      token: 'tok-1',
      token_type: 'bearer',
      user_id: 7,
      email: 'user@example.com',
    }),
  );
  const store = createAppStore();
  await store.dispatch(loginThunk({ email: 'user@example.com', password: 'pw' }));
  vi.restoreAllMocks();
  return store;
}

describe('feedSlice instant client-side filtering & background tail-append', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('matchesFeedFilters checks both primary source and cluster related_sources', () => {
    const clusterCard = makeCard(10, {
      title: 'PostgreSQL 18 релиз',
      source: { id: 1, name: 'Habr', type: 'habr' },
      is_cluster: true,
      cluster_id: 500,
      items_count: 2,
      related_sources: [{ id: 2, name: '@pg_news', type: 'telegram' }],
    });

    expect(
      matchesFeedFilters(clusterCard, { sourceTypes: ['telegram'] }),
    ).toBe(true);
    expect(matchesFeedFilters(clusterCard, { sourceIds: [2] })).toBe(true);
    expect(matchesFeedFilters(clusterCard, { sourceTypes: ['reddit'] })).toBe(
      false,
    );
    expect(
      matchesFeedFilters(clusterCard, {
        sourceTypes: ['telegram'],
        query: 'postgresql',
      }),
    ).toBe(true);
    expect(
      matchesFeedFilters(clusterCard, {
        sourceTypes: ['telegram'],
        query: 'kubernetes',
      }),
    ).toBe(false);
  });

  it('filters unfilteredPool synchronously, appends unseen server items to tail without reordering, and skips fetchFavorites when already hydrated', async () => {
    const store = await createAuthedStore();
    const habrCard1 = makeCard(1, {
      source: { id: 1, name: 'Habr', type: 'habr' },
    });
    const tgCard = makeCard(2, {
      source: { id: 2, name: '@tg_dev', type: 'telegram' },
    });
    const clusterCard = makeCard(3, {
      source: { id: 1, name: 'Habr', type: 'habr' },
      is_cluster: true,
      cluster_id: 99,
      related_sources: [{ id: 2, name: '@tg_dev', type: 'telegram' }],
    });
    const serverOnlyTgCard = makeCard(4, {
      source: { id: 2, name: '@tg_dev', type: 'telegram' },
    });

    let favoritesCalls = 0;
    let feedCalls = 0;
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/favorites')) {
        favoritesCalls += 1;
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        feedCalls += 1;
        if (feedCalls === 1) {
          return Promise.resolve(
            axiosResponse({
              items: [habrCard1, tgCard, clusterCard],
              total: 3,
              limit: 20,
              offset: 0,
            }),
          );
        }
        // Сервер возвращает карточки в ином порядке (clusterCard перед tgCard) + новую serverOnlyTgCard
        return Promise.resolve(
          axiosResponse({
            items: [clusterCard, serverOnlyTgCard, tgCard],
            total: 3,
            limit: 20,
            offset: 0,
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    await store.dispatch(loadFeedPage({ reset: true }));
    expect(favoritesCalls).toBe(1);
    expect(store.getState().feed.favoritesHydrated).toBe(true);
    expect(store.getState().feed.items.map((i) => i.id)).toEqual([1, 2, 3]);

    // Мгновенная клиентская фильтрация по telegram (должны остаться tgCard и clusterCard)
    store.dispatch(setFeedFilters({ sourceTypes: ['telegram'] }));
    expect(store.getState().feed.items.map((i) => i.id)).toEqual([2, 3]);

    // Фоновая догрузка строго в хвост без перестановки [2, 3] и без дубликатов
    await store.dispatch(
      loadFeedPage({ reset: true, backgroundFilterSync: true }),
    );
    expect(store.getState().feed.items.map((i) => i.id)).toEqual([2, 3, 4]);
    // Повторный запрос /api/favorites не выполнялся
    expect(favoritesCalls).toBe(1);

    // Снятие фильтра мгновенно возвращает исходные карточки + новую из пула без дубликатов
    store.dispatch(resetFeedFilters());
    expect(store.getState().feed.items.map((i) => i.id)).toEqual([1, 2, 3, 4]);
  });

  it('drops stale background filter sync response when filterRequestId changes in flight', async () => {
    const store = await createAuthedStore();
    const habrCard = makeCard(1, {
      source: { id: 1, name: 'Habr', type: 'habr' },
    });
    const tgCard = makeCard(2, {
      source: { id: 2, name: '@tg_dev', type: 'telegram' },
    });
    const staleTgCard = makeCard(99, {
      source: { id: 2, name: '@tg_dev', type: 'telegram' },
    });

    let resolveStaleSync!: (res: AxiosResponse<unknown>) => void;
    let feedCall = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        feedCall += 1;
        if (feedCall === 1) {
          return Promise.resolve(
            axiosResponse({
              items: [habrCard, tgCard],
              total: 2,
              limit: 20,
              offset: 0,
            }),
          );
        }
        return new Promise((resolve) => {
          resolveStaleSync = resolve;
        }) as ReturnType<typeof httpClient.request>;
      }
      return Promise.resolve(axiosResponse([]));
    });

    await store.dispatch(loadFeedPage({ reset: true }));

    // Применяем фильтр telegram и запускаем фоновый запрос
    store.dispatch(setFeedFilters({ sourceTypes: ['telegram'] }));
    const stalePromise = store.dispatch(
      loadFeedPage({ reset: true, backgroundFilterSync: true }),
    );

    // Пока ответ не пришёл, пользователь переключает фильтр на youtube (0 локальных совпадений)
    store.dispatch(setFeedFilters({ sourceTypes: ['youtube'] }));
    expect(store.getState().feed.items).toEqual([]);

    // Устаревший ответ по telegram приходит — он должен быть отброшен,
    // а isBackgroundSyncing и status не должны зависнуть
    resolveStaleSync(
      axiosResponse({
        items: [tgCard, staleTgCard],
        total: 2,
        limit: 20,
        offset: 0,
      }),
    );
    await stalePromise;

    expect(store.getState().feed.items).toEqual([]);
    expect(store.getState().feed.isBackgroundSyncing).toBe(false);
    expect(store.getState().feed.status).not.toBe('loading');
  });
});
