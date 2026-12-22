import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { httpClient } from '../../../api/client';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { axiosResponse } from '../../../test/httpMock';
import type { FeedItemDetail } from '../../../types/api';
import { BreakdownPage } from '../BreakdownPage';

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

function setDocumentVisibility(state: DocumentVisibilityState): void {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    get: () => state,
  });
}

function makeDetail(overrides: Partial<FeedItemDetail> = {}): FeedItemDetail {
  return {
    id: 104,
    title: 'Новость с фоновым обогащением',
    summary: 'Короткий лид новости.',
    deep_summary: 'Подробный разбор материала, уже готовый для чтения.',
    body_text: 'Исходный текст новости.',
    author: 'Автор',
    published_at: '2026-12-22T12:00:00Z',
    original_url: 'https://habr.com/ru/articles/104/',
    source: { id: 1, name: 'Habr', type: 'habr' },
    tags: ['AI'],
    extracted_entities: null,
    is_cluster: false,
    cluster_id: null,
    items_count: 1,
    related_items: [],
    images: [],
    community_opinion: null,
    comments: [],
    enrichment: { media: 'pending', opinion: 'pending' },
    ...overrides,
  };
}

function renderBreakdown(store: ReturnType<typeof createAppStore>, itemId = 104) {
  return render(
    <Provider store={store}>
      <MemoryRouter initialEntries={[`/item/${itemId}`]}>
        <Routes>
          <Route path="/item/:id" element={<BreakdownPage />} />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );
}

describe('BreakdownPage background enrichment', () => {
  const originalEventSource = globalThis.EventSource;

  beforeEach(() => {
    MockEventSource.instances = [];
    globalThis.EventSource =
      MockEventSource as unknown as typeof globalThis.EventSource;
    setDocumentVisibility('visible');
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
    globalThis.EventSource = originalEventSource;
    setDocumentVisibility('visible');
  });

  function setupHttpMock(getCurrentDetail: () => FeedItemDetail) {
    let detailCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.includes('/api/auth/login')) {
        return Promise.resolve(
          axiosResponse({
            token: 'tok-enrich',
            token_type: 'bearer',
            user_id: 7,
            email: 'enrich@u.ru',
          }),
        );
      }
      if (/^\/api\/feed\/104(\?|$)/.test(url)) {
        detailCalls += 1;
        return Promise.resolve(axiosResponse(getCurrentDetail()));
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    return {
      getDetailCalls: () => detailCalls,
    };
  }

  it('renders cleanly at 0 images with subtle pending indicators and Мнение сообщества heading', async () => {
    setupHttpMock(() => makeDetail());
    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'enrich@u.ru', password: '123' }));

    renderBreakdown(store);

    expect(
      await screen.findByText('Новость с фоновым обогащением'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
    expect(screen.getByText('Загружаем изображения…')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Мнение сообщества' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Анализируем комментарии и формируем мнение сообщества…'),
    ).toBeInTheDocument();

    const statuses = screen.getAllByRole('status');
    for (const status of statuses) {
      expect(status).toHaveAttribute('aria-live', 'polite');
    }

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    expect(MockEventSource.instances[0].url).toBe('/api/feed/104/events');
    expect(MockEventSource.instances[0].withCredentials).toBe(true);
  });

  it('auto-hydrates images and community opinion on item_enriched without skeleton flash', async () => {
    let currentDetail = makeDetail();
    const { getDetailCalls } = setupHttpMock(() => currentDetail);

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'enrich@u.ru', password: '123' }));

    renderBreakdown(store);
    expect(
      await screen.findByText('Новость с фоновым обогащением'),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });

    const stream = MockEventSource.instances[0];
    const callsBefore = getDetailCalls();

    currentDetail = makeDetail({
      images: [
        {
          id: 501,
          url: 'https://cdn.example.com/photo.jpg',
          mime_type: 'image/jpeg',
          width: 1200,
          height: 630,
          is_primary: true,
          position: 0,
          caption: 'Иллюстрация новости',
        },
      ],
      community_opinion: {
        summary: 'Читатели отмечают высокую практическую пользу.',
        comment_count: 5,
        generated_at: '2026-12-22T12:01:00Z',
      },
      enrichment: { media: 'completed', opinion: 'completed' },
    });

    act(() => {
      stream.emitMessage('item_enriched', {
        kind: 'feed_item',
        unit_id: 104,
        media: 'completed',
        opinion: 'completed',
        images_count: 1,
        has_opinion: true,
        updated_at: '2026-12-22T12:01:00Z',
      });
    });

    // Existing content remains visible immediately (no skeleton flash)
    expect(
      screen.getByText('Новость с фоновым обогащением'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Подробный разбор материала, уже готовый для чтения.'),
    ).toBeInTheDocument();
    expect(stream.closed).toBe(true);

    await waitFor(() => {
      expect(getDetailCalls()).toBe(callsBefore + 1);
      expect(screen.getByRole('img')).toHaveAttribute(
        'src',
        'https://cdn.example.com/photo.jpg',
      );
      expect(
        screen.getByText('Читатели отмечают высокую практическую пользу.'),
      ).toBeInTheDocument();
    });
    expect(screen.queryByText('Загружаем изображения…')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Анализируем комментарии и формируем мнение сообщества…'),
    ).not.toBeInTheDocument();
  });

  it('falls back to bounded 2500ms polling (60s max) on SSE error and clears pending indicator on timeout', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { getDetailCalls } = setupHttpMock(() => makeDetail());

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'enrich@u.ru', password: '123' }));

    renderBreakdown(store);
    expect(
      await screen.findByText('Новость с фоновым обогащением'),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });

    const stream = MockEventSource.instances[0];
    const baselineCalls = getDetailCalls();

    act(() => {
      stream.emitError();
    });
    expect(stream.closed).toBe(true);

    // Hidden tab skips polling tick
    setDocumentVisibility('hidden');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    expect(getDetailCalls()).toBe(baselineCalls);

    // Visible tab polls at 2500ms interval
    setDocumentVisibility('visible');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    expect(getDetailCalls()).toBe(baselineCalls + 1);

    // Advance past 60s total cap
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    const callsAfterTimeout = getDetailCalls();

    expect(screen.queryByText('Загружаем изображения…')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Анализируем комментарии и формируем мнение сообщества…'),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/Не удалось/)).not.toBeInTheDocument();

    // No further polling after timeout
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(getDetailCalls()).toBe(callsAfterTimeout);
  });

  it('clears pending indicators gracefully on failed / not_applicable without error state', async () => {
    const { getDetailCalls } = setupHttpMock(() => makeDetail());

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'enrich@u.ru', password: '123' }));

    renderBreakdown(store);
    expect(
      await screen.findByText('Новость с фоновым обогащением'),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });

    const stream = MockEventSource.instances[0];
    const callsBefore = getDetailCalls();

    act(() => {
      stream.emitMessage('item_enriched', {
        kind: 'feed_item',
        unit_id: 104,
        media: 'failed',
        opinion: 'not_applicable',
        images_count: 0,
        has_opinion: false,
        updated_at: '2026-12-22T12:01:00Z',
      });
    });

    expect(stream.closed).toBe(true);
    expect(getDetailCalls()).toBe(callsBefore);
    expect(screen.queryByText('Загружаем изображения…')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Анализируем комментарии и формируем мнение сообщества…'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'Мнение сообщества' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/ошибк/i)).not.toBeInTheDocument();
  });

  it('closes SSE stream cleanly on unmount', async () => {
    setupHttpMock(() => makeDetail());

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'enrich@u.ru', password: '123' }));

    const { unmount } = renderBreakdown(store);
    expect(
      await screen.findByText('Новость с фоновым обогащением'),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });

    const stream = MockEventSource.instances[0];
    expect(stream.closed).toBe(false);

    unmount();
    expect(stream.closed).toBe(true);
  });
});
