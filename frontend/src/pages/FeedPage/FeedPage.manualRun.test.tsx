import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { httpClient } from '@/api/client';
import type {
  ManualRunStatusResponse,
  ManualRunSummary,
} from '@/api/manualRunApi';
import { createAppStore } from '@/store';
import {
  checkSessionThunk,
  enterDemoMode,
  loginThunk,
} from '@/store/authSlice';
import { setFeedFilters, setFeedQuery } from '@/store/feedSlice';
import {
  MANUAL_RUN_LAST_SEEN_STORAGE_KEY,
  readManualRunLastSeenRunId,
} from '@/store/manualRunSlice';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';
import type { InitialRunStatusResponse } from '@/types/api';
import { FeedPage } from './FeedPage';

function makeInitialRun(
  overrides: Partial<InitialRunStatusResponse> = {},
): InitialRunStatusResponse {
  return {
    status: 'not_started',
    is_active: false,
    generation: 0,
    sources_total: 0,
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
    ...overrides,
  };
}

function makeManualRunSummary(
  overrides: Partial<ManualRunSummary> = {},
): ManualRunSummary {
  return {
    id: 1,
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
    message: 'Ставим обновление ленты в очередь — скоро проверим ваши источники.',
    queued_at: '2026-12-22T06:00:00Z',
    started_at: null,
    completed_at: null,
    updated_at: '2026-12-22T06:00:00Z',
    ...overrides,
  };
}

function makeManualStatus(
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

function makeFeedItem(id: number, title: string) {
  return {
    id,
    title,
    summary: 'Краткая сводка',
    published_at: '2026-12-22T05:00:00Z',
    source: { id: 1, name: 'Habr', type: 'habr' as const },
    original_url: `https://habr.com/ru/articles/${id}/`,
    is_cluster: false,
    cluster_id: null,
    items_count: 1,
    related_sources: [],
    preview_image: null,
  };
}

function setDocumentVisibility(state: DocumentVisibilityState) {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    get: () => state,
  });
}

async function createAuthStore(userId = 7) {
  vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
    axiosResponse({ user_id: userId, email: 'user@example.com' }),
  );
  const store = createAppStore();
  await store.dispatch(loginThunk({ email: 'user@example.com', password: 'pw' }));
  vi.restoreAllMocks();
  return store;
}

function renderFeed(store: ReturnType<typeof createAppStore>) {
  return render(
    <Provider store={store}>
      <MemoryRouter initialEntries={['/feed']}>
        <Routes>
          <Route path="/feed" element={<FeedPage />} />
          <Route path="/sources" element={<div>Страница источников</div>} />
          <Route path="/register" element={<div>Страница регистрации</div>} />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );
}

describe('FeedPage manual pipeline run', () => {
  beforeEach(() => {
    localStorage.clear();
    setDocumentVisibility('visible');
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
    setDocumentVisibility('visible');
  });

  it('shows manual refresh button in demo mode, makes zero /api/pipeline requests, and opens registration prompt', async () => {
    const user = userEvent.setup();
    const requestSpy = vi.spyOn(httpClient, 'request');
    const store = createAppStore();
    store.dispatch(enterDemoMode());

    renderFeed(store);

    const refreshButton = screen.getByRole('button', {
      name: /Обновить ленту/i,
    });
    expect(refreshButton).toBeInTheDocument();
    expect(refreshButton).not.toBeDisabled();

    await user.click(refreshButton);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(
      screen.getByText('Зарегистрируйтесь, чтобы обновить ленту'),
    ).toBeInTheDocument();
    expect(
      requestSpy.mock.calls.filter(([cfg]) =>
        (cfg.url ?? '').includes('/api/pipeline'),
      ),
    ).toHaveLength(0);

    await user.click(
      screen.getByRole('button', { name: 'Зарегистрироваться' }),
    );
    expect(screen.getByText('Страница регистрации')).toBeInTheDocument();
  });

  it('shows manual refresh button for restricted live guest with zero /api/pipeline calls and opens registration dialog on click', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const store = createAppStore();
    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse({
        user_id: 99,
        email: null,
        is_guest: true,
        guest_unrestricted_mode: false,
      }),
    );
    await store.dispatch(checkSessionThunk());
    vi.restoreAllMocks();

    let onboardingCalls = 0;
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        onboardingCalls += 1;
        if (onboardingCalls === 1) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'running',
                is_active: true,
                generation: 1,
                message: 'Идёт первичная синхронизация.',
              }),
            ),
          );
        }
        return Promise.resolve(
          axiosResponse(
            makeInitialRun({
              status: 'completed',
              is_active: false,
              generation: 1,
              message: 'Готово.',
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByText('Первичная синхронизация'),
    ).toBeInTheDocument();
    await act(async () => {
      vi.advanceTimersByTime(3000);
    });
    await waitFor(() => {
      expect(onboardingCalls).toBeGreaterThanOrEqual(2);
    });

    expect(store.getState().auth.mode).toBe('guest_live');
    expect(store.getState().auth.session?.isGuest).toBe(true);
    const refreshButton = screen.getByRole('button', {
      name: /Обновить ленту/i,
    });
    expect(refreshButton).toBeInTheDocument();

    await user.click(refreshButton);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(
      screen.getByText(/Ваши источники, интересы и избранное сохранятся/i),
    ).toBeInTheDocument();
    expect(
      requestSpy.mock.calls.filter(([cfg]) =>
        (cfg.url ?? '').includes('/api/pipeline'),
      ),
    ).toHaveLength(0);

    await user.click(
      screen.getByRole('button', { name: 'Зарегистрироваться' }),
    );
    expect(screen.getByText('Страница регистрации')).toBeInTheDocument();
  });

  it('allows unrestricted live guest to fetch status, shows demo caption in single-line layout, and triggers real manual run', async () => {
    const user = userEvent.setup();
    const store = createAppStore();
    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse({
        user_id: 105,
        email: null,
        is_guest: true,
        guest_unrestricted_mode: true,
      }),
    );
    await store.dispatch(checkSessionThunk());
    vi.restoreAllMocks();

    let manualGetCalls = 0;
    let manualPostCalls = 0;
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const method = (config.method ?? 'GET').toUpperCase();
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run' && method === 'GET') {
        manualGetCalls += 1;
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: true,
              cooldown_seconds: 0,
              cooldown_until: null,
              cooldown_remaining_seconds: 0,
              daily_quota_resets_at: null,
            }),
          ),
        );
      }
      if (url === '/api/pipeline/manual-run' && method === 'POST') {
        manualPostCalls += 1;
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'active_run',
              active_run_source: 'manual',
              cooldown_seconds: 0,
              daily_quota_resets_at: null,
              last_run: makeManualRunSummary({
                id: 301,
                status: 'running',
                is_active: true,
                message: 'Собираем свежие публикации для гостя.',
              }),
            }),
            202,
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({
            items: [makeFeedItem(501, 'Гостевая новость')],
            total: 1,
            limit: 20,
            offset: 0,
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(await screen.findByText('Гостевая новость')).toBeInTheDocument();
    await waitFor(() => expect(manualGetCalls).toBe(1));
    expect(screen.queryByText(/Осталось .* на сегодня/i)).not.toBeInTheDocument();

    const demoCaption = screen.getByText(
      'Ограничения на обновление выключены для демонстрации',
    );
    expect(demoCaption).toBeInTheDocument();
    expect(demoCaption.className).toContain('text-right');
    const refreshButton = screen.getByRole('button', {
      name: 'Обновить ленту',
    });
    expect(refreshButton.className).toContain('min-h-11');
    expect(refreshButton.className).toContain('shrink-0');
    expect(refreshButton.parentElement?.className).toContain('flex-nowrap');
    expect(refreshButton.parentElement?.className).toContain('justify-between');

    await user.click(refreshButton);
    await waitFor(() => expect(manualPostCalls).toBe(1));
    expect(
      await screen.findByText('Собираем свежие публикации для гостя.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('opens registration dialog as defensive fallback when guest manual run POST returns 403', async () => {
    const user = userEvent.setup();
    const store = createAppStore();
    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse({
        user_id: 106,
        email: null,
        is_guest: true,
        guest_unrestricted_mode: true,
      }),
    );
    await store.dispatch(checkSessionThunk());
    vi.restoreAllMocks();

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const method = (config.method ?? 'GET').toUpperCase();
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run' && method === 'GET') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: true,
              cooldown_seconds: 0,
              daily_quota_resets_at: null,
            }),
          ),
        );
      }
      if (url === '/api/pipeline/manual-run' && method === 'POST') {
        return Promise.reject(
          axiosHttpError(
            { detail: 'Ручное обновление ленты доступно только после регистрации.' },
            403,
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    const refreshButton = await screen.findByRole('button', {
      name: 'Обновить ленту',
    });
    await user.click(refreshButton);

    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(
      screen.getByText('Зарегистрируйтесь, чтобы обновить ленту'),
    ).toBeInTheDocument();
  });

  it('triggers manual run, keeps existing cards readable, polls every 3s, stops on completion, and reloads feed preserving query/filters', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const store = await createAuthStore(7);
    store.dispatch(setFeedQuery('react'));
    store.dispatch(setFeedFilters({ sourceTypes: ['habr'], sourceIds: [1] }));

    let manualPollCount = 0;
    const feedUrls: string[] = [];

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const method = (config.method ?? 'GET').toUpperCase();
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run' && method === 'GET') {
        manualPollCount += 1;
        if (manualPollCount === 1) {
          return Promise.resolve(axiosResponse(makeManualStatus()));
        }
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'cooldown',
              cooldown_until: '2026-12-22T06:30:00Z',
              cooldown_remaining_seconds: 900,
              daily_runs_used: 2,
              daily_runs_remaining: 8,
              last_run: makeManualRunSummary({
                id: 55,
                status: 'completed',
                is_active: false,
                has_updates: true,
                items_collected: 3,
                items_analyzed: 3,
                scores_updated: 2,
                message: 'Лента обновлена — свежие материалы уже доступны.',
                completed_at: '2026-12-22T06:00:10Z',
              }),
            }),
          ),
        );
      }
      if (url === '/api/pipeline/manual-run' && method === 'POST') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'active_run',
              active_run_source: 'manual',
              last_run: makeManualRunSummary({
                id: 55,
                status: 'running',
                is_active: true,
                message: 'Собираем свежие публикации.',
              }),
            }),
            202,
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        feedUrls.push(url);
        return Promise.resolve(
          axiosResponse({
            items: [makeFeedItem(101, 'Существующая новость')],
            total: 1,
            limit: 20,
            offset: 0,
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(await screen.findByText('Существующая новость')).toBeInTheDocument();
    const button = screen.getByRole('button', { name: 'Обновить ленту' });
    await user.click(button);

    expect(
      await screen.findByText('Собираем свежие публикации.'),
    ).toBeInTheDocument();
    expect(screen.getByText('Существующая новость')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Обновляем ленту…' }),
    ).toBeDisabled();

    const feedCallsBeforeComplete = feedUrls.length;

    await act(async () => {
      vi.advanceTimersByTime(3000);
    });

    expect(await screen.findByText('Лента обновлена')).toBeInTheDocument();
    await waitFor(() => {
      expect(feedUrls.length).toBeGreaterThan(feedCallsBeforeComplete);
    });
    const reloadUrl = feedUrls[feedUrls.length - 1] ?? '';
    expect(reloadUrl).toContain('q=react');
    expect(reloadUrl).toContain('source_type=habr');
    expect(reloadUrl).toContain('source_id=1');

    // Polling stops after terminal status
    const pollsAtTerminal = manualPollCount;
    await act(async () => {
      vi.advanceTimersByTime(9000);
    });
    expect(manualPollCount).toBe(pollsAtTerminal);
  });

  it('shows FeedSkeleton when manual run is active and feed is empty', async () => {
    const store = await createAuthStore(7);
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'active_run',
              active_run_source: 'manual',
              last_run: makeManualRunSummary({
                id: 10,
                status: 'running',
                is_active: true,
                message: 'Собираем свежие публикации.',
              }),
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(await screen.findByText('Обновление ленты')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Добавить источник' }),
    ).not.toBeInTheDocument();
  });

  it('pauses polling while hidden and polls immediately when tab becomes visible', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const store = await createAuthStore(7);
    let getCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run') {
        getCalls += 1;
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'active_run',
              active_run_source: 'manual',
              last_run: makeManualRunSummary({
                id: 21,
                status: 'running',
                is_active: true,
                message: 'Обновляем.',
              }),
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);
    await waitFor(() => expect(getCalls).toBe(1));

    setDocumentVisibility('hidden');
    await act(async () => {
      vi.advanceTimersByTime(9000);
    });
    expect(getCalls).toBe(1);

    setDocumentVisibility('visible');
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await waitFor(() => expect(getCalls).toBe(2));
  });

  it('suppresses duplicate manual active banner when onboarding initial run is active', async () => {
    const store = await createAuthStore(7);
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(
          axiosResponse(
            makeInitialRun({
              status: 'running',
              is_active: true,
              generation: 1,
              message: 'Идёт первичная синхронизация.',
            }),
          ),
        );
      }
      if (url === '/api/pipeline/manual-run') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'active_run',
              active_run_source: 'onboarding',
              last_run: makeManualRunSummary({
                id: 30,
                status: 'running',
                is_active: true,
                message: 'Второй баннер не должен показываться.',
              }),
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByText('Первичная синхронизация'),
    ).toBeInTheDocument();
    expect(
      screen.queryByText('Второй баннер не должен показываться.'),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText('Идёт первичная синхронизация'),
    ).toBeInTheDocument();
  });

  it('shows one-time terminal notice on return via upivo_manual_run_last_seen_v1 and does not repeat on reload', async () => {
    const store1 = await createAuthStore(7);
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: true,
              last_run: makeManualRunSummary({
                id: 88,
                status: 'completed',
                is_active: false,
                has_updates: false,
                message: 'Новых публикаций в ваших источниках пока нет.',
              }),
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const firstRender = renderFeed(store1);
    expect(await screen.findByText('Новых публикаций нет')).toBeInTheDocument();
    expect(readManualRunLastSeenRunId(7)).toBe(88);
    expect(
      JSON.parse(
        localStorage.getItem(MANUAL_RUN_LAST_SEEN_STORAGE_KEY) ?? '{}',
      ),
    ).toEqual({ '7': 88 });

    firstRender.unmount();

    // Re-mounting / reloading FeedPage does NOT repeat the already-seen notice
    const store2 = await createAuthStore(7);
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: true,
              last_run: makeManualRunSummary({
                id: 88,
                status: 'completed',
                is_active: false,
                has_updates: false,
                message: 'Новых публикаций в ваших источниках пока нет.',
              }),
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store2);
    await waitFor(() => {
      expect(store2.getState().manualRun.fetchStatus).toBe('succeeded');
    });
    expect(
      screen.queryByText('Новых публикаций нет'),
    ).not.toBeInTheDocument();
  });

  it('shows completed_with_warnings notice with dismiss button and reloads feed on active transition', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const store = await createAuthStore(7);
    let getCalls = 0;
    let feedCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run') {
        getCalls += 1;
        if (getCalls === 1) {
          return Promise.resolve(
            axiosResponse(
              makeManualStatus({
                can_run: false,
                block_reason: 'active_run',
                active_run_source: 'manual',
                last_run: makeManualRunSummary({
                  id: 95,
                  status: 'running',
                  is_active: true,
                  message: 'Собираем материалы.',
                }),
              }),
            ),
          );
        }
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'cooldown',
              cooldown_until: '2026-12-22T06:30:00Z',
              cooldown_remaining_seconds: 900,
              last_run: makeManualRunSummary({
                id: 95,
                status: 'completed_with_warnings',
                is_active: false,
                has_updates: true,
                reason_code: 'partial_source_failure',
                message:
                  'Материалы из доступных источников уже в ленте, но часть источников не удалось обновить.',
                completed_at: '2026-12-22T06:00:15Z',
              }),
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        feedCalls += 1;
        return Promise.resolve(
          axiosResponse({
            items: [makeFeedItem(202, 'Частично обновлённая новость')],
            total: 1,
            limit: 20,
            offset: 0,
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByText('Собираем материалы.'),
    ).toBeInTheDocument();
    const feedCallsBefore = feedCalls;

    await act(async () => {
      vi.advanceTimersByTime(3000);
    });

    const title = await screen.findByText('Лента обновлена частично');
    expect(title).toBeInTheDocument();
    expect(title.closest('[role="status"]')).toHaveClass('bg-surface-warning');
    await waitFor(() => {
      expect(feedCalls).toBeGreaterThan(feedCallsBefore);
    });

    await user.click(screen.getByRole('button', { name: 'Скрыть' }));
    expect(
      screen.queryByText('Лента обновлена частично'),
    ).not.toBeInTheDocument();
  });

  it('refetches manual run status when onboarding transitions from active to terminal', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const store = await createAuthStore(7);
    let onboardingCalls = 0;
    let manualGetCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        onboardingCalls += 1;
        if (onboardingCalls === 1) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'running',
                is_active: true,
                generation: 1,
                message: 'Идёт первичная синхронизация.',
              }),
            ),
          );
        }
        return Promise.resolve(
          axiosResponse(
            makeInitialRun({
              status: 'failed',
              is_active: false,
              generation: 1,
              can_retry: true,
              message: 'Ошибка первичной синхронизации.',
            }),
          ),
        );
      }
      if (url === '/api/pipeline/manual-run') {
        manualGetCalls += 1;
        if (manualGetCalls === 1) {
          return Promise.resolve(
            axiosResponse(
              makeManualStatus({
                can_run: false,
                block_reason: 'active_run',
                active_run_source: 'onboarding',
              }),
            ),
          );
        }
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: true,
              block_reason: null,
              active_run_source: null,
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByText('Идёт первичная синхронизация'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Обновить ленту' }),
    ).toBeDisabled();

    await act(async () => {
      vi.advanceTimersByTime(3000);
    });

    await waitFor(() => {
      expect(manualGetCalls).toBe(2);
    });
    expect(
      screen.getByRole('button', { name: 'Обновить ленту' }),
    ).not.toBeDisabled();
    expect(
      screen.queryByText('Идёт первичная синхронизация'),
    ).not.toBeInTheDocument();
    expect(screen.getByText('Осталось 9 из 10 на сегодня')).toBeInTheDocument();
  });

  it('shows dismissible danger banner on 5xx manual run trigger error', async () => {
    const user = userEvent.setup();
    const store = await createAuthStore(7);

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const method = (config.method ?? 'GET').toUpperCase();
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run' && method === 'GET') {
        return Promise.resolve(axiosResponse(makeManualStatus({ can_run: true })));
      }
      if (url === '/api/pipeline/manual-run' && method === 'POST') {
        return Promise.reject(
          axiosHttpError({ detail: 'Внутренняя ошибка сервера' }, 500),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    const button = await screen.findByRole('button', { name: 'Обновить ленту' });
    await user.click(button);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Не удалось обновить ленту');
    expect(alert).toHaveTextContent('Внутренняя ошибка сервера');

    await user.click(screen.getByRole('button', { name: 'Скрыть' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(store.getState().manualRun.error).toBeNull();
  });

  it('fetches status and starts 3s polling on 409 active_run (manual) from another tab', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const store = await createAuthStore(7);
    let manualGetCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const method = (config.method ?? 'GET').toUpperCase();
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run' && method === 'GET') {
        manualGetCalls += 1;
        if (manualGetCalls === 1) {
          return Promise.resolve(axiosResponse(makeManualStatus({ can_run: true })));
        }
        if (manualGetCalls === 2) {
          return Promise.resolve(
            axiosResponse(
              makeManualStatus({
                can_run: false,
                block_reason: 'active_run',
                active_run_source: 'manual',
                last_run: makeManualRunSummary({
                  id: 77,
                  status: 'running',
                  is_active: true,
                  message: 'Обновление из другой вкладки выполняется.',
                }),
              }),
            ),
          );
        }
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'cooldown',
              cooldown_until: new Date(Date.now() + 900_000).toISOString(),
              cooldown_remaining_seconds: 900,
              last_run: makeManualRunSummary({
                id: 77,
                status: 'completed',
                is_active: false,
                has_updates: true,
                message: 'Лента обновлена — свежие материалы уже доступны.',
                completed_at: new Date().toISOString(),
              }),
            }),
          ),
        );
      }
      if (url === '/api/pipeline/manual-run' && method === 'POST') {
        return Promise.reject(
          axiosHttpError(
            {
              detail: 'Обновление ленты уже выполняется.',
              code: 'active_run',
              block_reason: 'active_run',
              active_run_source: 'manual',
              daily_runs_used: 2,
              daily_runs_limit: 10,
              daily_runs_remaining: 8,
              daily_quota_resets_at: '2026-12-23T00:00:00Z',
            },
            409,
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    const button = await screen.findByRole('button', { name: 'Обновить ленту' });
    await user.click(button);

    expect(
      await screen.findByText('Обновление из другой вкладки выполняется.'),
    ).toBeInTheDocument();
    expect(manualGetCalls).toBe(2);

    await act(async () => {
      vi.advanceTimersByTime(3000);
    });

    expect(await screen.findByText('Лента обновлена')).toBeInTheDocument();
    expect(manualGetCalls).toBe(3);
  });

  it('shows failed notice with immediate retry', async () => {
    const user = userEvent.setup();
    const store = await createAuthStore(7);
    let postCalled = false;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const method = (config.method ?? 'GET').toUpperCase();
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run' && method === 'GET') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: true,
              last_run: makeManualRunSummary({
                id: 91,
                status: 'failed',
                is_active: false,
                reason_code: 'all_sources_failed',
                message:
                  'Не удалось получить публикации ни из одного подключённого источника. Попробуйте ещё раз.',
              }),
            }),
          ),
        );
      }
      if (url === '/api/pipeline/manual-run' && method === 'POST') {
        postCalled = true;
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'active_run',
              active_run_source: 'manual',
              last_run: makeManualRunSummary({
                id: 92,
                status: 'queued',
                is_active: true,
                message: 'Ставим обновление ленты в очередь.',
              }),
            }),
            202,
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByText('Не удалось обновить ленту'),
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Повторить' }));
    expect(postCalled).toBe(true);
    expect(
      await screen.findByText('Ставим обновление ленты в очередь.'),
    ).toBeInTheDocument();
  });

  it('shows no_active_sources banner linking to /sources', async () => {
    const user = userEvent.setup();
    const store = await createAuthStore(7);

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'no_active_sources',
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByRole('button', { name: 'Мои источники' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Обновить ленту' }),
    ).toBeDisabled();

    await user.click(screen.getByRole('button', { name: 'Мои источники' }));
    expect(await screen.findByText('Страница источников')).toBeInTheDocument();
  });

  it('displays cooldown and daily limit captions and auto-unlocks after deadline', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const nowMs = Date.parse('2026-12-22T06:00:00Z');
    vi.setSystemTime(nowMs);

    const cooldownUntilIso = new Date(nowMs + 60_000).toISOString();
    const expectedTime = new Date(cooldownUntilIso).toLocaleTimeString('ru-RU', {
      hour: '2-digit',
      minute: '2-digit',
    });

    const store = await createAuthStore(7);
    let getCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run') {
        getCalls += 1;
        if (getCalls === 1) {
          return Promise.resolve(
            axiosResponse(
              makeManualStatus({
                can_run: false,
                block_reason: 'cooldown',
                cooldown_until: cooldownUntilIso,
                cooldown_remaining_seconds: 60,
              }),
            ),
          );
        }
        return Promise.resolve(axiosResponse(makeManualStatus({ can_run: true })));
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByText(`Доступно в ${expectedTime}`),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Обновить ленту' }),
    ).toBeDisabled();

    await act(async () => {
      vi.advanceTimersByTime(61_000);
    });

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Обновить ленту' }),
      ).not.toBeDisabled();
    });
    expect(
      screen.getByText('Осталось 9 из 10 на сегодня'),
    ).toBeInTheDocument();
  });

  it('displays daily_limit local-time caption when UTC quota is exhausted', async () => {
    const resetIso = '2026-12-23T00:00:00Z';
    const expectedTime = new Date(resetIso).toLocaleTimeString('ru-RU', {
      hour: '2-digit',
      minute: '2-digit',
    });

    const store = await createAuthStore(7);
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run') {
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: false,
              block_reason: 'daily_limit',
              daily_runs_used: 10,
              daily_runs_limit: 10,
              daily_runs_remaining: 0,
              daily_quota_resets_at: resetIso,
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByText(`Лимит на сегодня исчерпан (до ${expectedTime})`),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Обновить ленту' }),
    ).toBeDisabled();
  });

  it('aborts overlapping in-flight GET and ignores stale response when onboarding transitions from active to terminal', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const store = await createAuthStore(7);
    let onboardingCalls = 0;
    let manualGetCalls = 0;
    let firstSignal: AbortSignal | undefined;
    let resolveFirstManualGet!: (value: unknown) => void;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        onboardingCalls += 1;
        if (onboardingCalls === 1) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'running',
                is_active: true,
                generation: 1,
                message: 'Идёт первичная синхронизация.',
              }),
            ),
          );
        }
        return Promise.resolve(
          axiosResponse(
            makeInitialRun({
              status: 'failed',
              is_active: false,
              generation: 1,
              can_retry: true,
              message: 'Ошибка первичной синхронизации.',
            }),
          ),
        );
      }
      if (url === '/api/pipeline/manual-run') {
        manualGetCalls += 1;
        if (manualGetCalls === 1) {
          firstSignal = config.signal as AbortSignal | undefined;
          return new Promise((resolve) => {
            resolveFirstManualGet = resolve;
          }) as ReturnType<typeof httpClient.request>;
        }
        return Promise.resolve(
          axiosResponse(
            makeManualStatus({
              can_run: true,
              block_reason: null,
              active_run_source: null,
            }),
          ),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderFeed(store);

    expect(
      await screen.findByText('Первичная синхронизация'),
    ).toBeInTheDocument();
    expect(manualGetCalls).toBe(1);
    expect(firstSignal?.aborted).toBe(false);

    await act(async () => {
      vi.advanceTimersByTime(3000);
    });

    await waitFor(() => {
      expect(manualGetCalls).toBe(2);
    });
    expect(firstSignal?.aborted).toBe(true);
    expect(
      screen.getByRole('button', { name: 'Обновить ленту' }),
    ).not.toBeDisabled();
    expect(screen.getByText('Осталось 9 из 10 на сегодня')).toBeInTheDocument();

    await act(async () => {
      resolveFirstManualGet(
        axiosResponse(
          makeManualStatus({
            can_run: false,
            block_reason: 'active_run',
            active_run_source: 'onboarding',
          }),
        ),
      );
      await Promise.resolve();
    });

    expect(store.getState().manualRun.status?.can_run).toBe(true);
    expect(store.getState().manualRun.status?.active_run_source).toBeNull();
    expect(
      screen.getByRole('button', { name: 'Обновить ленту' }),
    ).not.toBeDisabled();
    expect(
      screen.queryByText('Идёт первичная синхронизация'),
    ).not.toBeInTheDocument();
  });

  it('does not refetch manual run status if 409 active_run (manual) resolves after unmount', async () => {
    const user = userEvent.setup();
    const store = await createAuthStore(7);
    let manualGetCalls = 0;
    let postCalls = 0;
    let rejectTrigger!: (reason?: unknown) => void;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const method = (config.method ?? 'GET').toUpperCase();
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url === '/api/pipeline/manual-run' && method === 'GET') {
        manualGetCalls += 1;
        return Promise.resolve(axiosResponse(makeManualStatus({ can_run: true })));
      }
      if (url === '/api/pipeline/manual-run' && method === 'POST') {
        postCalls += 1;
        return new Promise((_resolve, reject) => {
          rejectTrigger = reject;
        }) as ReturnType<typeof httpClient.request>;
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const view = renderFeed(store);

    const button = await screen.findByRole('button', { name: 'Обновить ленту' });
    await user.click(button);

    expect(manualGetCalls).toBe(1);
    expect(postCalls).toBe(1);

    view.unmount();

    await act(async () => {
      rejectTrigger(
        axiosHttpError(
          {
            detail: 'Обновление ленты уже выполняется.',
            code: 'active_run',
            block_reason: 'active_run',
            active_run_source: 'manual',
            daily_runs_used: 2,
            daily_runs_limit: 10,
            daily_runs_remaining: 8,
            daily_quota_resets_at: '2026-12-23T00:00:00Z',
          },
          409,
        ),
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(manualGetCalls).toBe(1);
  });
});
