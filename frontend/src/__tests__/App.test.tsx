import { StrictMode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, type AxiosResponse } from 'axios';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { configureApiClient, httpClient } from '../api/client';
import { createAppStore } from '../store';
import {
  LEGACY_SESSION_STORAGE_KEY,
  checkSessionThunk,
  sessionExpired,
} from '../store/authSlice';
import {
  axiosCanceledError,
  axiosHttpError,
  axiosResponse,
} from '../test/httpMock';

function renderApp(initialPath: string) {
  const store = createAppStore();
  configureApiClient({
    onUnauthorized: () => {
      store.dispatch(sessionExpired());
    },
  });

  render(
    <StrictMode>
      <Provider store={store}>
        <MemoryRouter initialEntries={[initialPath]}>
          <App />
        </MemoryRouter>
      </Provider>
    </StrictMode>,
  );

  return store;
}

describe('App startup session hydration', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('shows loading state while checking session and keeps authenticated user on /feed under StrictMode (200)', async () => {
    localStorage.setItem(
      LEGACY_SESSION_STORAGE_KEY,
      JSON.stringify({ token: 'legacy-tok', userId: 99, email: 'old@e.ru' }),
    );

    const deferred: { resolve: ((value: AxiosResponse) => void) | null } = {
      resolve: null,
    };

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const signal =
        config.signal instanceof AbortSignal ? config.signal : undefined;

      if (signal?.aborted) {
        return Promise.reject(axiosCanceledError());
      }

      if (url === '/api/auth/me') {
        return new Promise((resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(axiosCanceledError());
          });
          deferred.resolve = resolve;
        });
      }

      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({
            items: [
              {
                id: 42,
                title: 'Загруженный материал после гидрации',
                summary: 'Краткое содержание',
                published_at: '2026-12-13T10:00:00Z',
                source: { id: 1, name: 'Habr', type: 'habr' },
                original_url: 'https://habr.com/ru/articles/42/',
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

      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }

      if (url.includes('/feedback')) {
        return Promise.resolve(axiosResponse([]));
      }

      return Promise.resolve(axiosResponse({}));
    });

    const store = renderApp('/feed');

    expect(screen.getByRole('status')).toHaveTextContent('Проверяем сессию…');
    expect(screen.queryByRole('button', { name: 'Войти' })).toBeNull();

    deferred.resolve?.(
      axiosResponse({ user_id: 7, email: 'user@example.com' }),
    );

    expect(
      await screen.findByText('Загруженный материал после гидрации'),
    ).toBeInTheDocument();
    expect(store.getState().auth.initStatus).toBe('ready');
    expect(store.getState().auth.session).toEqual({
      userId: 7,
      email: 'user@example.com',
      isGuest: false,
      guestUnrestrictedMode: false,
    });
    expect(localStorage.getItem(LEGACY_SESSION_STORAGE_KEY)).toBeNull();
    expect(
      Object.keys(localStorage).filter((key) => key !== 'upivo_feed_cache_v1'),
    ).toEqual([]);
    expect(sessionStorage.length).toBe(0);
  });

  it('redirects unauthenticated guest from /feed to /login on 401 without session-expired notice and removes legacy key', async () => {
    localStorage.setItem(
      LEGACY_SESSION_STORAGE_KEY,
      JSON.stringify({ token: 'legacy-tok', userId: 7, email: 'old@e.ru' }),
    );

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const signal =
        config.signal instanceof AbortSignal ? config.signal : undefined;
      if (signal?.aborted) {
        return Promise.reject(axiosCanceledError());
      }
      if (config.url === '/api/auth/me') {
        return Promise.reject(axiosHttpError({ detail: 'Unauthorized' }, 401));
      }
      return Promise.resolve(axiosResponse({}));
    });

    const store = renderApp('/feed');

    expect(
      await screen.findByRole('button', { name: 'Войти' }),
    ).toBeInTheDocument();
    expect(screen.queryByText('Сессия истекла, войдите снова')).toBeNull();
    expect(store.getState().auth.initStatus).toBe('ready');
    expect(store.getState().auth.session).toBeNull();
    expect(store.getState().auth.sessionNotice).toBeNull();
    expect(localStorage.getItem(LEGACY_SESSION_STORAGE_KEY)).toBeNull();
  });

  it('shows recoverable connection error state with Retry button on network/5xx failure and recovers on retry', async () => {
    const user = userEvent.setup();
    let meAttempts = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const signal =
        config.signal instanceof AbortSignal ? config.signal : undefined;

      if (signal?.aborted) {
        return Promise.reject(axiosCanceledError());
      }

      if (url === '/api/auth/me') {
        return new Promise((resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(axiosCanceledError());
          });
          queueMicrotask(() => {
            if (signal?.aborted) {
              return;
            }
            meAttempts += 1;
            if (meAttempts === 1) {
              reject(new AxiosError('Network Error', AxiosError.ERR_NETWORK));
              return;
            }
            if (meAttempts >= 2 && meAttempts <= 4) {
              reject(axiosHttpError({ detail: 'Service Unavailable' }, 503));
              return;
            }
            resolve(axiosResponse({ user_id: 7, email: 'user@example.com' }));
          });
        });
      }

      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }

      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }

      return Promise.resolve(axiosResponse([]));
    });

    const store = renderApp('/feed');

    expect(
      await screen.findByText('Не удалось подключиться к серверу'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Войти' })).toBeNull();
    expect(store.getState().auth.initStatus).toBe('error');

    const retryButton = screen.getByRole('button', { name: 'Повторить' });
    await user.click(retryButton);

    expect(
      await screen.findByText('Service Unavailable', {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(store.getState().auth.initStatus).toBe('error');

    await user.click(screen.getByRole('button', { name: 'Повторить' }));

    await waitFor(() => {
      expect(store.getState().auth.initStatus).toBe('ready');
    });
    expect(store.getState().auth.session).toEqual({
      userId: 7,
      email: 'user@example.com',
      isGuest: false,
      guestUnrestrictedMode: false,
    });
    expect(
      await screen.findByText(/В\s+ленте пока пусто/),
    ).toBeInTheDocument();
  });

  it('automatically retries checkSession on transient 502/503 without showing BootErrorView', async () => {
    let meAttempts = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const signal =
        config.signal instanceof AbortSignal ? config.signal : undefined;

      if (signal?.aborted) {
        return Promise.reject(axiosCanceledError());
      }

      if (url === '/api/auth/me') {
        meAttempts += 1;
        if (meAttempts === 1) {
          return Promise.reject(axiosHttpError({ detail: 'Bad Gateway' }, 502));
        }
        if (meAttempts === 2) {
          return Promise.reject(
            axiosHttpError({ detail: 'Service Unavailable' }, 503),
          );
        }
        return Promise.resolve(
          axiosResponse({ user_id: 7, email: 'user@example.com' }),
        );
      }

      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }

      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }

      return Promise.resolve(axiosResponse([]));
    });

    const store = renderApp('/feed');

    await waitFor(
      () => {
        expect(store.getState().auth.initStatus).toBe('ready');
      },
      { timeout: 3000 },
    );
    expect(meAttempts).toBe(3);
    expect(
      screen.queryByText('Не удалось подключиться к серверу'),
    ).not.toBeInTheDocument();
    expect(store.getState().auth.session).toEqual({
      userId: 7,
      email: 'user@example.com',
      isGuest: false,
      guestUnrestrictedMode: false,
    });
  });

  it('aborts checkSession cleanly during transient 503 retry backoff', async () => {
    vi.useFakeTimers();
    try {
      let meAttempts = 0;
      vi.spyOn(httpClient, 'request').mockImplementation((config) => {
        if ((config.url ?? '') === '/api/auth/me') {
          meAttempts += 1;
          return Promise.reject(
            axiosHttpError({ detail: 'Service Unavailable' }, 503),
          );
        }
        return Promise.resolve(axiosResponse([]));
      });

      const store = createAppStore();
      const promise = store.dispatch(checkSessionThunk());
      await vi.advanceTimersByTimeAsync(100);
      expect(meAttempts).toBe(1);

      promise.abort();
      await promise;
      await vi.advanceTimersByTimeAsync(2000);

      expect(meAttempts).toBe(1);
      expect(store.getState().auth.initStatus).not.toBe('error');
    } finally {
      vi.useRealTimers();
    }
  });

  it('redirects authenticated user from /login to /feed after startup hydration', async () => {
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      const signal =
        config.signal instanceof AbortSignal ? config.signal : undefined;
      if (signal?.aborted) {
        return Promise.reject(axiosCanceledError());
      }
      if (url === '/api/auth/me') {
        return Promise.resolve(
          axiosResponse({ user_id: 7, email: 'user@example.com' }),
        );
      }
      if (url.startsWith('/api/feed')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderApp('/login');

    expect(
      await screen.findByText(/В\s+ленте пока пусто/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Войти' })).toBeNull();
  });

  it('renders WelcomePage on / when /api/auth/me fails with network error', async () => {
    vi.spyOn(httpClient, 'request').mockRejectedValue(
      new AxiosError('Network Error', AxiosError.ERR_NETWORK),
    );

    const store = renderApp('/');

    expect(
      await screen.findByRole('button', { name: 'Начать настройку' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Войти' })).toBeInTheDocument();
    expect(store.getState().auth.mode).toBe('unauthenticated');
  });

  it('opens offline demo /feed when /api/auth/me fails with network error for demo visitor', async () => {
    localStorage.setItem(
      'upivo_guest_v1',
      JSON.stringify({
        demoMode: true,
        sources: [],
        interests: [],
        reactions: {},
        hiddenKeys: [],
        folders: [],
        bookmarks: [],
        digestSettings: {
          defaultType: 'general',
          periodHours: 24,
          maxItems: 10,
          scheduleTime: '20:00',
          sourceIds: null,
        },
        deletedDigestIds: [],
      }),
    );

    vi.spyOn(httpClient, 'request').mockRejectedValue(
      new AxiosError('Network Error', AxiosError.ERR_NETWORK),
    );

    const store = renderApp('/feed');

    expect(
      await screen.findByPlaceholderText('Поиск по новостям и источникам'),
    ).toBeInTheDocument();
    expect(store.getState().auth.mode).toBe('demo');
  });

  it('redirects unauthenticated direct /feed visit to WelcomePage (/) and shows guestExpiredNotice when live guest hint exists', async () => {
    localStorage.setItem('upivo_live_guest_hint_v1', '1');
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.url === '/api/auth/me') {
        return Promise.reject(axiosHttpError({ detail: 'Unauthorized' }, 401));
      }
      return Promise.resolve(axiosResponse({}));
    });

    const store = renderApp('/feed');

    expect(
      await screen.findByText(
        'Гостевая сессия истекла — настройте источники заново или войдите в аккаунт',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Начать настройку' }),
    ).toBeInTheDocument();
    expect(store.getState().auth.mode).toBe('unauthenticated');
    expect(localStorage.getItem('upivo_live_guest_hint_v1')).toBeNull();
  });

  it('redirects Live Guest from /settings/password to /profile', async () => {
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.url === '/api/auth/me') {
        return Promise.resolve(
          axiosResponse({ user_id: 42, email: null, is_guest: true }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    renderApp('/settings/password');

    expect(await screen.findByText('Профиль (гость)')).toBeInTheDocument();
    expect(screen.getByText('Сохраните свою ленту')).toBeInTheDocument();
  });

  it('routes authenticated user to /session-expired on mid-use 401 and navigates to /login on button click', async () => {
    const user = userEvent.setup();
    let authed = true;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url === '/api/auth/me') {
        return Promise.resolve(
          axiosResponse({ user_id: 7, email: 'user@example.com' }),
        );
      }
      if (url.startsWith('/api/feed') && authed) {
        authed = false;
        return Promise.reject(axiosHttpError({ detail: 'Unauthorized' }, 401));
      }
      return Promise.resolve(axiosResponse({}));
    });

    const store = renderApp('/feed');

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Сессия истекла' }),
    ).toBeInTheDocument();
    expect(store.getState().auth.sessionExpiredFlag).toBe(true);

    await user.click(screen.getByRole('button', { name: 'Войти снова' }));
    expect(
      await screen.findByRole('button', { name: 'Войти' }),
    ).toBeInTheDocument();
  });
});
