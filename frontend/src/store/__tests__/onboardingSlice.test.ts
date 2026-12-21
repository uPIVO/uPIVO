import axios from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';
import type { InitialRunStatusResponse } from '@/types/api';
import {
  deleteAccountThunk,
  enterGuestMode,
  loginThunk,
  logout,
  logoutThunk,
  registerThunk,
  sessionExpired,
} from '../authSlice';
import { createAppStore } from '../index';
import {
  INITIAL_RUN_DISMISSED_STORAGE_KEY,
  buildInitialRunDismissKey,
  completeOnboardingThunk,
  dismissInitialRunBanner,
  fetchInitialRunStatusThunk,
  retryInitialRunThunk,
} from '../onboardingSlice';
import {
  selectInitialRun,
  selectInitialRunDismissKey,
  selectInitialRunDismissedKey,
  selectIsInitialRunActive,
  selectIsInitialRunBannerDismissed,
  selectOnboardingCompleting,
  selectOnboardingError,
  selectOnboardingFetchStatus,
  selectOnboardingRetrying,
} from '../selectors';

function makeRun(
  overrides: Partial<InitialRunStatusResponse> = {},
): InitialRunStatusResponse {
  return {
    status: 'queued',
    is_active: true,
    generation: 1,
    sources_total: 2,
    sources_processed: 0,
    sources_failed: 0,
    items_collected: 0,
    items_analyzed: 0,
    items_reused: 0,
    reason_code: null,
    message: 'Ставим первичную синхронизацию в очередь.',
    can_retry: false,
    manual_retries_used: 0,
    manual_retries_remaining: 2,
    queued_at: '2026-12-21T17:00:00Z',
    started_at: null,
    completed_at: null,
    updated_at: '2026-12-21T17:00:00Z',
    ...overrides,
  };
}

describe('onboardingSlice', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('completes onboarding and deduplicates concurrent in-flight calls', async () => {
    let resolveRequest!: (value: unknown) => void;
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveRequest = resolve;
        }) as ReturnType<typeof httpClient.request>,
    );

    const store = createAppStore();
    const first = store.dispatch(completeOnboardingThunk());
    expect(selectOnboardingCompleting(store.getState())).toBe(true);

    const second = store.dispatch(completeOnboardingThunk());
    expect(requestSpy).toHaveBeenCalledTimes(1);

    resolveRequest(axiosResponse(makeRun({ status: 'queued', is_active: true })));
    await Promise.all([first, second]);

    expect(selectOnboardingCompleting(store.getState())).toBe(false);
    expect(selectInitialRun(store.getState())?.status).toBe('queued');
    expect(selectIsInitialRunActive(store.getState())).toBe(true);
    expect(selectOnboardingFetchStatus(store.getState())).toBe('succeeded');
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/onboarding/complete',
        method: 'POST',
      }),
    );
  });

  it('fetches initial run status and deduplicates in-flight fetch', async () => {
    let resolveRequest!: (value: unknown) => void;
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveRequest = resolve;
        }) as ReturnType<typeof httpClient.request>,
    );

    const store = createAppStore();
    const first = store.dispatch(fetchInitialRunStatusThunk());
    expect(selectOnboardingFetchStatus(store.getState())).toBe('loading');

    const second = store.dispatch(fetchInitialRunStatusThunk());
    expect(requestSpy).toHaveBeenCalledTimes(1);

    resolveRequest(
      axiosResponse(makeRun({ status: 'running', is_active: true })),
    );
    await Promise.all([first, second]);

    expect(selectInitialRun(store.getState())?.status).toBe('running');
    expect(selectOnboardingFetchStatus(store.getState())).toBe('succeeded');
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/onboarding/initial-run',
        method: 'GET',
      }),
    );
  });

  it('treats AbortError on fetchInitialRunStatusThunk as silent idle reset', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockRejectedValueOnce(new axios.CanceledError('canceled'))
      .mockResolvedValueOnce(
        axiosResponse(makeRun({ status: 'completed', is_active: false })),
      );

    const store = createAppStore();
    const abortedPromise = store.dispatch(fetchInitialRunStatusThunk());
    abortedPromise.abort();
    await abortedPromise;

    expect(selectOnboardingFetchStatus(store.getState())).toBe('idle');
    expect(selectOnboardingError(store.getState())).toBeNull();
    expect(selectInitialRun(store.getState())).toBeNull();

    // Повторный запрос после abort не должен блокироваться condition.
    await store.dispatch(fetchInitialRunStatusThunk());
    expect(requestSpy).toHaveBeenCalledTimes(2);
    expect(selectInitialRun(store.getState())?.status).toBe('completed');
    expect(selectIsInitialRunActive(store.getState())).toBe(false);
  });

  it('handles retryInitialRunThunk success and 409 error detail', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockRejectedValueOnce(
        axiosHttpError(
          { detail: 'Исчерпан лимит повторных попыток первичной синхронизации' },
          409,
        ),
      )
      .mockResolvedValueOnce(
        axiosResponse(
          makeRun({
            status: 'queued',
            is_active: true,
            generation: 2,
            manual_retries_used: 1,
            manual_retries_remaining: 1,
          }),
        ),
      );

    const store = createAppStore();
    await store.dispatch(retryInitialRunThunk());
    expect(selectOnboardingRetrying(store.getState())).toBe(false);
    expect(selectOnboardingError(store.getState())).toBe(
      'Исчерпан лимит повторных попыток первичной синхронизации',
    );

    await store.dispatch(retryInitialRunThunk());
    expect(selectOnboardingError(store.getState())).toBeNull();
    expect(selectInitialRun(store.getState())?.generation).toBe(2);
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/onboarding/initial-run/retry',
        method: 'POST',
      }),
    );
  });

  it('persists dismissal key in localStorage and invalidates on new generation', async () => {
    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 42,
          email: 'u@e.ru',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse(
          makeRun({
            status: 'failed',
            is_active: false,
            generation: 1,
            can_retry: true,
          }),
        ),
      )
      .mockResolvedValueOnce(
        axiosResponse(
          makeRun({
            status: 'failed',
            is_active: false,
            generation: 2,
            can_retry: true,
            manual_retries_used: 1,
            manual_retries_remaining: 1,
          }),
        ),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: 'pw' }));
    await store.dispatch(fetchInitialRunStatusThunk());

    const keyV1 = buildInitialRunDismissKey(42, {
      generation: 1,
      status: 'failed',
    });
    expect(selectInitialRunDismissKey(store.getState())).toBe(keyV1);
    expect(selectIsInitialRunBannerDismissed(store.getState())).toBe(false);

    store.dispatch(dismissInitialRunBanner(keyV1));
    expect(localStorage.getItem(INITIAL_RUN_DISMISSED_STORAGE_KEY)).toBe(keyV1);
    expect(selectIsInitialRunBannerDismissed(store.getState())).toBe(true);

    // Новая generation (после retry) не должна подавляться старым dismissedKey.
    await store.dispatch(fetchInitialRunStatusThunk());
    expect(selectInitialRunDismissKey(store.getState())).toBe('42:2:failed');
    expect(selectIsInitialRunBannerDismissed(store.getState())).toBe(false);
  });

  it('resets in-memory state on auth transitions and clears localStorage on account delete', async () => {
    const requestSpy = vi.spyOn(httpClient, 'request');
    const store = createAppStore();
    const dismissKey = '42:1:completed';
    store.dispatch(dismissInitialRunBanner(dismissKey));

    // logout (sync action)
    requestSpy.mockResolvedValueOnce(
      axiosResponse(makeRun({ status: 'completed', is_active: false })),
    );
    await store.dispatch(fetchInitialRunStatusThunk());
    expect(selectInitialRun(store.getState())).not.toBeNull();
    store.dispatch(logout());
    expect(selectInitialRun(store.getState())).toBeNull();
    expect(selectOnboardingFetchStatus(store.getState())).toBe('idle');
    expect(selectInitialRunDismissedKey(store.getState())).toBe(dismissKey);

    // logoutThunk.fulfilled
    requestSpy
      .mockResolvedValueOnce(
        axiosResponse(makeRun({ status: 'completed', is_active: false })),
      )
      .mockResolvedValueOnce(axiosResponse(undefined, 204));
    await store.dispatch(fetchInitialRunStatusThunk());
    await store.dispatch(logoutThunk());
    expect(selectInitialRun(store.getState())).toBeNull();
    expect(selectInitialRunDismissedKey(store.getState())).toBe(dismissKey);

    // sessionExpired
    requestSpy.mockResolvedValueOnce(
      axiosResponse(makeRun({ status: 'completed', is_active: false })),
    );
    await store.dispatch(fetchInitialRunStatusThunk());
    store.dispatch(sessionExpired());
    expect(selectInitialRun(store.getState())).toBeNull();
    expect(selectInitialRunDismissedKey(store.getState())).toBe(dismissKey);

    // enterGuestMode
    requestSpy.mockResolvedValueOnce(
      axiosResponse(makeRun({ status: 'completed', is_active: false })),
    );
    await store.dispatch(fetchInitialRunStatusThunk());
    store.dispatch(enterGuestMode());
    expect(selectInitialRun(store.getState())).toBeNull();
    expect(selectInitialRunDismissedKey(store.getState())).toBe(dismissKey);

    // loginThunk.fulfilled
    requestSpy
      .mockResolvedValueOnce(
        axiosResponse(makeRun({ status: 'completed', is_active: false })),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          token: 't-new',
          token_type: 'bearer',
          user_id: 99,
          email: 'other@e.ru',
        }),
      );
    await store.dispatch(fetchInitialRunStatusThunk());
    await store.dispatch(loginThunk({ email: 'other@e.ru', password: 'pw' }));
    expect(selectInitialRun(store.getState())).toBeNull();
    expect(selectOnboardingFetchStatus(store.getState())).toBe('idle');
    expect(selectOnboardingError(store.getState())).toBeNull();
    expect(selectInitialRunDismissedKey(store.getState())).toBe(dismissKey);

    // registerThunk.fulfilled
    requestSpy
      .mockResolvedValueOnce(
        axiosResponse(makeRun({ status: 'completed', is_active: false })),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          id: 100,
          email: 'reg@e.ru',
          created_at: '2026-12-21T17:00:00Z',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          token: 't-reg',
          token_type: 'bearer',
          user_id: 100,
          email: 'reg@e.ru',
        }),
      );
    await store.dispatch(fetchInitialRunStatusThunk());
    await store.dispatch(
      registerThunk({ email: 'reg@e.ru', password: 'password123' }),
    );
    expect(selectInitialRun(store.getState())).toBeNull();
    expect(selectOnboardingFetchStatus(store.getState())).toBe('idle');
    expect(selectOnboardingError(store.getState())).toBeNull();
    expect(selectInitialRunDismissedKey(store.getState())).toBe(dismissKey);

    // deleteAccountThunk.fulfilled должен очистить localStorage и dismissedKey.
    requestSpy
      .mockResolvedValueOnce(
        axiosResponse(makeRun({ status: 'completed', is_active: false })),
      )
      .mockResolvedValueOnce(axiosResponse(undefined, 204));
    await store.dispatch(fetchInitialRunStatusThunk());
    await store.dispatch(deleteAccountThunk());
    expect(selectInitialRun(store.getState())).toBeNull();
    expect(selectInitialRunDismissedKey(store.getState())).toBeNull();
    expect(localStorage.getItem(INITIAL_RUN_DISMISSED_STORAGE_KEY)).toBeNull();
  });

  it('ignores late GET initial-run response after retryInitialRunThunk advances generation', async () => {
    let resolveFetch!: (value: unknown) => void;
    let resolveRetry!: (value: unknown) => void;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.url === '/api/onboarding/initial-run') {
        return new Promise((resolve) => {
          resolveFetch = resolve;
        }) as ReturnType<typeof httpClient.request>;
      }
      if (config.url === '/api/onboarding/initial-run/retry') {
        return new Promise((resolve) => {
          resolveRetry = resolve;
        }) as ReturnType<typeof httpClient.request>;
      }
      throw new Error(`Unexpected url: ${config.url}`);
    });

    const store = createAppStore();
    const fetchPromise = store.dispatch(fetchInitialRunStatusThunk());
    expect(selectOnboardingFetchStatus(store.getState())).toBe('loading');

    const retryPromise = store.dispatch(retryInitialRunThunk());
    resolveRetry(
      axiosResponse(
        makeRun({
          status: 'queued',
          is_active: true,
          generation: 2,
          manual_retries_used: 1,
          manual_retries_remaining: 1,
        }),
      ),
    );
    await retryPromise;

    expect(selectInitialRun(store.getState())?.status).toBe('queued');
    expect(selectInitialRun(store.getState())?.generation).toBe(2);
    expect(selectOnboardingFetchStatus(store.getState())).toBe('succeeded');

    // Запоздалый ответ GET со старым generation=1 не должен перезаписывать queued/gen=2.
    resolveFetch(
      axiosResponse(
        makeRun({
          status: 'failed',
          is_active: false,
          generation: 1,
          can_retry: true,
        }),
      ),
    );
    await fetchPromise;

    expect(selectInitialRun(store.getState())?.status).toBe('queued');
    expect(selectInitialRun(store.getState())?.generation).toBe(2);
    expect(selectOnboardingFetchStatus(store.getState())).toBe('succeeded');
    expect(selectOnboardingError(store.getState())).toBeNull();
  });

  it('ignores late rejected GET after completeOnboardingThunk and guards against older generation', async () => {
    let rejectFetch!: (reason: unknown) => void;
    let resolveComplete!: (value: unknown) => void;

    vi.spyOn(httpClient, 'request')
      .mockImplementationOnce(
        () =>
          new Promise((_resolve, reject) => {
            rejectFetch = reject;
          }) as ReturnType<typeof httpClient.request>,
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveComplete = resolve;
          }) as ReturnType<typeof httpClient.request>,
      )
      .mockResolvedValueOnce(
        axiosResponse(
          makeRun({
            status: 'failed',
            is_active: false,
            generation: 1,
            can_retry: true,
          }),
        ),
      );

    const store = createAppStore();
    const fetchPromise = store.dispatch(fetchInitialRunStatusThunk());
    const completePromise = store.dispatch(completeOnboardingThunk());

    resolveComplete(
      axiosResponse(makeRun({ status: 'queued', is_active: true, generation: 2 })),
    );
    await completePromise;

    rejectFetch(axiosHttpError({ detail: 'Network glitch' }, 500));
    await fetchPromise;

    expect(selectInitialRun(store.getState())?.status).toBe('queued');
    expect(selectInitialRun(store.getState())?.generation).toBe(2);
    expect(selectOnboardingFetchStatus(store.getState())).toBe('succeeded');
    expect(selectOnboardingError(store.getState())).toBeNull();

    // Даже новый GET, если сервер/прокси вернул старое generation=1, не перезаписывает gen=2.
    await store.dispatch(fetchInitialRunStatusThunk());
    expect(selectInitialRun(store.getState())?.status).toBe('queued');
    expect(selectInitialRun(store.getState())?.generation).toBe(2);
  });
});
