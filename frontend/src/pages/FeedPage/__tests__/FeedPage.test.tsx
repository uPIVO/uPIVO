import { StrictMode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '../../../api/client';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { axiosCanceledError, axiosResponse } from '../../../test/httpMock';
import { FeedPage } from '../FeedPage';

describe('FeedPage', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('completes initial feed load under React StrictMode without stalling', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock.mockImplementation((config) => {
      const url = config.url ?? '';
      const signal =
        config.signal instanceof AbortSignal ? config.signal : undefined;
      if (url.includes('/api/auth/login')) {
        return Promise.resolve(
          axiosResponse({
            token: 'tok-1',
            token_type: 'bearer',
            user_id: 1,
            email: 'u@e.ru',
          }),
        );
      }
      if (signal?.aborted) {
        return Promise.reject(axiosCanceledError());
      }
      if (url.startsWith('/api/feed')) {
        return new Promise((resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(axiosCanceledError());
          });
          queueMicrotask(() => {
            if (!signal?.aborted) {
              resolve(
                axiosResponse({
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
    let capturedSignal: AbortSignal | undefined;
    const requestMock = vi.spyOn(httpClient, 'request');
    requestMock
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-1',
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
