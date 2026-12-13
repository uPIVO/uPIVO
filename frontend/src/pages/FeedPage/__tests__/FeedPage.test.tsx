import { StrictMode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { FeedPage } from '../FeedPage';

function jsonResponse(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('FeedPage', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('completes initial feed load under React StrictMode without stalling', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock.mockImplementation((input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/auth/login')) {
        return Promise.resolve(
          jsonResponse({
            token: 'tok-1',
            token_type: 'bearer',
            user_id: 1,
            email: 'u@e.ru',
          }),
        );
      }
      if (init?.signal?.aborted) {
        return Promise.reject(new DOMException('Aborted', 'AbortError'));
      }
      if (url.startsWith('/api/feed')) {
        return new Promise((resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'));
          });
          queueMicrotask(() => {
            if (!init?.signal?.aborted) {
              resolve(
                jsonResponse({
                  items: [
                    {
                      id: 101,
                      title: 'Новость в StrictMode',
                      summary: 'Краткая сводка',
                      published_at: '2026-12-11T10:00:00Z',
                      source: { id: 1, name: 'Habr', type: 'habr' },
                      original_url: 'https://habr.com/ru/articles/101/',
                      is_cluster: false,
                      cluster_id: null,
                      items_count: 1,
                      related_sources: [],
                      preview_image: null,
                    },
                  ],
                  total: 1,
                  limit: 20,
                  offset: 0,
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
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>
      </StrictMode>,
    );

    expect(await screen.findByText('Новость в StrictMode')).toBeInTheDocument();
    expect(store.getState().feed.status).toBe('succeeded');
    expect(store.getState().feed.error).toBeNull();
  });

  it('aborts in-flight feed request on unmount and resets status cleanly', async () => {
    let capturedSignal: AbortSignal | null | undefined;
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          token: 'tok-1',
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
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(store.getState().feed.status).toBe('loading');
    unmount();

    expect(capturedSignal?.aborted).toBe(true);
    await waitFor(() => {
      expect(store.getState().feed.status).toBe('idle');
    });
    expect(store.getState().feed.error).toBeNull();
  });
});
