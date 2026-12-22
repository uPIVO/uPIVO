import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import type { ManualRunStatusResponse } from '@/api/manualRunApi';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';
import {
  checkSessionThunk,
  completeGuestOnboardingThunk,
  deleteAccountThunk,
  enterDemoMode,
  exitDemoMode,
  loginThunk,
  logout,
  logoutThunk,
  registerThunk,
  sessionExpired,
  upgradeGuestThunk,
} from './authSlice';
import { createAppStore } from './index';
import {
  MANUAL_RUN_LAST_SEEN_STORAGE_KEY,
  clearManualRunError,
  fetchManualRunStatusThunk,
  markManualRunSeen,
  readManualRunLastSeenMap,
  readManualRunLastSeenRunId,
  selectIsManualRunActive,
  selectManualRunError,
  selectManualRunFetchStatus,
  selectManualRunLastSeenMap,
  selectManualRunStatus,
  selectManualRunTriggering,
  triggerManualRunThunk,
} from './manualRunSlice';

function makeStatus(
  overrides: Partial<ManualRunStatusResponse> = {},
): ManualRunStatusResponse {
  return {
    can_run: true,
    block_reason: null,
    active_run_source: null,
    cooldown_seconds: 900,
    cooldown_until: null,
    cooldown_remaining_seconds: 0,
    daily_runs_used: 1,
    daily_runs_limit: 10,
    daily_runs_remaining: 9,
    daily_quota_resets_at: '2026-12-23T00:00:00Z',
    last_run: null,
    ...overrides,
  };
}

describe('manualRunSlice', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('fetches status and deduplicates concurrent in-flight calls', async () => {
    let resolveRequest!: (value: unknown) => void;
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveRequest = resolve;
        }) as ReturnType<typeof httpClient.request>,
    );

    const store = createAppStore();
    const first = store.dispatch(fetchManualRunStatusThunk());
    expect(selectManualRunFetchStatus(store.getState())).toBe('loading');

    const second = store.dispatch(fetchManualRunStatusThunk());
    expect(requestSpy).toHaveBeenCalledTimes(1);

    resolveRequest(
      axiosResponse(
        makeStatus({
          can_run: false,
          block_reason: 'active_run',
          active_run_source: 'manual',
          last_run: {
            id: 7,
            status: 'running',
            is_active: true,
            has_updates: false,
            sources_total: 3,
            sources_processed: 1,
            sources_failed: 0,
            items_collected: 0,
            items_analyzed: 0,
            items_reused: 0,
            scores_updated: 0,
            reason_code: null,
            message: 'Собираем свежие публикации.',
            queued_at: '2026-12-22T06:00:00Z',
            started_at: '2026-12-22T06:00:02Z',
            completed_at: null,
            updated_at: '2026-12-22T06:00:05Z',
          },
        }),
      ),
    );
    await Promise.all([first, second]);

    expect(selectManualRunFetchStatus(store.getState())).toBe('succeeded');
    expect(selectIsManualRunActive(store.getState())).toBe(true);
    expect(selectManualRunStatus(store.getState())?.last_run?.id).toBe(7);
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/pipeline/manual-run',
        method: 'GET',
      }),
    );
  });

  it('triggers manual run and prevents duplicate in-flight POSTs', async () => {
    let resolveRequest!: (value: unknown) => void;
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveRequest = resolve;
        }) as ReturnType<typeof httpClient.request>,
    );

    const store = createAppStore();
    const first = store.dispatch(triggerManualRunThunk());
    expect(selectManualRunTriggering(store.getState())).toBe(true);

    const second = store.dispatch(triggerManualRunThunk());
    expect(requestSpy).toHaveBeenCalledTimes(1);

    resolveRequest(
      axiosResponse(
        makeStatus({
          can_run: false,
          block_reason: 'active_run',
          active_run_source: 'manual',
          last_run: {
            id: 12,
            status: 'queued',
            is_active: true,
            has_updates: false,
            sources_total: 2,
            sources_processed: 0,
            sources_failed: 0,
            items_collected: 0,
            items_analyzed: 0,
            items_reused: 0,
            scores_updated: 0,
            reason_code: null,
            message: 'Ставим обновление ленты в очередь.',
            queued_at: '2026-12-22T06:10:00Z',
            started_at: null,
            completed_at: null,
            updated_at: '2026-12-22T06:10:00Z',
          },
        }),
        202,
      ),
    );
    await Promise.all([first, second]);

    expect(selectManualRunTriggering(store.getState())).toBe(false);
    expect(selectManualRunStatus(store.getState())?.last_run?.id).toBe(12);
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/pipeline/manual-run',
        method: 'POST',
      }),
    );
  });

  it('syncs structured 429 cooldown fields from ApiError into state', async () => {
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError(
        {
          detail: 'Лента недавно обновлялась.',
          code: 'cooldown',
          block_reason: 'cooldown',
          active_run_source: null,
          retry_after_seconds: 540,
          cooldown_until: '2026-12-22T07:00:00Z',
          daily_runs_used: 3,
          daily_runs_limit: 10,
          daily_runs_remaining: 7,
          daily_quota_resets_at: '2026-12-23T00:00:00Z',
        },
        429,
      ),
    );

    const store = createAppStore();
    await store.dispatch(triggerManualRunThunk());

    const status = selectManualRunStatus(store.getState());
    expect(status?.can_run).toBe(false);
    expect(status?.block_reason).toBe('cooldown');
    expect(status?.cooldown_until).toBe('2026-12-22T07:00:00Z');
    expect(status?.cooldown_remaining_seconds).toBe(540);
    expect(status?.daily_runs_used).toBe(3);
    expect(status?.daily_runs_remaining).toBe(7);
    expect(selectManualRunError(store.getState())).toBe(
      'Лента недавно обновлялась.',
    );

    store.dispatch(clearManualRunError());
    expect(selectManualRunError(store.getState())).toBeNull();
  });

  it('syncs structured 409 no_active_sources error fields', async () => {
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError(
        {
          detail: 'Добавьте или включите хотя бы один источник.',
          code: 'no_active_sources',
          block_reason: 'no_active_sources',
          active_run_source: null,
          cooldown_until: null,
          daily_runs_used: 0,
          daily_runs_limit: 10,
          daily_runs_remaining: 10,
          daily_quota_resets_at: '2026-12-23T00:00:00Z',
        },
        409,
      ),
    );

    const store = createAppStore();
    await store.dispatch(triggerManualRunThunk());

    const status = selectManualRunStatus(store.getState());
    expect(status?.can_run).toBe(false);
    expect(status?.block_reason).toBe('no_active_sources');
    expect(status?.daily_runs_used).toBe(0);
    expect(status?.daily_runs_remaining).toBe(10);
  });

  it('handles corrupted and unavailable localStorage safely', () => {
    localStorage.setItem(MANUAL_RUN_LAST_SEEN_STORAGE_KEY, '{broken json');
    expect(readManualRunLastSeenMap()).toEqual({});

    localStorage.setItem(
      MANUAL_RUN_LAST_SEEN_STORAGE_KEY,
      JSON.stringify({ '1': 15, '2': -3, '3': 'bad', '4': 22.5 }),
    );
    expect(readManualRunLastSeenMap()).toEqual({ '1': 15 });
    expect(readManualRunLastSeenRunId(1)).toBe(15);
    expect(readManualRunLastSeenRunId(2)).toBeNull();
  });

  it('keeps monotonic per-user markers and cleans only deleted user on deleteAccount', async () => {
    const store = createAppStore();
    store.dispatch(markManualRunSeen({ userId: 1, runId: 10 }));
    store.dispatch(markManualRunSeen({ userId: 1, runId: 6 })); // ignored
    store.dispatch(markManualRunSeen({ userId: 2, runId: 42 }));

    expect(selectManualRunLastSeenMap(store.getState())).toEqual({
      '1': 10,
      '2': 42,
    });
    expect(readManualRunLastSeenRunId(1)).toBe(10);
    expect(readManualRunLastSeenRunId(2)).toBe(42);

    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({ user_id: 1, email: 'user1@example.com' }),
      )
      .mockResolvedValueOnce(axiosResponse(undefined, 204));

    await store.dispatch(checkSessionThunk());
    await store.dispatch(deleteAccountThunk());

    expect(selectManualRunLastSeenMap(store.getState())).toEqual({ '2': 42 });
    expect(readManualRunLastSeenRunId(1)).toBeNull();
    expect(readManualRunLastSeenRunId(2)).toBe(42);
  });

  it('resets in-memory state on auth transitions', async () => {
    const store = createAppStore();
    const requestSpy = vi.spyOn(httpClient, 'request');

    const seedStatus = async () => {
      requestSpy.mockResolvedValueOnce(axiosResponse(makeStatus()));
      await store.dispatch(fetchManualRunStatusThunk());
      expect(selectManualRunStatus(store.getState())).not.toBeNull();
    };

    await seedStatus();
    store.dispatch(logout());
    expect(selectManualRunStatus(store.getState())).toBeNull();

    await seedStatus();
    requestSpy.mockResolvedValueOnce(axiosResponse(undefined, 204));
    await store.dispatch(logoutThunk());
    expect(selectManualRunStatus(store.getState())).toBeNull();

    await seedStatus();
    store.dispatch(sessionExpired());
    expect(selectManualRunStatus(store.getState())).toBeNull();

    await seedStatus();
    store.dispatch(enterDemoMode());
    expect(selectManualRunStatus(store.getState())).toBeNull();

    await seedStatus();
    store.dispatch(exitDemoMode());
    expect(selectManualRunStatus(store.getState())).toBeNull();

    await seedStatus();
    requestSpy.mockResolvedValueOnce(
      axiosResponse(
        {
          user_id: 99,
          is_guest: true,
          initial_run: {
            status: 'queued',
            is_active: true,
            generation: 1,
            sources_total: 1,
            sources_processed: 0,
            sources_failed: 0,
            items_collected: 0,
            items_analyzed: 0,
            items_reused: 0,
            reason_code: null,
            message: null,
            can_retry: false,
            manual_retries_used: 0,
            manual_retries_remaining: 2,
            queued_at: null,
            started_at: null,
            completed_at: null,
            updated_at: null,
          },
        },
        201,
      ),
    );
    await store.dispatch(
      completeGuestOnboardingThunk({
        client_key: 'guest-test-key-1234',
        sources: [{ type: 'habr', url: 'https://habr.com/ru/all/' }],
        interests: [{ text: 'IT' }],
      }),
    );
    expect(selectManualRunStatus(store.getState())).toBeNull();

    await seedStatus();
    localStorage.setItem(
      MANUAL_RUN_LAST_SEEN_STORAGE_KEY,
      JSON.stringify({ '42': 19 }),
    );
    requestSpy.mockResolvedValueOnce(
      axiosResponse({ user_id: 42, email: 'upgraded@b.ru', is_guest: false }),
    );
    await store.dispatch(
      upgradeGuestThunk({ email: 'upgraded@b.ru', password: 'pw' }),
    );
    expect(selectManualRunStatus(store.getState())).toBeNull();
    expect(store.getState().manualRun.activeUserId).toBe(42);
    expect(selectManualRunLastSeenMap(store.getState())).toEqual({ '42': 19 });

    await seedStatus();
    requestSpy.mockResolvedValueOnce(
      axiosResponse({ user_id: 5, email: 'a@b.ru' }),
    );
    await store.dispatch(loginThunk({ email: 'a@b.ru', password: 'pw' }));
    expect(selectManualRunStatus(store.getState())).toBeNull();

    await seedStatus();
    requestSpy
      .mockResolvedValueOnce(
        axiosResponse({ user_id: 6, email: 'c@d.ru' }, 201),
      )
      .mockResolvedValueOnce(axiosResponse({ user_id: 6, email: 'c@d.ru' }));
    await store.dispatch(registerThunk({ email: 'c@d.ru', password: 'pw' }));
    expect(selectManualRunStatus(store.getState())).toBeNull();
  });

  it('preserves state on checkSession for unrestricted guest and resets on userId change or restricted guest', async () => {
    const store = createAppStore();
    const requestSpy = vi.spyOn(httpClient, 'request');

    // Unrestricted guest checkSession sets activeUserId without wiping status
    requestSpy.mockResolvedValueOnce(
      axiosResponse({
        user_id: 77,
        email: null,
        is_guest: true,
        guest_unrestricted_mode: true,
      }),
    );
    await store.dispatch(checkSessionThunk());
    expect(store.getState().manualRun.activeUserId).toBe(77);

    requestSpy.mockResolvedValueOnce(
      axiosResponse(makeStatus({ cooldown_seconds: 0, daily_quota_resets_at: null })),
    );
    await store.dispatch(fetchManualRunStatusThunk());
    expect(selectManualRunStatus(store.getState())?.daily_quota_resets_at).toBeNull();

    // Same unrestricted guest re-check keeps status intact
    requestSpy.mockResolvedValueOnce(
      axiosResponse({
        user_id: 77,
        email: null,
        is_guest: true,
        guest_unrestricted_mode: true,
      }),
    );
    await store.dispatch(checkSessionThunk());
    expect(selectManualRunStatus(store.getState())).not.toBeNull();
    expect(store.getState().manualRun.activeUserId).toBe(77);

    // Different unrestricted guest userId resets status
    requestSpy.mockResolvedValueOnce(
      axiosResponse({
        user_id: 78,
        email: null,
        is_guest: true,
        guest_unrestricted_mode: true,
      }),
    );
    await store.dispatch(checkSessionThunk());
    expect(selectManualRunStatus(store.getState())).toBeNull();
    expect(store.getState().manualRun.activeUserId).toBe(78);

    // Restricted guest wipes status and activeUserId
    requestSpy.mockResolvedValueOnce(axiosResponse(makeStatus()));
    await store.dispatch(fetchManualRunStatusThunk());
    requestSpy.mockResolvedValueOnce(
      axiosResponse({
        user_id: 78,
        email: null,
        is_guest: true,
        guest_unrestricted_mode: false,
      }),
    );
    await store.dispatch(checkSessionThunk());
    expect(selectManualRunStatus(store.getState())).toBeNull();
    expect(store.getState().manualRun.activeUserId).toBeNull();
  });
});
