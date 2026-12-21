import type { ReactNode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { Provider } from 'react-redux';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { loadGuestState } from '@/guest/guestStorage';
import { useBookmarkFlow } from '@/hooks/useBookmarkFlow';
import { createAppStore } from '@/store';
import { enterGuestMode, loginThunk } from '@/store/authSlice';
import { setFolders } from '@/store/favoritesSlice';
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
    store.dispatch(enterGuestMode());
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
});
