import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { saveGuestState, loadGuestState } from '@/guest/guestStorage';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';
import { checkSessionThunk, enterGuestMode, loginThunk } from '../authSlice';
import { createAppStore } from '../index';
import { selectActiveFeedFiltersCount, selectIsGuestMode } from '../selectors';
import { setFeedFilters } from '../feedSlice';
import { checkSourceThunk } from '../sourcesSlice';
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

  it('sets guest mode when checkSession returns 401 for onboarded guest', async () => {
    saveGuestState({ ...loadGuestState(), onboarded: true });
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError({ detail: 'Unauthorized' }, 401),
    );

    const store = createAppStore();
    await store.dispatch(checkSessionThunk());

    expect(selectIsGuestMode(store.getState())).toBe(true);
    expect(store.getState().auth.mode).toBe('guest');
  });

  it('enterGuestMode and active feed filters selector work cleanly', () => {
    const store = createAppStore();
    store.dispatch(enterGuestMode());
    expect(selectIsGuestMode(store.getState())).toBe(true);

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
});
