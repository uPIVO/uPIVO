import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { saveGuestState, loadGuestState } from '@/guest/guestStorage';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';
import {
  checkSessionThunk,
  enterDemoMode,
  GUEST_EXPIRED_NOTICE,
  loginThunk,
  registerThunk,
} from '../authSlice';
import { setLiveGuestHint } from '@/guest/guestStorage';
import { setDigests, setDigestSettings, setFavoriteDigests } from '../digestsSlice';
import { setFavorites, setFolders } from '../favoritesSlice';
import { createAppStore } from '../index';
import {
  selectActiveFeedFiltersCount,
  selectGuestExpiredNotice,
  selectIsDemoMode,
} from '../selectors';
import { setFeedFilters } from '../feedSlice';
import { setInterests } from '../interestsSlice';
import { checkSourceThunk, setSourceCooldown, setSources } from '../sourcesSlice';
import {
  clearToast,
  registerUndoCallback,
  runUndoCallback,
  setFontSizePx,
  showToast,
} from '../uiSlice';

describe('Batch 0 Redux slices', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('sets demo mode when checkSession returns 401 for demo visitor', async () => {
    saveGuestState({ ...loadGuestState(), demoMode: true });
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError({ detail: 'Unauthorized' }, 401),
    );

    const store = createAppStore();
    await store.dispatch(checkSessionThunk());

    expect(selectIsDemoMode(store.getState())).toBe(true);
    expect(store.getState().auth.mode).toBe('demo');
  });

  it('sets guestExpiredNotice and unauthenticated mode when checkSession returns 401 with live guest hint', async () => {
    setLiveGuestHint();
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError({ detail: 'Unauthorized' }, 401),
    );

    const store = createAppStore();
    await store.dispatch(checkSessionThunk());

    expect(selectIsDemoMode(store.getState())).toBe(false);
    expect(store.getState().auth.mode).toBe('unauthenticated');
    expect(selectGuestExpiredNotice(store.getState())).toBe(
      GUEST_EXPIRED_NOTICE,
    );
  });

  it('enterDemoMode and active feed filters selector work cleanly', () => {
    const store = createAppStore();
    store.dispatch(enterDemoMode());
    expect(selectIsDemoMode(store.getState())).toBe(true);

    store.dispatch(
      setFeedFilters({ sourceTypes: ['telegram', 'habr'], sourceIds: [12] }),
    );
    expect(selectActiveFeedFiltersCount(store.getState())).toBe(3);
  });

  it('stores cooldown timestamp when source check returns 429', async () => {
    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockRejectedValueOnce(
        axiosHttpError({ detail: 'Cooldown', retry_after_seconds: 55 }, 429),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: 'pw' }));
    const before = Date.now();
    await store.dispatch(checkSourceThunk(9));
    const until = store.getState().sources.checkCooldownUntil[9] ?? 0;

    expect(until).toBeGreaterThanOrEqual(before + 54 * 1000);
  });

  it('supports undo toast callbacks and persists reading font size', () => {
    const store = createAppStore();
    const undoFn = vi.fn();
    const undoKey = registerUndoCallback(undoFn);

    store.dispatch(
      showToast({
        message: 'Материал убран',
        tone: 'undo',
        undoLabel: 'Отменить',
        undoKey,
      }),
    );

    expect(store.getState().ui.toast?.tone).toBe('undo');
    expect(runUndoCallback(undoKey)).toBe(true);
    expect(undoFn).toHaveBeenCalledTimes(1);
    store.dispatch(clearToast());
    expect(store.getState().ui.toast).toBeNull();

    store.dispatch(setFontSizePx(18));
    expect(store.getState().ui.fontSizePx).toBe(18);
  });

  it('resets digests, favorites, sources, and interests on loginThunk.fulfilled and registerThunk.fulfilled', async () => {
    const store = createAppStore();

    const populateSlices = () => {
      store.dispatch(
        setDigests([
          {
            id: 1,
            user_id: 1,
            type: 'general',
            title: 'Дайджест',
            display_title: 'Дайджест',
            topic: null,
            preview: 'Кратко',
            teaser: 'Кратко',
            reading_time_minutes: 3,
            period_start: '2026-12-20T00:00:00Z',
            period_end: '2026-12-21T00:00:00Z',
            items_count: 2,
            is_favorite: false,
            folder_id: null,
            created_at: '2026-12-21T00:00:00Z',
          },
        ]),
      );
      store.dispatch(setFavoriteDigests([]));
      store.dispatch(
        setDigestSettings({
          user_id: 1,
          period_hours: 24,
          max_items: 10,
          default_type: 'general',
          schedule_time: '09:00',
          source_ids: null,
          updated_at: '2026-12-21T00:00:00Z',
        }),
      );
      store.dispatch(
        setFavorites([
          {
            id: 10,
            user_id: 1,
            target_type: 'feed_item',
            target_id: 100,
            feed_item_id: 100,
            cluster_id: null,
            folder_id: null,
            folder_name: null,
            note: null,
            created_at: '2026-12-21T00:00:00Z',
            card: {
              id: 100,
              title: 'Статья',
              summary: 'Кратко',
              published_at: '2026-12-21T00:00:00Z',
              source: { id: 30, name: 'Habr', type: 'habr' },
              original_url: 'https://habr.com/ru/articles/100/',
              is_cluster: false,
              cluster_id: null,
              items_count: 1,
              related_sources: [],
              preview_image: null,
            },
          },
        ]),
      );
      store.dispatch(
        setFolders([
          {
            id: 20,
            user_id: 1,
            name: 'Прочитать',
            description: null,
            parent_id: null,
            feed_item_ids: [100],
            created_at: '2026-12-21T00:00:00Z',
            updated_at: null,
          },
        ]),
      );
      store.dispatch(
        setSources([
          {
            id: 30,
            user_id: 1,
            source_id: 30,
            enabled: true,
            type: 'habr',
            name: 'Habr',
            canonical_url: 'https://habr.com/ru/rss/',
            external_id: null,
            created_at: '2026-12-21T00:00:00Z',
            status: 'active',
          },
        ]),
      );
      store.dispatch(
        setSourceCooldown({ sourceId: 30, untilMs: Date.now() + 60_000 }),
      );
      store.dispatch(
        setInterests([
          {
            id: 40,
            user_id: 1,
            text: 'TypeScript',
            created_at: '2026-12-21T00:00:00Z',
            updated_at: null,
          },
        ]),
      );
    };

    const expectSlicesReset = () => {
      const state = store.getState();
      expect(state.digests.items).toEqual([]);
      expect(state.digests.favoriteItems).toEqual([]);
      expect(state.digests.favoritesLoaded).toBe(false);
      expect(state.digests.detailsById).toEqual({});
      expect(state.digests.activeDigest).toBeNull();
      expect(state.digests.settings).toBeNull();

      expect(state.favorites.items).toEqual([]);
      expect(state.favorites.folders).toEqual([]);
      expect(state.favorites.loaded).toBe(false);
      expect(state.favorites.foldersLoaded).toBe(false);

      expect(state.sources.items).toEqual([]);
      expect(state.sources.checkCooldownUntil).toEqual({});

      expect(state.interests.items).toEqual([]);
    };

    populateSlices();
    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse({
        token: 'tok-login',
        token_type: 'bearer',
        user_id: 1,
        email: 'login@e.ru',
      }),
    );
    await store.dispatch(loginThunk({ email: 'login@e.ru', password: 'pw' }));
    expectSlicesReset();

    populateSlices();
    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          id: 2,
          email: 'reg@e.ru',
          created_at: '2026-12-21T00:00:00Z',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-reg',
          token_type: 'bearer',
          user_id: 2,
          email: 'reg@e.ru',
        }),
      );
    await store.dispatch(
      registerThunk({ email: 'reg@e.ru', password: 'password123' }),
    );
    expectSlicesReset();
  });
});
