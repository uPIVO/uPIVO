import { beforeEach, describe, expect, it, vi } from 'vitest';
import { configureApiClient } from '../../api/client';
import { loginThunk } from '../authSlice';
import { loadFeedPage, toggleBookmark, toggleReaction } from '../feedSlice';
import { createAppStore } from '../index';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('feedSlice', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
    configureApiClient({
      getToken: () => 'tok-1',
      onUnauthorized: () => {},
    });
  });

  it('loads feed page and hydrates bookmarks and reactions', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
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
        jsonResponse({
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
        jsonResponse([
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
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          token: 'tok-1',
          token_type: 'bearer',
          user_id: 1,
          email: 'a@b.ru',
        }),
      )
      .mockResolvedValueOnce(jsonResponse({ detail: 'Server error' }, 500))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Server error' }, 500));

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
});
