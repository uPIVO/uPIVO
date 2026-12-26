import type { ReactNode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { Provider } from 'react-redux';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { useSavedBookmarkPicker } from '@/hooks/useSavedBookmarkPicker';
import { createAppStore } from '@/store';
import { loginThunk } from '@/store/authSlice';
import { setFavoriteDigests } from '@/store/digestsSlice';
import { setFavorites, setFolders } from '@/store/favoritesSlice';
import { runUndoCallback } from '@/store/uiSlice';
import { axiosResponse } from '@/test/httpMock';
import type { DigestListItem, FavoriteItemResponse } from '@/types/api';

function createWrapper(store: ReturnType<typeof createAppStore>) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <Provider store={store}>{children}</Provider>;
  };
}

const SAMPLE_FAVORITE: FavoriteItemResponse = {
  id: 301,
  user_id: 1,
  target_type: 'feed_item',
  target_id: 88,
  feed_item_id: 88,
  cluster_id: null,
  folder_id: 10,
  folder_name: 'Папка А',
  note: null,
  created_at: '2026-12-10T10:00:00Z',
  card: {
    id: 88,
    title: 'Статья про индексы',
    summary: 'Краткое описание',
    published_at: '2026-12-10T09:00:00Z',
    source: { id: 1, name: 'Habr', type: 'habr' },
    original_url: 'https://habr.com/ru/articles/88/',
    is_cluster: false,
    cluster_id: null,
    items_count: 1,
    related_sources: [],
    preview_image: null,
  },
};

const SAMPLE_DIGEST: DigestListItem = {
  id: 401,
  user_id: 1,
  type: 'general',
  title: 'Вечерний выпуск',
  display_title: 'Вечерний выпуск',
  topic: null,
  preview: 'Главное за день',
  teaser: 'Главное за день',
  reading_time_minutes: 3,
  period_start: '2026-12-09T10:00:00Z',
  period_end: '2026-12-10T10:00:00Z',
  items_count: 4,
  is_favorite: true,
  folder_id: 10,
  created_at: '2026-12-10T10:00:00Z',
};

function createAuthedStore() {
  const store = createAppStore();
  store.dispatch({
    type: loginThunk.fulfilled.type,
    payload: { userId: 1, email: 'u@e.ru' },
  });
  store.dispatch(
    setFolders([
      {
        id: 10,
        user_id: 1,
        name: 'Папка А',
        description: null,
        parent_id: null,
        feed_item_ids: [88],
        created_at: '2026-12-01T10:00:00Z',
        updated_at: null,
      },
      {
        id: 20,
        user_id: 1,
        name: 'Папка Б',
        description: null,
        parent_id: null,
        feed_item_ids: [],
        created_at: '2026-12-01T10:00:00Z',
        updated_at: null,
      },
    ]),
  );
  store.dispatch(setFavorites([SAMPLE_FAVORITE]));
  store.dispatch(setFavoriteDigests([SAMPLE_DIGEST]));
  return store;
}

describe('useSavedBookmarkPicker (auth mode)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('moves an article to another folder with Undo and keeps sheet open on move error', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockRejectedValueOnce(new Error('network error'))
      .mockResolvedValueOnce(
        axiosResponse({
          ...SAMPLE_FAVORITE,
          folder_id: 20,
          folder_name: 'Папка Б',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          ...SAMPLE_FAVORITE,
          folder_id: 10,
          folder_name: 'Папка А',
        }),
      );

    const store = createAuthedStore();
    const { result } = renderHook(() => useSavedBookmarkPicker(false), {
      wrapper: createWrapper(store),
    });

    act(() => {
      result.current.openArticlePicker(SAMPLE_FAVORITE);
    });
    expect(result.current.pickerOpen).toBe(true);
    expect(result.current.selectedFolderId).toBe(10);

    // Failed move keeps picker open and shows error toast
    await act(async () => {
      await result.current.handleSelectFolder(20);
    });
    expect(result.current.pickerOpen).toBe(true);
    expect(store.getState().ui.toast?.tone).toBe('error');

    // Retry succeeds
    await act(async () => {
      await result.current.handleSelectFolder(20);
    });
    expect(result.current.pickerOpen).toBe(false);
    expect(store.getState().favorites.items[0]?.folder_id).toBe(20);
    expect(store.getState().ui.toast?.message).toBe('Перенесено в «Папка Б»');

    // Undo restores folder 10
    const undoKey = store.getState().ui.toast?.undoKey;
    expect(undoKey).toBeTruthy();
    await act(async () => {
      if (undoKey) {
        runUndoCallback(undoKey);
      }
      await Promise.resolve();
    });
    expect(store.getState().favorites.items[0]?.folder_id).toBe(10);
    expect(requestSpy).toHaveBeenCalledTimes(3);
  });

  it('removes an article with Undo and rolls back digest remove Undo on rejection', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      // Article delete -> ok
      .mockResolvedValueOnce(axiosResponse(undefined, 204))
      // Article undo create -> ok
      .mockResolvedValueOnce(axiosResponse(SAMPLE_FAVORITE))
      // Digest remove -> ok
      .mockResolvedValueOnce(
        axiosResponse({ id: 401, is_favorite: false, folder_id: null }),
      )
      // Digest undo restore -> rejected
      .mockRejectedValueOnce(new Error('network error'));

    const store = createAuthedStore();
    const { result } = renderHook(() => useSavedBookmarkPicker(false), {
      wrapper: createWrapper(store),
    });

    // Remove article and undo
    act(() => {
      result.current.openArticlePicker(SAMPLE_FAVORITE);
    });
    await act(async () => {
      await result.current.handleRemove();
    });
    expect(result.current.pickerOpen).toBe(false);
    expect(store.getState().favorites.items).toHaveLength(0);
    expect(store.getState().feed.bookmarkedKeys['feed_item:88']).toBe(false);

    const articleUndoKey = store.getState().ui.toast?.undoKey;
    expect(articleUndoKey).toBeTruthy();
    await act(async () => {
      if (articleUndoKey) {
        runUndoCallback(articleUndoKey);
      }
      await Promise.resolve();
    });
    expect(store.getState().favorites.items).toHaveLength(1);
    expect(store.getState().feed.bookmarkedKeys['feed_item:88']).toBe(true);

    // Remove digest and trigger failing Undo -> store must roll back to removed + error toast
    act(() => {
      result.current.openDigestPicker(SAMPLE_DIGEST);
    });
    await act(async () => {
      await result.current.handleRemove();
    });
    expect(store.getState().digests.favoriteItems).toHaveLength(0);

    const digestUndoKey = store.getState().ui.toast?.undoKey;
    expect(digestUndoKey).toBeTruthy();
    await act(async () => {
      if (digestUndoKey) {
        runUndoCallback(digestUndoKey);
      }
      await Promise.resolve();
    });

    expect(store.getState().digests.favoriteItems).toHaveLength(0);
    expect(store.getState().ui.toast?.tone).toBe('error');
    expect(store.getState().ui.toast?.message).toBe(
      'Не удалось восстановить дайджест в избранном',
    );
    expect(requestSpy).toHaveBeenCalledTimes(4);
  });

  it('creates a new folder and immediately moves saved article into it with exact folder name and Undo', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      // POST create folder
      .mockResolvedValueOnce(
        axiosResponse({
          id: 30,
          user_id: 1,
          name: 'Новая тема',
          description: null,
          parent_id: null,
          feed_item_ids: [],
          created_at: '2026-12-10T10:05:00Z',
          updated_at: null,
        }),
      )
      // PATCH move favorite 301 to folder 30
      .mockResolvedValueOnce(
        axiosResponse({
          ...SAMPLE_FAVORITE,
          folder_id: 30,
          folder_name: 'Новая тема',
        }),
      )
      // PATCH undo back to folder 10
      .mockResolvedValueOnce(
        axiosResponse({
          ...SAMPLE_FAVORITE,
          folder_id: 10,
          folder_name: 'Папка А',
        }),
      );

    const store = createAuthedStore();
    const { result } = renderHook(() => useSavedBookmarkPicker(false), {
      wrapper: createWrapper(store),
    });

    act(() => {
      result.current.openArticlePicker(SAMPLE_FAVORITE);
    });

    await act(async () => {
      const created = await result.current.handleCreateFolder({
        name: 'Новая тема',
        description: null,
      });
      await result.current.handleSelectFolder(created.id, created.name);
    });

    expect(result.current.pickerOpen).toBe(false);
    expect(store.getState().favorites.items[0]?.folder_id).toBe(30);
    expect(store.getState().ui.toast?.message).toBe('Перенесено в «Новая тема»');

    const undoKey = store.getState().ui.toast?.undoKey;
    expect(undoKey).toBeTruthy();
    await act(async () => {
      if (undoKey) {
        runUndoCallback(undoKey);
      }
      await Promise.resolve();
    });

    expect(store.getState().favorites.items[0]?.folder_id).toBe(10);
    expect(requestSpy).toHaveBeenCalledTimes(3);
  });
});
