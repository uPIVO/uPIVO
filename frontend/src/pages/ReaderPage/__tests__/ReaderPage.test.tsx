import { StrictMode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes, useNavigationType } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '../../../api/client';
import { Toast } from '../../../components/Toast/Toast';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { axiosCanceledError, axiosResponse } from '../../../test/httpMock';
import { BreakdownPage } from '../../BreakdownPage/BreakdownPage';
import { ReaderPage } from '../ReaderPage';

describe('ReaderPage', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('renders plain-text paragraphs, domain header, and external link', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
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
      )
      .mockResolvedValueOnce(
        axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
      )
      .mockResolvedValueOnce(axiosResponse([]));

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
    expect(screen.getByText(/11 дек, \d{2}:\d{2} · 1 мин чтения$/)).toBeInTheDocument();
    expect(screen.getByText('Первый абзац текста.')).toBeInTheDocument();
    expect(screen.getByText('Второй абзац текста.')).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Открыть в браузере' }),
    ).toHaveAttribute('href', 'https://www.habr.com/ru/articles/30/');
  });

  it('shows fallback CTA when body_text is empty', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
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
      )
      .mockResolvedValueOnce(
        axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
      )
      .mockResolvedValueOnce(axiosResponse([]));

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
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock.mockImplementation((config) => {
      const url = config.url ?? '';
      const signal =
        config.signal instanceof AbortSignal ? config.signal : undefined;
      if (url.includes('/api/auth/login')) {
        return Promise.resolve(
          axiosResponse({
            token: 't',
            token_type: 'bearer',
            user_id: 1,
            email: 'u@e.ru',
          }),
        );
      }
      if (url.startsWith('/api/feed/35')) {
        return new Promise((resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(axiosCanceledError());
          });
          queueMicrotask(() => {
            if (!signal?.aborted) {
              resolve(
                axiosResponse({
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
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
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
    let capturedSignal: AbortSignal | undefined;
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockImplementationOnce((config) => {
        const signal =
          config.signal instanceof AbortSignal ? config.signal : undefined;
        capturedSignal = signal;
        return new Promise((_resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(axiosCanceledError());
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

  it('renders comments section when comments exist and works in guest mode with zero API calls', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    const store = createAppStore();
    store.dispatch({ type: 'auth/enterGuestMode' });

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/9001/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('t.me/ainewz/9001'),
    ).toBeInTheDocument();
    expect(screen.getByText('Комментарии (4)')).toBeInTheDocument();
    expect(screen.getByText('mikhail_dev')).toBeInTheDocument();
    expect(screen.getByText('+28')).toBeInTheDocument();
    expect(requestMock).not.toHaveBeenCalled();
  });

  it('copies URL to clipboard when clicking reader URL pill', async () => {
    const user = userEvent.setup();
    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    const store = createAppStore();
    store.dispatch({ type: 'auth/enterGuestMode' });

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/9001/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    const urlButton = await screen.findByRole('button', {
      name: /Скопировать ссылку:/i,
    });
    await user.click(urlButton);

    expect(writeTextMock).toHaveBeenCalledWith('https://t.me/ainewz/9001');
    expect(await screen.findByText('Ссылка скопирована')).toBeInTheDocument();
  });

  it('navigates /feed -> /item/:id -> /item/:id/source_reader -> back -> /item/:id -> back -> /feed without loop', async () => {
    const user = userEvent.setup();
    const store = createAppStore();
    store.dispatch({ type: 'auth/enterGuestMode' });

    render(
      <Provider store={store}>
        <MemoryRouter
          initialEntries={[
            '/feed',
            { pathname: '/item/9002', state: { from: '/feed' } },
          ]}
          initialIndex={1}
        >
          <Routes>
            <Route path="/feed" element={<div>FEED_SCREEN</div>} />
            <Route path="/item/:id" element={<BreakdownPage />} />
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    await user.click(
      await screen.findByRole('button', { name: 'Открыть первоисточник' }),
    );
    expect(await screen.findByText('habr.com/ru/articles/9002')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Назад' }));
    expect(
      await screen.findByRole('button', { name: 'Открыть первоисточник' }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Назад' }));
    expect(await screen.findByText('FEED_SCREEN')).toBeInTheDocument();
  });

  it('navigates Back to /item/:id with replace on direct URL load (default location key)', async () => {
    const user = userEvent.setup();
    const store = createAppStore();
    store.dispatch({ type: 'auth/enterGuestMode' });

    function FallbackView() {
      const navType = useNavigationType();
      return <div>BREAKDOWN_FALLBACK:{navType}</div>;
    }

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/9001/source_reader']}>
          <Routes>
            <Route path="/item/:id" element={<FallbackView />} />
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('t.me/ainewz/9001'),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Назад' }));
    expect(
      await screen.findByText('BREAKDOWN_FALLBACK:REPLACE'),
    ).toBeInTheDocument();
  });
});
