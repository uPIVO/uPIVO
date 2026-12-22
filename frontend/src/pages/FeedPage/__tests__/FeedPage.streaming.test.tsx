import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { httpClient } from '../../../api/client';
import type { ManualRunStatusResponse } from '../../../api/manualRunApi';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { setFeedFilters, setFeedQuery } from '../../../store/feedSlice';
import { axiosResponse } from '../../../test/httpMock';
import type {
  FeedItemListItem,
  InitialRunStatusResponse,
} from '../../../types/api';
import { FeedPage } from '../FeedPage';

interface MockEventListener {
  (event: Event): void;
}

class MockEventSource {
  static instances: MockEventSource[] = [];

  url: string;
  withCredentials: boolean;
  closed = false;
  private listeners = new Map<string, Set<MockEventListener>>();

  constructor(url: string, init?: EventSourceInit) {
    this.url = url;
    this.withCredentials = Boolean(init?.withCredentials);
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: MockEventListener): void {
    let set = this.listeners.get(type);
    if (!set) {
      set = new Set();
      this.listeners.set(type, set);
    }
    set.add(listener);
  }

  removeEventListener(type: string, listener: MockEventListener): void {
    this.listeners.get(type)?.delete(listener);
  }

  close(): void {
    this.closed = true;
  }

  emitOpen(): void {
    this.dispatch('open', new Event('open'));
  }

  emitError(): void {
    this.dispatch('error', new Event('error'));
  }

  emitMessage(type: string, payload: unknown): void {
    this.dispatch(
      type,
      new MessageEvent(type, { data: JSON.stringify(payload) }),
    );
  }

  private dispatch(type: string, event: Event): void {
    const handlers = this.listeners.get(type);
    if (!handlers) {
      return;
    }
    for (const handler of [...handlers]) {
      handler(event);
    }
  }
}

function makeInitialRun(
  overrides: Partial<InitialRunStatusResponse> = {},
): InitialRunStatusResponse {
  return {
    status: 'running',
    is_active: true,
    generation: 1,
    sources_total: 3,
    sources_processed: 1,
    sources_failed: 0,
    items_collected: 4,
    items_analyzed: 0,
    items_reused: 0,
    reason_code: null,
    message: 'Собираем свежие публикации',
    can_retry: false,
    manual_retries_used: 0,
    manual_retries_remaining: 2,
    queued_at: null,
    started_at: '2026-12-22T12:00:00Z',
    completed_at: null,
    updated_at: '2026-12-22T12:00:05Z',
    ...overrides,
  };
}

function makeFeedItem(
  id: number,
  title: string,
  overrides: Partial<FeedItemListItem> = {},
): FeedItemListItem {
  return {
    id,
    title,
    summary: `Короткая выжимка для материала #${id}.`,
    published_at: '2026-12-22T12:00:00Z',
    source: { id: 1, name: 'Habr', type: 'habr' },
    original_url: `https://habr.com/ru/articles/${id}/`,
    is_cluster: false,
    cluster_id: null,
    items_count: 1,
    related_sources: [{ id: 1, name: 'Habr', type: 'habr' }],
    preview_image: null,
    ...overrides,
  };
}

function makeManualRunStatus(
  overrides: Partial<ManualRunStatusResponse> = {},
): ManualRunStatusResponse {
  return {
    can_run: false,
    block_reason: 'active_run',
    active_run_source: 'onboarding',
    cooldown_seconds: 900,
    cooldown_until: null,
    cooldown_remaining_seconds: 0,
    daily_runs_used: 0,
    daily_runs_limit: 10,
    daily_runs_remaining: 10,
    daily_quota_resets_at: '2026-12-23T00:00:00Z',
    last_run: null,
    ...overrides,
  };
}

function makeCardReadyEvent(
  card: FeedItemListItem,
  identity:
    | { run_kind: 'onboarding'; run_id: number | null; generation: number }
    | { run_kind: 'manual'; run_id: number; generation: number | null } = {
    run_kind: 'onboarding',
    run_id: null,
    generation: 1,
  },
) {
  return {
    ...identity,
    card,
    progress: {
      sources_total: 3,
      sources_processed: 2,
      sources_failed: 0,
      items_collected: 5,
      items_analyzed: 1,
      items_reused: 0,
    },
  };
}

function setDocumentVisibility(state: DocumentVisibilityState): void {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    get: () => state,
  });
}

function setWindowScrollY(value: number): void {
  Object.defineProperty(window, 'scrollY', {
    configurable: true,
    writable: true,
    value,
  });
}

describe('FeedPage SSE streaming', () => {
  const originalEventSource = globalThis.EventSource;
  const scrollToMock = vi.fn();

  beforeEach(() => {
    MockEventSource.instances = [];
    globalThis.EventSource =
      MockEventSource as unknown as typeof globalThis.EventSource;
    localStorage.clear();
    setDocumentVisibility('visible');
    setWindowScrollY(0);
    scrollToMock.mockReset();
    window.scrollTo = scrollToMock as unknown as typeof window.scrollTo;
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
    globalThis.EventSource = originalEventSource;
    setDocumentVisibility('visible');
    setWindowScrollY(0);
  });

  function setupHttpMock(options: {
    initialItems?: FeedItemListItem[];
    initialRun?: InitialRunStatusResponse;
    getInitialRun?: (callIndex: number) => InitialRunStatusResponse;
    manualRunStatus?: ManualRunStatusResponse;
    getManualRunStatus?: (callIndex: number) => ManualRunStatusResponse;
  }) {
    const feedCalls: string[] = [];
    const initialRunCalls: string[] = [];
    const manualRunCalls: string[] = [];
    const initialRun = options.initialRun ?? makeInitialRun();
    const manualRunStatus = options.manualRunStatus ?? makeManualRunStatus();

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.includes('/api/auth/login')) {
        return Promise.resolve(
          axiosResponse({
            token: 'tok-stream',
            token_type: 'bearer',
            user_id: 7,
            email: 'stream@u.ru',
          }),
        );
      }
      if (url.startsWith('/api/onboarding/initial-run')) {
        initialRunCalls.push(url);
        const payload = options.getInitialRun
          ? options.getInitialRun(initialRunCalls.length)
          : initialRun;
        return Promise.resolve(axiosResponse(payload));
      }
      if (url.startsWith('/api/pipeline/manual-run')) {
        manualRunCalls.push(url);
        const payload = options.getManualRunStatus
          ? options.getManualRunStatus(manualRunCalls.length)
          : manualRunStatus;
        return Promise.resolve(axiosResponse(payload));
      }
      if (url.startsWith('/api/feed')) {
        feedCalls.push(url);
        return Promise.resolve(
          axiosResponse({
            items: options.initialItems ?? [],
            total: (options.initialItems ?? []).length,
            limit: 20,
            offset: 0,
          }),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    return { feedCalls, initialRunCalls, manualRunCalls };
  }

  it('replaces skeleton and auto-inserts card_ready at top when empty or scrollY <= 120', async () => {
    setupHttpMock({ initialItems: [] });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0];
    expect(stream.url).toBe('/api/feed/stream');
    expect(stream.withCredentials).toBe(true);

    act(() => {
      stream.emitOpen();
    });
    expect(store.getState().feed.streamStatus).toBe('connected');

    act(() => {
      stream.emitMessage(
        'card_ready',
        makeCardReadyEvent(makeFeedItem(101, 'Первая потоковая новость')),
      );
    });

    expect(
      await screen.findByText('Первая потоковая новость'),
    ).toBeInTheDocument();

    setWindowScrollY(100);
    act(() => {
      stream.emitMessage(
        'card_ready',
        makeCardReadyEvent(makeFeedItem(102, 'Вторая потоковая новость')),
      );
    });

    const headings = screen.getAllByRole('heading', { level: 2 });
    expect(headings[0]).toHaveTextContent('Вторая потоковая новость');
    expect(headings[1]).toHaveTextContent('Первая потоковая новость');
    expect(screen.queryByRole('button', { name: /Показать новые/ })).toBeNull();
  });

  it('buffers card_ready behind Показать новые (N) at scrollY > 120 and flushes without scroll jump', async () => {
    setupHttpMock({
      initialItems: [makeFeedItem(10, 'Старая новость')],
    });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Старая новость')).toBeInTheDocument();
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });

    const stream = MockEventSource.instances[0];
    act(() => {
      stream.emitOpen();
    });

    setWindowScrollY(360);
    act(() => {
      stream.emitMessage(
        'card_ready',
        makeCardReadyEvent(makeFeedItem(11, 'Свежая отложенная #1')),
      );
      stream.emitMessage(
        'card_ready',
        makeCardReadyEvent(makeFeedItem(12, 'Свежая отложенная #2')),
      );
      // Duplicate of #12 must not inflate the counter
      stream.emitMessage(
        'card_ready',
        makeCardReadyEvent(makeFeedItem(12, 'Свежая отложенная #2 (обновлено)')),
      );
    });

    const flushButton = await screen.findByRole('button', {
      name: 'Показать новые (2)',
    });
    expect(flushButton).toBeInTheDocument();
    expect(screen.queryByText('Свежая отложенная #1')).not.toBeInTheDocument();
    expect(scrollToMock).not.toHaveBeenCalled();

    fireEvent.click(flushButton);

    await waitFor(() => {
      expect(
        screen.queryByRole('button', { name: /Показать новые/ }),
      ).not.toBeInTheDocument();
    });
    const headings = screen.getAllByRole('heading', { level: 2 });
    expect(headings[0]).toHaveTextContent('Свежая отложенная #2 (обновлено)');
    expect(headings[1]).toHaveTextContent('Свежая отложенная #1');
    expect(headings[2]).toHaveTextContent('Старая новость');
    expect(scrollToMock).toHaveBeenCalledWith(
      expect.objectContaining({ top: 0 }),
    );
  });

  it('preserves active search and filters by debouncing silent feed refresh instead of blind-inserting', async () => {
    const { feedCalls } = setupHttpMock({
      initialItems: [makeFeedItem(50, 'Совпадение по Rust')],
    });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));
    store.dispatch(setFeedQuery('Rust'));
    store.dispatch(setFeedFilters({ sourceTypes: ['habr'] }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Совпадение по Rust')).toBeInTheDocument();
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const initialFeedCalls = feedCalls.length;
    const stream = MockEventSource.instances[0];

    act(() => {
      stream.emitOpen();
      stream.emitMessage(
        'card_ready',
        makeCardReadyEvent(makeFeedItem(99, 'Несвязанная новость')),
      );
    });

    expect(screen.queryByText('Несвязанная новость')).not.toBeInTheDocument();

    await waitFor(() => {
      expect(feedCalls.length).toBeGreaterThan(initialFeedCalls);
    });
    const lastUrl = feedCalls[feedCalls.length - 1];
    expect(lastUrl).toContain('q=Rust');
    expect(lastUrl).toContain('source_type=habr');
  });

  it('falls back to visibility-aware polling on EventSource error and attempts bounded reconnect', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { feedCalls } = setupHttpMock({
      initialItems: [makeFeedItem(1, 'Базовая новость')],
    });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const firstStream = MockEventSource.instances[0];
    const baselineFeedCalls = feedCalls.length;

    act(() => {
      firstStream.emitError();
    });

    expect(firstStream.closed).toBe(true);
    expect(store.getState().feed.streamStatus).toBe('fallback_polling');

    // Hidden tab skips polling tick
    setDocumentVisibility('hidden');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(feedCalls.length).toBe(baselineFeedCalls);

    // Reconnect attempt fires after 3000ms backoff
    expect(MockEventSource.instances).toHaveLength(2);

    // Visible tab triggers fallback feed poll
    setDocumentVisibility('visible');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(feedCalls.length).toBeGreaterThan(baselineFeedCalls);
  });

  it('closes stream cleanly and reloads feed exactly once on terminal onboarding run_status', async () => {
    const { feedCalls, initialRunCalls } = setupHttpMock({
      initialItems: [makeFeedItem(1, 'Первая карточка')],
      getInitialRun: (callIndex) =>
        callIndex === 1
          ? makeInitialRun({ status: 'running', is_active: true, generation: 1 })
          : makeInitialRun({
              status: 'completed',
              is_active: false,
              generation: 1,
              sources_processed: 3,
              items_collected: 5,
              items_analyzed: 5,
            }),
    });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0];
    act(() => {
      stream.emitOpen();
    });

    const feedCallsBefore = feedCalls.length;
    const statusCallsBefore = initialRunCalls.length;

    act(() => {
      stream.emitMessage('run_status', {
        run_kind: 'onboarding',
        run_id: null,
        generation: 1,
        status: 'completed',
        is_active: false,
        reason_code: null,
        sources_total: 3,
        sources_processed: 3,
        sources_failed: 0,
        items_collected: 5,
        items_analyzed: 5,
        items_reused: 0,
      });
    });

    expect(stream.closed).toBe(true);
    expect(store.getState().feed.streamStatus).toBe('idle');
    await waitFor(() => {
      expect(initialRunCalls.length).toBeGreaterThan(statusCallsBefore);
      expect(store.getState().onboarding.run?.is_active).toBe(false);
    });
    expect(feedCalls.length - feedCallsBefore).toBe(1);
  });

  it('accepts manual card_ready with generation: null and rejects malformed SSE identities', async () => {
    setupHttpMock({
      initialItems: [],
      initialRun: makeInitialRun({ status: 'completed', is_active: false }),
      manualRunStatus: makeManualRunStatus({
        active_run_source: 'manual',
        last_run: {
          id: 42,
          status: 'running',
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
          message: 'Обновляем источники',
          queued_at: '2026-12-22T12:00:00Z',
          started_at: '2026-12-22T12:00:01Z',
          completed_at: null,
          updated_at: '2026-12-22T12:00:02Z',
        },
      }),
    });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0];
    act(() => {
      stream.emitOpen();
    });

    act(() => {
      // Malformed payloads must all be ignored
      stream.emitMessage('card_ready', {
        run_kind: 'onboarding',
        run_id: 42,
        generation: null,
        card: makeFeedItem(201, 'Невалидный onboarding'),
        progress: {
          sources_total: 2,
          sources_processed: 1,
          sources_failed: 0,
          items_collected: 1,
          items_analyzed: 1,
          items_reused: 0,
        },
      });
      stream.emitMessage('card_ready', {
        run_kind: 'manual',
        run_id: null,
        generation: 1,
        card: makeFeedItem(202, 'Невалидный manual'),
        progress: {
          sources_total: 2,
          sources_processed: 1,
          sources_failed: 0,
          items_collected: 1,
          items_analyzed: 1,
          items_reused: 0,
        },
      });
      stream.emitMessage('card_ready', {
        run_kind: 'scheduled',
        run_id: 42,
        generation: 1,
        card: makeFeedItem(203, 'Неизвестный run_kind'),
        progress: {
          sources_total: 2,
          sources_processed: 1,
          sources_failed: 0,
          items_collected: 1,
          items_analyzed: 1,
          items_reused: 0,
        },
      });
      stream.emitMessage('card_ready', {
        run_kind: 'manual',
        run_id: '42',
        generation: null,
        card: makeFeedItem(204, 'Нечисловой run_id'),
        progress: {
          sources_total: 2,
          sources_processed: 1,
          sources_failed: 0,
          items_collected: 1,
          items_analyzed: 1,
          items_reused: 0,
        },
      });
      stream.emitMessage('run_status', {
        run_kind: 'manual',
        run_id: null,
        generation: null,
        status: 'completed',
        is_active: false,
        reason_code: null,
        sources_total: 2,
        sources_processed: 2,
        sources_failed: 0,
        items_collected: 2,
        items_analyzed: 2,
        items_reused: 0,
      });
    });

    expect(stream.closed).toBe(false);
    expect(screen.queryByText('Невалидный onboarding')).not.toBeInTheDocument();
    expect(screen.queryByText('Невалидный manual')).not.toBeInTheDocument();
    expect(screen.queryByText('Неизвестный run_kind')).not.toBeInTheDocument();
    expect(screen.queryByText('Нечисловой run_id')).not.toBeInTheDocument();

    // Real backend manual card_ready payload (run_id: number, generation: null)
    act(() => {
      stream.emitMessage(
        'card_ready',
        makeCardReadyEvent(makeFeedItem(205, 'Валидная manual новость'), {
          run_kind: 'manual',
          run_id: 42,
          generation: null,
        }),
      );
    });

    expect(
      await screen.findByText('Валидная manual новость'),
    ).toBeInTheDocument();
  });

  it('updates active onboarding progress counters from non-terminal SSE run_status and ignores stale/mismatched generation', async () => {
    setupHttpMock({
      initialItems: [],
      initialRun: makeInitialRun({
        status: 'queued',
        is_active: true,
        generation: 2,
        sources_total: 4,
        sources_processed: 0,
        sources_failed: 0,
        items_collected: 0,
        items_analyzed: 0,
        items_reused: 0,
      }),
    });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0];
    act(() => {
      stream.emitOpen();
    });

    act(() => {
      stream.emitMessage('run_status', {
        run_kind: 'onboarding',
        run_id: null,
        generation: 2,
        status: 'running',
        is_active: true,
        reason_code: null,
        sources_total: 4,
        sources_processed: 2,
        sources_failed: 1,
        items_collected: 7,
        items_analyzed: 3,
        items_reused: 1,
      });
    });

    expect(store.getState().onboarding.run).toMatchObject({
      generation: 2,
      status: 'running',
      is_active: true,
      sources_total: 4,
      sources_processed: 2,
      sources_failed: 1,
      items_collected: 7,
      items_analyzed: 3,
      items_reused: 1,
    });

    // Stale generation and regressed counters must not overwrite newer state
    act(() => {
      stream.emitMessage('run_status', {
        run_kind: 'onboarding',
        run_id: null,
        generation: 1,
        status: 'queued',
        is_active: true,
        reason_code: null,
        sources_total: 1,
        sources_processed: 0,
        sources_failed: 0,
        items_collected: 0,
        items_analyzed: 0,
        items_reused: 0,
      });
      stream.emitMessage('run_status', {
        run_kind: 'onboarding',
        run_id: null,
        generation: 2,
        status: 'queued',
        is_active: true,
        reason_code: null,
        sources_total: 4,
        sources_processed: 1,
        sources_failed: 0,
        items_collected: 2,
        items_analyzed: 1,
        items_reused: 0,
      });
    });

    expect(store.getState().onboarding.run).toMatchObject({
      generation: 2,
      status: 'running',
      is_active: true,
      sources_total: 4,
      sources_processed: 2,
      sources_failed: 1,
      items_collected: 7,
      items_analyzed: 3,
      items_reused: 1,
    });
  });

  it('updates active manual progress counters, guards mismatched run_id, and reloads feed once on terminal manual run_status', async () => {
    const { feedCalls, manualRunCalls } = setupHttpMock({
      initialItems: [makeFeedItem(1, 'Базовая карточка')],
      initialRun: makeInitialRun({ status: 'completed', is_active: false }),
      getManualRunStatus: (callIndex) =>
        callIndex === 1
          ? makeManualRunStatus({
              active_run_source: 'manual',
              last_run: {
                id: 42,
                status: 'queued',
                is_active: true,
                has_updates: false,
                sources_total: 3,
                sources_processed: 0,
                sources_failed: 0,
                items_collected: 0,
                items_analyzed: 0,
                items_reused: 0,
                scores_updated: 0,
                reason_code: null,
                message: 'Обновляем ленту',
                queued_at: '2026-12-22T12:00:00Z',
                started_at: null,
                completed_at: null,
                updated_at: '2026-12-22T12:00:01Z',
              },
            })
          : makeManualRunStatus({
              can_run: false,
              block_reason: 'cooldown',
              active_run_source: null,
              last_run: {
                id: 42,
                status: 'completed',
                is_active: false,
                has_updates: true,
                sources_total: 3,
                sources_processed: 3,
                sources_failed: 0,
                items_collected: 6,
                items_analyzed: 4,
                items_reused: 2,
                scores_updated: 4,
                reason_code: null,
                message: 'Лента обновлена',
                queued_at: '2026-12-22T12:00:00Z',
                started_at: '2026-12-22T12:00:01Z',
                completed_at: '2026-12-22T12:00:10Z',
                updated_at: '2026-12-22T12:00:10Z',
              },
            }),
    });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0];
    act(() => {
      stream.emitOpen();
    });

    act(() => {
      stream.emitMessage('run_status', {
        run_kind: 'manual',
        run_id: 42,
        generation: null,
        status: 'running',
        is_active: true,
        reason_code: null,
        sources_total: 3,
        sources_processed: 2,
        sources_failed: 0,
        items_collected: 6,
        items_analyzed: 3,
        items_reused: 1,
      });
      // Mismatched run_id must be ignored
      stream.emitMessage('run_status', {
        run_kind: 'manual',
        run_id: 41,
        generation: null,
        status: 'queued',
        is_active: true,
        reason_code: null,
        sources_total: 1,
        sources_processed: 0,
        sources_failed: 0,
        items_collected: 0,
        items_analyzed: 0,
        items_reused: 0,
      });
    });

    expect(store.getState().manualRun.status?.last_run).toMatchObject({
      id: 42,
      status: 'running',
      is_active: true,
      sources_total: 3,
      sources_processed: 2,
      sources_failed: 0,
      items_collected: 6,
      items_analyzed: 3,
      items_reused: 1,
    });

    const feedCallsBefore = feedCalls.length;
    const manualCallsBefore = manualRunCalls.length;

    act(() => {
      stream.emitMessage('run_status', {
        run_kind: 'manual',
        run_id: 42,
        generation: null,
        status: 'completed',
        is_active: false,
        reason_code: null,
        sources_total: 3,
        sources_processed: 3,
        sources_failed: 0,
        items_collected: 6,
        items_analyzed: 4,
        items_reused: 2,
      });
    });

    expect(stream.closed).toBe(true);
    await waitFor(() => {
      expect(manualRunCalls.length).toBeGreaterThan(manualCallsBefore);
      expect(store.getState().manualRun.status?.last_run?.is_active).toBe(false);
    });
    expect(feedCalls.length - feedCallsBefore).toBe(1);
  });

  it('still reloads feed when terminal onboarding transition happens via polling after SSE failure', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let completed = false;
    const { feedCalls } = setupHttpMock({
      initialItems: [makeFeedItem(1, 'Карточка')],
      getInitialRun: () =>
        completed
          ? makeInitialRun({
              status: 'completed',
              is_active: false,
              generation: 1,
              sources_processed: 3,
            })
          : makeInitialRun({ status: 'running', is_active: true, generation: 1 }),
    });
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'stream@u.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0];
    act(() => {
      stream.emitError();
    });

    const feedCallsBefore = feedCalls.length;
    completed = true;

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });

    await waitFor(() => {
      expect(store.getState().onboarding.run?.is_active).toBe(false);
      expect(feedCalls.length).toBeGreaterThan(feedCallsBefore);
    });
  });
});
