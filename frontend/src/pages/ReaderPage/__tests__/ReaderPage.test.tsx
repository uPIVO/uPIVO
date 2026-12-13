import { StrictMode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { ReaderPage } from '../ReaderPage';

function jsonResponse(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ReaderPage', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('renders plain-text paragraphs, domain header, and external link', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: 30,
          title: 'Заголовок первоисточника',
          summary: 'Краткое описание',
          body_text: 'Первый абзац текста.\n\nВторой абзац текста.',
          author: 'Автор',
          published_at: '2026-12-11T10:00:00Z',
          original_url: 'https://www.habr.com/ru/articles/30/',
          source: { id: 1, name: 'Habr', type: 'habr' },
          tags: [],
          extracted_entities: null,
          is_cluster: false,
          cluster_id: null,
          items_count: 1,
          related_items: [],
          images: [],
        }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/30/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('habr.com/ru/articles/30'),
    ).toBeInTheDocument();
    expect(screen.getByText('Первый абзац текста.')).toBeInTheDocument();
    expect(screen.getByText('Второй абзац текста.')).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Открыть в браузере' }),
    ).toHaveAttribute('href', 'https://www.habr.com/ru/articles/30/');
  });

  it('shows fallback CTA when body_text is empty', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: 31,
          title: 'Пост без полного текста',
          summary: 'Доступна только выжимка',
          body_text: '',
          author: null,
          published_at: null,
          original_url: 'https://t.me/channel/31',
          source: { id: 2, name: 'Telegram', type: 'telegram' },
          tags: [],
          extracted_entities: null,
          is_cluster: false,
          cluster_id: null,
          items_count: 1,
          related_items: [],
          images: [],
        }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/31/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('Доступна только выжимка'),
    ).toBeInTheDocument();
    const links = screen.getAllByRole('link', { name: 'Открыть в браузере' });
    expect(links.length).toBeGreaterThanOrEqual(2);
    expect(links[links.length - 1]).toHaveAttribute(
      'href',
      'https://t.me/channel/31',
    );
  });

  it('shows not-found state for invalid item id without infinite skeleton', () => {
    const store = createAppStore();

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/abc/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('Материал не найден')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Вернуться в ленту' }),
    ).toBeInTheDocument();
  });

  it('completes initial detail load under React StrictMode without stalling', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock.mockImplementation((input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/auth/login')) {
        return Promise.resolve(
          jsonResponse({
            token: 't',
            token_type: 'bearer',
            user_id: 1,
            email: 'u@e.ru',
          }),
        );
      }
      if (url.startsWith('/api/feed/35')) {
        return new Promise((resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'));
          });
          queueMicrotask(() => {
            if (!init?.signal?.aborted) {
              resolve(
                jsonResponse({
                  id: 35,
                  title: 'Статья в StrictMode',
                  summary: 'Выжимка',
                  body_text: 'Текст статьи в StrictMode.',
                  author: 'Автор',
                  published_at: '2026-12-11T10:00:00Z',
                  original_url: 'https://habr.com/ru/articles/35/',
                  source: { id: 1, name: 'Habr', type: 'habr' },
                  tags: [],
                  extracted_entities: null,
                  is_cluster: false,
                  cluster_id: null,
                  items_count: 1,
                  related_items: [],
                  images: [],
                }),
              );
            }
          });
        });
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          jsonResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      return Promise.resolve(jsonResponse([]));
    });

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

    render(
      <StrictMode>
        <Provider store={store}>
          <MemoryRouter initialEntries={['/item/35/source_reader']}>
            <Routes>
              <Route path="/item/:id/source_reader" element={<ReaderPage />} />
            </Routes>
          </MemoryRouter>
        </Provider>
      </StrictMode>,
    );

    expect(
      await screen.findByText('Текст статьи в StrictMode.'),
    ).toBeInTheDocument();
    expect(store.getState().feed.detailStatus[35]).toBe('succeeded');
    expect(store.getState().feed.detailError[35]).toBeNull();
  });

  it('aborts in-flight detail request on unmount and resets detailStatus cleanly', async () => {
    let capturedSignal: AbortSignal | null | undefined;
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockImplementationOnce((_input, init) => {
        capturedSignal = init?.signal;
        return new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'));
          });
        });
      });

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

    const { unmount } = render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/36/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(store.getState().feed.detailStatus[36]).toBe('loading');
    unmount();

    expect(capturedSignal?.aborted).toBe(true);
    await waitFor(() => {
      expect(store.getState().feed.detailStatus[36]).toBe('idle');
    });
    expect(store.getState().feed.detailError[36]).toBeNull();
  });
});
