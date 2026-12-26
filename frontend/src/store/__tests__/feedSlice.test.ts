import type { AxiosResponse } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { configureApiClient, httpClient } from '../../api/client';
import {
  axiosCanceledError,
  axiosHttpError,
  axiosResponse,
} from '../../test/httpMock';
import { loginThunk, logoutThunk, registerThunk } from '../authSlice';
import {
  hideItem,
  hydrateGuestFeed,
  loadFeedPage,
  loadItemDetail,
  setFeedFilters,
  setFeedQuery,
  setReactionKey,
  setBookmarkedKey,
  toggleBookmark,
  toggleReaction,
} from '../feedSlice';
import { DEMO_FEED_DETAILS, DEMO_FEED_ITEMS } from '../../guest/demoData';
import { saveOfflineFeedCache } from '../../guest/guestStorage';
import { createAppStore } from '../index';

describe('feedSlice', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
    configureApiClient({
      onUnauthorized: () => {},
    });
  });

  it('loads feed page and hydrates bookmarks and reactions', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          items: [
            {
              id: 10,
              title: 'Пост на Habr',
              summary: 'Кратко',
              published_at: '2026-12-11T10:00:00Z',
              source: { id: 1, name: 'Habr', type: 'habr' },
              original_url: 'https://habr.com/ru/articles/10/',
              is_cluster: false,
              cluster_id: null,
              items_count: 1,
              related_sources: [],
              preview_image: null,
            },
          ],
          total: 2,
          limit: 20,
          offset: 0,
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          items: [
            {
              id: 99,
              user_id: 1,
              target_type: 'feed_item',
              target_id: 10,
              feed_item_id: 10,
              cluster_id: null,
              note: null,
              created_at: '2026-12-11T10:05:00Z',
              card: {},
            },
          ],
          total: 1,
          limit: 100,
          offset: 0,
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse([
          {
            id: 5,
            user_id: 1,
            kind: 'feed_item',
            unit_id: 10,
            reaction: 'interested',
            created_at: '2026-12-11T10:06:00Z',
            updated_at: null,
          },
        ]),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));
    await store.dispatch(loadFeedPage({ reset: true }));

    const state = store.getState().feed;
    expect(state.items).toHaveLength(1);
    expect(state.hasMore).toBe(true);
    expect(state.bookmarkedKeys['feed_item:10']).toBe(true);
    expect(state.reactionsByKey['feed_item:10']).toBe('interested');
  });

  it('rolls back bookmark and reaction on API error and shows toast', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Server error' }, 500))
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Server error' }, 500));

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));

    await store.dispatch(
      toggleBookmark({ targetType: 'feed_item', targetId: 10 }),
    );
    expect(store.getState().feed.bookmarkedKeys['feed_item:10']).toBe(false);
    expect(store.getState().ui.toast?.message).toBe(
      'Не удалось обновить избранное',
    );

    await store.dispatch(
      toggleReaction({
        targetType: 'feed_item',
        targetId: 10,
        reaction: 'interested',
      }),
    );
    expect(store.getState().feed.reactionsByKey['feed_item:10']).toBeUndefined();
    expect(store.getState().ui.toast?.message).toBe(
      'Не удалось сохранить реакцию',
    );
  });

  it('resets status cleanly without UI error when loadFeedPage is aborted', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockImplementationOnce(
        (config) =>
          new Promise((_resolve, reject) => {
            const signal =
              config.signal instanceof AbortSignal ? config.signal : undefined;
            signal?.addEventListener('abort', () => {
              reject(axiosCanceledError());
            });
          }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));

    const pending = store.dispatch(loadFeedPage({ reset: true }));
    expect(store.getState().feed.status).toBe('loading');

    // Duplicate in-flight call should be skipped by condition
    const duplicate = store.dispatch(loadFeedPage({ reset: true }));
    expect(requestMock).toHaveBeenCalledTimes(2);
    await duplicate;

    pending.abort();
    await pending;

    expect(store.getState().feed.status).toBe('idle');
    expect(store.getState().feed.error).toBeNull();
  });

  it('keeps succeeded status when loadMore is aborted and skips loadMore when hasMore is false', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          items: [
            {
              id: 10,
              title: 'Пост 1',
              summary: 'Кратко',
              published_at: '2026-12-11T10:00:00Z',
              source: { id: 1, name: 'Habr', type: 'habr' },
              original_url: 'https://habr.com/ru/articles/10/',
              is_cluster: false,
              cluster_id: null,
              items_count: 1,
              related_sources: [],
              preview_image: null,
            },
          ],
          total: 2,
          limit: 20,
          offset: 0,
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
      )
      .mockResolvedValueOnce(axiosResponse([]))
      .mockImplementationOnce(
        (config) =>
          new Promise((_resolve, reject) => {
            const signal =
              config.signal instanceof AbortSignal ? config.signal : undefined;
            signal?.addEventListener('abort', () => {
              reject(axiosCanceledError());
            });
          }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));
    await store.dispatch(loadFeedPage({ reset: true }));
    expect(store.getState().feed.status).toBe('succeeded');
    expect(store.getState().feed.hasMore).toBe(true);

    const loadMorePromise = store.dispatch(loadFeedPage());
    expect(store.getState().feed.status).toBe('loadingMore');
    loadMorePromise.abort();
    await loadMorePromise;

    expect(store.getState().feed.status).toBe('succeeded');
    expect(store.getState().feed.error).toBeNull();

    // Load second (final) page so hasMore becomes false
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          items: [
            {
              id: 11,
              title: 'Пост 2',
              summary: 'Кратко',
              published_at: '2026-12-11T09:00:00Z',
              source: { id: 1, name: 'Habr', type: 'habr' },
              original_url: 'https://habr.com/ru/articles/11/',
              is_cluster: false,
              cluster_id: null,
              items_count: 1,
              related_sources: [],
              preview_image: null,
            },
          ],
          total: 2,
          limit: 20,
          offset: 1,
        }),
      )
      .mockResolvedValueOnce(axiosResponse([]));

    await store.dispatch(loadFeedPage());
    expect(store.getState().feed.hasMore).toBe(false);

    const callsBefore = requestMock.mock.calls.length;
    await store.dispatch(loadFeedPage());
    expect(requestMock.mock.calls.length).toBe(callsBefore);
  });

  it('resets detailStatus cleanly without UI error when loadItemDetail is aborted', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockImplementationOnce(
        (config) =>
          new Promise((_resolve, reject) => {
            const signal =
              config.signal instanceof AbortSignal ? config.signal : undefined;
            signal?.addEventListener('abort', () => {
              reject(axiosCanceledError());
            });
          }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));

    const pending = store.dispatch(loadItemDetail(42));
    expect(store.getState().feed.detailStatus[42]).toBe('loading');

    // Duplicate in-flight detail load for same id should be skipped by condition
    const duplicate = store.dispatch(loadItemDetail(42));
    expect(requestMock).toHaveBeenCalledTimes(2);
    await duplicate;

    pending.abort();
    await pending;

    expect(store.getState().feed.detailStatus[42]).toBe('idle');
    expect(store.getState().feed.detailError[42]).toBeNull();
  });

  it('propagates signal to secondary hydration calls and aborts cleanly during hydration', async () => {
    const seenSignals: Array<AbortSignal | undefined> = [];
    let hydrationStartedResolve: (() => void) | undefined;
    const hydrationStarted = new Promise<void>((resolve) => {
      hydrationStartedResolve = resolve;
    });

    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockImplementationOnce((config) => {
        const signal =
          config.signal instanceof AbortSignal ? config.signal : undefined;
        seenSignals.push(signal);
        return Promise.resolve(
          axiosResponse({
            items: [
              {
                id: 10,
                title: 'Пост 1',
                summary: 'Кратко',
                published_at: '2026-12-11T10:00:00Z',
                source: { id: 1, name: 'Habr', type: 'habr' },
                original_url: 'https://habr.com/ru/articles/10/',
                is_cluster: false,
                cluster_id: null,
                items_count: 1,
                related_sources: [],
                preview_image: null,
              },
            ],
            total: 1,
            limit: 20,
            offset: 0,
          }),
        );
      })
      .mockImplementation((config) => {
        const signal =
          config.signal instanceof AbortSignal ? config.signal : undefined;
        seenSignals.push(signal);
        if (seenSignals.length >= 3) {
          hydrationStartedResolve?.();
        }
        return new Promise((_resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(axiosCanceledError());
          });
        });
      });

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));

    const pending = store.dispatch(loadFeedPage({ reset: true }));
    await hydrationStarted;

    // fetchFeed + fetchFavorites + fetchFeedbackBatch(feed_item) all received the same signal
    expect(seenSignals.length).toBe(3);
    expect(seenSignals[0]).toBeInstanceOf(AbortSignal);
    expect(seenSignals[1]).toBe(seenSignals[0]);
    expect(seenSignals[2]).toBe(seenSignals[0]);

    pending.abort();
    await pending;

    expect(seenSignals[0]?.aborted).toBe(true);
    expect(store.getState().feed.status).toBe('idle');
    expect(store.getState().feed.items).toHaveLength(0);
    expect(store.getState().feed.error).toBeNull();
  });

  it('ignores stale aborted rejected actions when a newer request is already in-flight', async () => {
    let resolveSecondFeed: ((res: AxiosResponse<unknown>) => void) | undefined;
    let resolveSecondDetail: ((res: AxiosResponse<unknown>) => void) | undefined;

    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      // Feed req1 (will be aborted)
      .mockImplementationOnce(
        (config) =>
          new Promise((_resolve, reject) => {
            const signal =
              config.signal instanceof AbortSignal ? config.signal : undefined;
            signal?.addEventListener('abort', () => {
              reject(axiosCanceledError());
            });
          }),
      )
      // Feed req2 (supersedes req1 synchronously right after abort)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSecondFeed = resolve;
          }),
      )
      .mockResolvedValueOnce(
        axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
      )
      .mockResolvedValueOnce(axiosResponse([]))
      // Detail req1 (will be aborted)
      .mockImplementationOnce(
        (config) =>
          new Promise((_resolve, reject) => {
            const signal =
              config.signal instanceof AbortSignal ? config.signal : undefined;
            signal?.addEventListener('abort', () => {
              reject(axiosCanceledError());
            });
          }),
      )
      // Detail req2 (supersedes req1 synchronously right after abort)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSecondDetail = resolve;
          }),
      )
      .mockResolvedValueOnce(axiosResponse([]));

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));

    // Simulate StrictMode sequence for loadFeedPage: req1 -> abort -> req2 synchronously
    const feedReq1 = store.dispatch(loadFeedPage({ reset: true }));
    feedReq1.abort();
    const feedReq2 = store.dispatch(loadFeedPage({ reset: true }));

    // Let req1's aborted rejection flush while req2 is still pending
    await feedReq1;
    expect(store.getState().feed.status).toBe('loading');
    expect(store.getState().feed.error).toBeNull();

    resolveSecondFeed?.(
      axiosResponse({
        items: [
          {
            id: 77,
            title: 'Свежий пост',
            summary: 'Кратко',
            published_at: '2026-12-11T10:00:00Z',
            source: { id: 1, name: 'Habr', type: 'habr' },
            original_url: 'https://habr.com/ru/articles/77/',
            is_cluster: false,
            cluster_id: null,
            items_count: 1,
            related_sources: [],
            preview_image: null,
          },
        ],
        total: 1,
        limit: 20,
        offset: 0,
      }),
    );
    await feedReq2;

    expect(store.getState().feed.status).toBe('succeeded');
    expect(store.getState().feed.items[0]?.id).toBe(77);

    // Same StrictMode sequence for loadItemDetail
    const detailReq1 = store.dispatch(loadItemDetail(77));
    detailReq1.abort();
    const detailReq2 = store.dispatch(loadItemDetail(77));

    await detailReq1;
    expect(store.getState().feed.detailStatus[77]).toBe('loading');
    expect(store.getState().feed.detailError[77]).toBeNull();

    resolveSecondDetail?.(
      axiosResponse({
        id: 77,
        title: 'Свежий пост',
        summary: 'Выжимка',
        body_text: 'Текст',
        author: null,
        published_at: '2026-12-11T10:00:00Z',
        original_url: 'https://habr.com/ru/articles/77/',
        source: { id: 1, name: 'Habr', type: 'habr' },
        tags: [],
        extracted_entities: null,
        is_cluster: false,
        cluster_id: null,
        items_count: 1,
        related_items: [],
        images: [],
      }),
    );
    await detailReq2;

    expect(store.getState().feed.detailStatus[77]).toBe('succeeded');
    expect(store.getState().feed.detailsById[77]?.title).toBe('Свежий пост');
  });

  it('resets feed state when logoutThunk fulfills', async () => {
    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          items: [
            {
              id: 10,
              title: 'Пост на Habr',
              summary: 'Кратко',
              published_at: '2026-12-11T10:00:00Z',
              source: { id: 1, name: 'Habr', type: 'habr' },
              original_url: 'https://habr.com/ru/articles/10/',
              is_cluster: false,
              cluster_id: null,
              items_count: 1,
              related_sources: [],
              preview_image: null,
            },
          ],
          total: 1,
          limit: 20,
          offset: 0,
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
      )
      .mockResolvedValueOnce(axiosResponse([]))
      .mockResolvedValueOnce(axiosResponse(undefined, 204));

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));
    await store.dispatch(loadFeedPage({ reset: true }));
    expect(store.getState().feed.items).toHaveLength(1);

    await store.dispatch(logoutThunk());
    expect(store.getState().feed.items).toEqual([]);
    expect(store.getState().feed.status).toBe('idle');
    expect(store.getState().feed.bookmarkedKeys).toEqual({});
    expect(store.getState().feed.reactionsByKey).toEqual({});
  });

  it('resets feed state on loginThunk.fulfilled and registerThunk.fulfilled', async () => {
    const store = createAppStore();

    const populateFeed = () => {
      store.dispatch(
        hydrateGuestFeed({
          items: DEMO_FEED_ITEMS,
          detailsById: DEMO_FEED_DETAILS,
          bookmarkedKeys: { 'feed_item:1001': true },
          reactionsByKey: { 'feed_item:1001': 'interested' },
          hiddenIds: { 'feed_item:1002': true },
        }),
      );
      store.dispatch(setFeedQuery('PostgreSQL'));
      store.dispatch(
        setFeedFilters({ sourceTypes: ['habr'], sourceIds: [12] }),
      );
      store.dispatch(
        setBookmarkedKey({
          key: 'feed_item:1003',
          value: true,
        }),
      );
      store.dispatch(
        setReactionKey({
          key: 'feed_item:1003',
          reaction: 'not_interested',
        }),
      );
      store.dispatch(hideItem('feed_item:1003'));
    };

    const expectCleanFeed = () => {
      const state = store.getState().feed;
      expect(state.unfilteredPool).toEqual([]);
      expect(state.items).toEqual([]);
      expect(state.detailsById).toEqual({});
      expect(state.detailStatus).toEqual({});
      expect(state.status).toBe('idle');
      expect(state.query).toBe('');
      expect(state.sourceTypes).toEqual([]);
      expect(state.sourceIds).toEqual([]);
      expect(state.hiddenIds).toEqual({});
      expect(state.bookmarkedKeys).toEqual({});
      expect(state.reactionsByKey).toEqual({});
      expect(state.favoritesHydrated).toBe(false);
      expect(state.offlineCached).toBe(false);
    };

    populateFeed();
    expect(store.getState().feed.unfilteredPool.length).toBeGreaterThan(0);
    expect(store.getState().feed.status).toBe('succeeded');

    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse({
        token: 'tok-login',
        token_type: 'bearer',
        user_id: 1,
        email: 'login@b.ru',
      }),
    );
    await store.dispatch(loginThunk({ email: 'login@b.ru', password: '123' }));
    expectCleanFeed();

    populateFeed();
    expect(store.getState().feed.unfilteredPool.length).toBeGreaterThan(0);

    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          id: 2,
          email: 'reg@b.ru',
          created_at: '2026-12-21T00:00:00Z',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-reg',
          token_type: 'bearer',
          user_id: 2,
          email: 'reg@b.ru',
        }),
      );
    await store.dispatch(
      registerThunk({ email: 'reg@b.ru', password: 'password123' }),
    );
    expectCleanFeed();
  });

  it('does not roll back newer reaction when an earlier concurrent toggleReaction rejects', async () => {
    let rejectFirst!: (err: unknown) => void;
    let resolveSecond!: (res: AxiosResponse<unknown>) => void;

    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((_resolve, reject) => {
            rejectFirst = reject;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSecond = resolve;
          }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));

    const first = store.dispatch(
      toggleReaction({
        targetType: 'feed_item',
        targetId: 10,
        reaction: 'interested',
      }),
    );
    const second = store.dispatch(
      toggleReaction({
        targetType: 'feed_item',
        targetId: 10,
        reaction: 'not_interested',
      }),
    );

    expect(store.getState().feed.reactionsByKey['feed_item:10']).toBe(
      'not_interested',
    );

    resolveSecond(
      axiosResponse({
        id: 2,
        user_id: 1,
        kind: 'feed_item',
        unit_id: 10,
        reaction: 'not_interested',
        created_at: '',
        updated_at: null,
      }),
    );
    await second;

    rejectFirst(axiosHttpError({ detail: 'Server error' }, 500));
    await first;

    expect(store.getState().feed.reactionsByKey['feed_item:10']).toBe(
      'not_interested',
    );
  });

  it.each([502, 503, 504])(
    'falls back to localStorage offline cache on HTTP %i during reset load',
    async (status) => {
      const cachedItems = DEMO_FEED_ITEMS.slice(0, 2);
      saveOfflineFeedCache(cachedItems);

      vi.spyOn(httpClient, 'request')
        .mockResolvedValueOnce(
          axiosResponse({
            token: 'tok-1',
            token_type: 'bearer',
            user_id: 1,
            email: 'a@b.ru',
          }),
        )
        .mockRejectedValueOnce(
          axiosHttpError({ detail: 'Temporary gateway error' }, status),
        );

      const store = createAppStore();
      await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));
      // loginThunk очищает offline-кэш предыдущего пользователя — имитируем уже сохранённый кэш сессии.
      saveOfflineFeedCache(cachedItems);

      await store.dispatch(loadFeedPage({ reset: true }));

      const state = store.getState().feed;
      expect(state.status).toBe('succeeded');
      expect(state.offlineCached).toBe(true);
      expect(state.items).toEqual(cachedItems);
      expect(state.error).toBeNull();
    },
  );

  it('does not use offline cache on HTTP 500 during reset load', async () => {
    const cachedItems = DEMO_FEED_ITEMS.slice(0, 1);

    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockRejectedValueOnce(
        axiosHttpError({ detail: 'Internal Server Error' }, 500),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: '123' }));
    saveOfflineFeedCache(cachedItems);

    await store.dispatch(loadFeedPage({ reset: true }));

    const state = store.getState().feed;
    expect(state.status).toBe('failed');
    expect(state.offlineCached).toBe(false);
    expect(state.items).toEqual([]);
    expect(state.error).toBe('Internal Server Error');
  });
});
