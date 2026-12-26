import type { ReactNode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { Provider } from 'react-redux';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { loadGuestState } from '@/guest/guestStorage';
import { useBookmarkFlow } from '@/hooks/useBookmarkFlow';
import { createAppStore } from '@/store';
import { enterDemoMode, loginThunk } from '@/store/authSlice';
import { setFolders } from '@/store/favoritesSlice';
import { setBookmarkedKey } from '@/store/feedSlice';
import { runUndoCallback } from '@/store/uiSlice';
import { axiosResponse } from '@/test/httpMock';

function createWrapper(store: ReturnType<typeof createAppStore>) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <Provider store={store}>{children}</Provider>;
  };
}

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
        name: 'Читать позже',
        description: null,
        parent_id: null,
        feed_item_ids: [],
        created_at: '2026-12-01T10:00:00Z',
        updated_at: null,
      },
    ]),
  );
  return store;
}

describe('useBookmarkFlow', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('does not persist a new guest bookmark until save and resets cleanly on close', async () => {
    const store = createAppStore();
    store.dispatch(enterDemoMode());
    const { result } = renderHook(() => useBookmarkFlow(true), {
      wrapper: createWrapper(store),
    });

    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 9001, false);
    });
    expect(result.current.pickerOpen).toBe(true);
    expect(store.getState().feed.bookmarkedKeys['feed_item:9001']).toBeUndefined();
    expect(loadGuestState().bookmarks).toHaveLength(0);

    act(() => {
      result.current.closePicker();
    });
    expect(result.current.pickerOpen).toBe(false);
    expect(loadGuestState().bookmarks).toHaveLength(0);
  });

  it('does not call API before save in auth mode and resets cleanly on close', async () => {
    const requestSpy = vi.spyOn(httpClient, 'request');
    const store = createAuthedStore();
    const { result } = renderHook(() => useBookmarkFlow(false), {
      wrapper: createWrapper(store),
    });

    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 42, false);
    });
    expect(result.current.pickerOpen).toBe(true);
    expect(requestSpy).not.toHaveBeenCalled();

    act(() => {
      result.current.closePicker();
    });
    expect(result.current.pickerOpen).toBe(false);
    expect(requestSpy).not.toHaveBeenCalled();
  });

  it('handles partial failure (create ok, move rejected) by marking bookmarked and retrying with move only', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          id: 77,
          user_id: 1,
          target_type: 'feed_item',
          target_id: 42,
          feed_item_id: 42,
          cluster_id: null,
          folder_id: null,
          folder_name: null,
          note: null,
          created_at: '2026-12-10T10:00:00Z',
          card: {},
        }),
      )
      .mockRejectedValueOnce(new Error('network error'))
      .mockResolvedValueOnce(
        axiosResponse({
          id: 77,
          user_id: 1,
          target_type: 'feed_item',
          target_id: 42,
          feed_item_id: 42,
          cluster_id: null,
          folder_id: 10,
          folder_name: 'Читать позже',
          note: null,
          created_at: '2026-12-10T10:00:00Z',
          card: {},
        }),
      );

    const store = createAuthedStore();
    const { result } = renderHook(() => useBookmarkFlow(false), {
      wrapper: createWrapper(store),
    });

    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 42, false);
    });

    await act(async () => {
      await result.current.handleSelectFolder(10);
    });

    expect(store.getState().feed.bookmarkedKeys['feed_item:42']).toBe(true);
    expect(result.current.pickerOpen).toBe(true);
    expect(store.getState().ui.toast?.tone).toBe('error');

    await act(async () => {
      await result.current.handleSelectFolder(10);
    });

    expect(result.current.pickerOpen).toBe(false);
    expect(store.getState().ui.toast?.tone).toBe('success');
    expect(requestSpy).toHaveBeenCalledTimes(3);
    expect(requestSpy.mock.calls[0]?.[0].method).toBe('POST');
    expect(requestSpy.mock.calls[1]?.[0].method).toBe('PATCH');
    expect(requestSpy.mock.calls[2]?.[0].method).toBe('PATCH');
    expect(requestSpy.mock.calls[2]?.[0].url).toBe('/api/favorites/77');
  });

  it('blocks closePicker while saving and ignores stale response after switching target', async () => {
    let resolveFirstCreate!: (value: unknown) => void;
    vi.spyOn(httpClient, 'request').mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveFirstCreate = resolve;
        }),
    );

    const store = createAuthedStore();
    const { result } = renderHook(() => useBookmarkFlow(false), {
      wrapper: createWrapper(store),
    });

    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 1, false);
    });

    let savePromise!: Promise<void>;
    act(() => {
      savePromise = result.current.handleSelectFolder(10);
    });

    expect(result.current.savingFolder).toBe(true);

    // Attempting to close while saving is ignored
    act(() => {
      result.current.closePicker();
    });
    expect(result.current.pickerOpen).toBe(true);

    // Switching to a different target invalidates the previous session
    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 2, false);
    });
    expect(result.current.pickerOpen).toBe(true);
    expect(result.current.savingFolder).toBe(false);

    // Resolving the invalidated first request must NOT close the new picker or show a stale toast
    await act(async () => {
      resolveFirstCreate(
        axiosResponse({
          id: 88,
          user_id: 1,
          target_type: 'feed_item',
          target_id: 1,
          feed_item_id: 1,
          cluster_id: null,
          folder_id: 10,
          folder_name: 'Читать позже',
          note: null,
          created_at: '2026-12-10T10:00:00Z',
          card: {},
        }),
      );
      await savePromise;
    });

    expect(result.current.pickerOpen).toBe(true);
    expect(store.getState().ui.toast).toBeNull();
    expect(store.getState().feed.bookmarkedKeys['feed_item:1']).toBe(true);
  });

  it('loads favorites when opening picker for an active bookmark, moves via PATCH (not POST), and supports Undo', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          items: [
            {
              id: 501,
              user_id: 1,
              target_type: 'feed_item',
              target_id: 42,
              feed_item_id: 42,
              cluster_id: null,
              folder_id: 10,
              folder_name: 'Читать позже',
              note: null,
              created_at: '2026-12-10T10:00:00Z',
              card: {},
            },
          ],
          total: 1,
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          id: 501,
          user_id: 1,
          target_type: 'feed_item',
          target_id: 42,
          feed_item_id: 42,
          cluster_id: null,
          folder_id: null,
          folder_name: null,
          note: null,
          created_at: '2026-12-10T10:00:00Z',
          card: {},
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          id: 501,
          user_id: 1,
          target_type: 'feed_item',
          target_id: 42,
          feed_item_id: 42,
          cluster_id: null,
          folder_id: 10,
          folder_name: 'Читать позже',
          note: null,
          created_at: '2026-12-10T10:00:00Z',
          card: {},
        }),
      );

    const store = createAuthedStore();
    store.dispatch(setBookmarkedKey({ key: 'feed_item:42', value: true }));

    const { result } = renderHook(() => useBookmarkFlow(false), {
      wrapper: createWrapper(store),
    });

    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 42, true);
    });

    expect(result.current.pickerOpen).toBe(true);
    expect(result.current.isEditMode).toBe(true);
    expect(result.current.selectedFolderId).toBe(10);
    expect(result.current.loadingSelection).toBe(false);
    // Still bookmarked — tapping active bookmark does not remove immediately
    expect(store.getState().feed.bookmarkedKeys['feed_item:42']).toBe(true);

    // Move to "Без папки" (null)
    await act(async () => {
      await result.current.handleSelectFolder(null);
    });

    expect(result.current.pickerOpen).toBe(false);
    expect(requestSpy).toHaveBeenCalledTimes(2);
    expect(requestSpy.mock.calls[0]?.[0].method).toBe('GET');
    expect(requestSpy.mock.calls[1]?.[0].method).toBe('PATCH');
    expect(requestSpy.mock.calls[1]?.[0].url).toBe('/api/favorites/501');
    expect(requestSpy.mock.calls[1]?.[0].data).toEqual({ folder_id: null });
    expect(store.getState().ui.toast?.message).toBe('Перенесено в «Без папки»');
    expect(store.getState().ui.toast?.tone).toBe('undo');

    // Undo restores folder 10 via PATCH
    const undoKey = store.getState().ui.toast?.undoKey;
    expect(undoKey).toBeTruthy();
    await act(async () => {
      if (undoKey) {
        runUndoCallback(undoKey);
      }
      await Promise.resolve();
    });

    expect(requestSpy).toHaveBeenCalledTimes(3);
    expect(requestSpy.mock.calls[2]?.[0].method).toBe('PATCH');
    expect(requestSpy.mock.calls[2]?.[0].data).toEqual({ folder_id: 10 });
  });

  it('closes without network request when saving the same folder in edit mode, and removes with Undo via handleRemoveBookmark', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          items: [
            {
              id: 600,
              user_id: 1,
              target_type: 'feed_item',
              target_id: 77,
              feed_item_id: 77,
              cluster_id: null,
              folder_id: 10,
              folder_name: 'Читать позже',
              note: null,
              created_at: '2026-12-10T10:00:00Z',
              card: {},
            },
          ],
          total: 1,
        }),
      )
      .mockResolvedValueOnce(axiosResponse(undefined, 204))
      .mockResolvedValueOnce(
        axiosResponse({
          id: 601,
          user_id: 1,
          target_type: 'feed_item',
          target_id: 77,
          feed_item_id: 77,
          cluster_id: null,
          folder_id: 10,
          folder_name: 'Читать позже',
          note: null,
          created_at: '2026-12-10T10:00:00Z',
          card: {},
        }),
      );

    const store = createAuthedStore();
    store.dispatch(setBookmarkedKey({ key: 'feed_item:77', value: true }));

    const { result } = renderHook(() => useBookmarkFlow(false), {
      wrapper: createWrapper(store),
    });

    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 77, true);
    });
    expect(requestSpy).toHaveBeenCalledTimes(1);

    // Same folder (10) -> no-op, closes picker without PATCH
    await act(async () => {
      await result.current.handleSelectFolder(10);
    });
    expect(result.current.pickerOpen).toBe(false);
    expect(requestSpy).toHaveBeenCalledTimes(1);

    // Reopen and remove bookmark via sheet button
    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 77, true);
    });
    await act(async () => {
      await result.current.handleRemoveBookmark();
    });

    expect(result.current.pickerOpen).toBe(false);
    expect(store.getState().feed.bookmarkedKeys['feed_item:77']).toBe(false);
    expect(requestSpy.mock.calls[1]?.[0].method).toBe('DELETE');
    expect(store.getState().ui.toast?.message).toBe('Материал убран из избранного');

    // Undo restores bookmark in folder 10
    const undoKey = store.getState().ui.toast?.undoKey;
    expect(undoKey).toBeTruthy();
    await act(async () => {
      if (undoKey) {
        runUndoCallback(undoKey);
      }
      await Promise.resolve();
    });

    expect(store.getState().feed.bookmarkedKeys['feed_item:77']).toBe(true);
    expect(requestSpy.mock.calls[2]?.[0].method).toBe('POST');
    expect(requestSpy.mock.calls[2]?.[0].data).toEqual({
      target_type: 'feed_item',
      target_id: 77,
      folder_id: 10,
    });
  });

  it('blocks handleRemoveBookmark while loadFavoritesThunk is in flight', async () => {
    let resolveLoad!: (value: unknown) => void;
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveLoad = resolve;
        }),
    );

    const store = createAuthedStore();
    store.dispatch(setBookmarkedKey({ key: 'feed_item:99', value: true }));

    const { result } = renderHook(() => useBookmarkFlow(false), {
      wrapper: createWrapper(store),
    });

    let togglePromise!: Promise<void>;
    act(() => {
      togglePromise = result.current.handleToggleBookmark('feed_item', 99, true);
    });

    expect(result.current.loadingSelection).toBe(true);

    // Must be ignored while loadFavoritesThunk is pending
    await act(async () => {
      await result.current.handleRemoveBookmark();
    });
    expect(requestSpy).toHaveBeenCalledTimes(1);
    expect(store.getState().feed.bookmarkedKeys['feed_item:99']).toBe(true);

    await act(async () => {
      resolveLoad(axiosResponse({ items: [], total: 0 }));
      await togglePromise;
    });
    expect(result.current.loadingSelection).toBe(false);
  });

  it('shows error toast when loadFavoritesThunk fails and does not treat selecting Без папки as a no-op', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockRejectedValueOnce(new Error('network error'))
      .mockResolvedValueOnce(
        axiosResponse({
          id: 700,
          user_id: 1,
          target_type: 'feed_item',
          target_id: 55,
          feed_item_id: 55,
          cluster_id: null,
          folder_id: null,
          folder_name: null,
          note: null,
          created_at: '2026-12-10T10:00:00Z',
          card: {},
        }),
      );

    const store = createAuthedStore();
    store.dispatch(setBookmarkedKey({ key: 'feed_item:55', value: true }));

    const { result } = renderHook(() => useBookmarkFlow(false), {
      wrapper: createWrapper(store),
    });

    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 55, true);
    });

    expect(store.getState().ui.toast?.tone).toBe('error');
    expect(result.current.pickerOpen).toBe(true);
    expect(result.current.loadingSelection).toBe(false);

    // Selecting null ("Без папки") must NOT be skipped as a false no-op
    await act(async () => {
      await result.current.handleSelectFolder(null);
    });

    expect(requestSpy).toHaveBeenCalledTimes(2);
    expect(requestSpy.mock.calls[1]?.[0].method).toBe('POST');
    expect(result.current.pickerOpen).toBe(false);
  });

  it('creates a new folder and saves with exact folder name in toast (auth new save and move + Undo)', async () => {
    const favoriteInArch = {
      id: 801,
      user_id: 1,
      target_type: 'feed_item' as const,
      target_id: 42,
      feed_item_id: 42,
      cluster_id: null,
      folder_id: 99,
      folder_name: 'Архитектура',
      note: null,
      created_at: '2026-12-10T10:00:00Z',
      card: {},
    };

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      // 1. POST create folder
      .mockResolvedValueOnce(
        axiosResponse({
          id: 99,
          user_id: 1,
          name: 'Архитектура',
          description: null,
          parent_id: null,
          feed_item_ids: [],
          created_at: '2026-12-10T10:00:00Z',
          updated_at: null,
        }),
      )
      // 2. POST create favorite in new folder 99
      .mockResolvedValueOnce(axiosResponse(favoriteInArch))
      // 3. GET favorites when reopening active bookmark before favoritesLoaded is true
      .mockResolvedValueOnce(
        axiosResponse({
          items: [favoriteInArch],
          total: 1,
        }),
      )
      // 4. POST create second folder for move
      .mockResolvedValueOnce(
        axiosResponse({
          id: 100,
          user_id: 1,
          name: 'Базы данных',
          description: null,
          parent_id: null,
          feed_item_ids: [],
          created_at: '2026-12-10T10:01:00Z',
          updated_at: null,
        }),
      )
      // 5. PATCH move favorite 801 to folder 100
      .mockResolvedValueOnce(
        axiosResponse({
          ...favoriteInArch,
          folder_id: 100,
          folder_name: 'Базы данных',
        }),
      )
      // 6. PATCH undo back to folder 99
      .mockResolvedValueOnce(axiosResponse(favoriteInArch));

    const store = createAuthedStore();
    const { result } = renderHook(() => useBookmarkFlow(false), {
      wrapper: createWrapper(store),
    });

    // New save into freshly created folder (call handleSelectFolder immediately in same act with created.name)
    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 42, false);
    });
    await act(async () => {
      const created = await result.current.handleCreateFolder({
        name: 'Архитектура',
        description: null,
      });
      await result.current.handleSelectFolder(created.id, created.name);
    });

    expect(result.current.pickerOpen).toBe(false);
    expect(store.getState().ui.toast?.message).toBe('Сохранено в «Архитектура»');
    expect(store.getState().ui.toast?.tone).toBe('success');

    // Move existing bookmark into another freshly created folder + Undo
    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 42, true);
    });
    await act(async () => {
      const created = await result.current.handleCreateFolder({
        name: 'Базы данных',
        description: null,
      });
      await result.current.handleSelectFolder(created.id, created.name);
    });

    expect(result.current.pickerOpen).toBe(false);
    expect(store.getState().ui.toast?.message).toBe('Перенесено в «Базы данных»');
    expect(store.getState().ui.toast?.tone).toBe('undo');

    const undoKey = store.getState().ui.toast?.undoKey;
    expect(undoKey).toBeTruthy();
    await act(async () => {
      if (undoKey) {
        runUndoCallback(undoKey);
      }
      await Promise.resolve();
    });

    expect(requestSpy).toHaveBeenCalledTimes(6);
    expect(requestSpy.mock.calls[5]?.[0].method).toBe('PATCH');
    expect(requestSpy.mock.calls[5]?.[0].data).toEqual({ folder_id: 99 });
  });

  it('creates a new guest folder and saves/moves with exact folder name in toast + Undo (demo mode)', async () => {
    const store = createAppStore();
    store.dispatch(enterDemoMode());
    const { result } = renderHook(() => useBookmarkFlow(true), {
      wrapper: createWrapper(store),
    });

    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 9001, false);
    });
    let firstFolderId = 0;
    await act(async () => {
      const created = await result.current.handleCreateFolder({
        name: 'На выходные',
        description: null,
      });
      firstFolderId = created.id;
      await result.current.handleSelectFolder(created.id, created.name);
    });

    expect(result.current.pickerOpen).toBe(false);
    expect(store.getState().ui.toast?.message).toBe('Сохранено в «На выходные»');
    expect(loadGuestState().bookmarks[0]?.folderId).toBe(firstFolderId);

    // Move to a second freshly created guest folder + Undo
    await act(async () => {
      await result.current.handleToggleBookmark('feed_item', 9001, true);
    });
    await act(async () => {
      const created = await result.current.handleCreateFolder({
        name: 'Прочитать срочно',
        description: null,
      });
      await result.current.handleSelectFolder(created.id, created.name);
    });

    expect(store.getState().ui.toast?.message).toBe(
      'Перенесено в «Прочитать срочно»',
    );
    expect(store.getState().ui.toast?.tone).toBe('undo');

    const undoKey = store.getState().ui.toast?.undoKey;
    expect(undoKey).toBeTruthy();
    act(() => {
      if (undoKey) {
        runUndoCallback(undoKey);
      }
    });
    expect(loadGuestState().bookmarks[0]?.folderId).toBe(firstFolderId);
  });
});
