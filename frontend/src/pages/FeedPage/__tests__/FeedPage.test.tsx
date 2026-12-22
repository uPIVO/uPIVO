import { StrictMode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { httpClient } from '../../../api/client';
import { Toast } from '../../../components/Toast/Toast';
import { createAppStore } from '../../../store';
import {
  enterDemoMode,
  loginThunk,
  registerThunk,
} from '../../../store/authSlice';
import { setFeedFilters, setFeedQuery } from '../../../store/feedSlice';
import {
  INITIAL_RUN_DISMISSED_STORAGE_KEY,
  buildInitialRunDismissKey,
} from '../../../store/onboardingSlice';
import { axiosCanceledError, axiosResponse } from '../../../test/httpMock';
import type { InitialRunStatusResponse } from '../../../types/api';
import { FeedPage } from '../FeedPage';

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

function makeFeedItem(id: number, title: string) {
  return {
    id,
    title,
    summary: 'Краткая сводка',
    published_at: '2026-12-11T10:00:00Z',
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

describe('FeedPage', () => {
  beforeEach(() => {
    localStorage.clear();
    setDocumentVisibility('visible');
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
    setDocumentVisibility('visible');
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
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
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
                  items: [makeFeedItem(101, 'Новость в StrictMode')],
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
    expect(store.getState().onboarding.fetchStatus).toBe('succeeded');
  });

  it('aborts in-flight feed and initial-run requests on unmount and resets status cleanly', async () => {
    let capturedFeedSignal: AbortSignal | undefined;
    let capturedOnboardingSignal: AbortSignal | undefined;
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
      if (url.startsWith('/api/feed')) {
        capturedFeedSignal = signal;
        return new Promise((_resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(axiosCanceledError());
          });
        });
      }
      if (url.startsWith('/api/onboarding/initial-run')) {
        capturedOnboardingSignal = signal;
        return new Promise((_resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(axiosCanceledError());
          });
        });
      }
      return Promise.resolve(axiosResponse([]));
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
    expect(store.getState().onboarding.fetchStatus).toBe('loading');
    unmount();

    expect(capturedFeedSignal?.aborted).toBe(true);
    expect(capturedOnboardingSignal?.aborted).toBe(true);
    await waitFor(() => {
      expect(store.getState().feed.status).toBe('idle');
      expect(store.getState().onboarding.fetchStatus).toBe('idle');
    });
    expect(store.getState().feed.error).toBeNull();
    expect(store.getState().onboarding.error).toBeNull();
  });

  it('supports guest sandbox mode with zero API calls, search, empty search, and filter chips reset', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    const store = createAppStore();
    store.dispatch(enterDemoMode());

    const user = userEvent.setup();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('Вы дочитали всё свежее')).toBeInTheDocument();
    expect(requestMock).not.toHaveBeenCalled();

    // Search matching 1 item
    const searchInput = screen.getByRole('searchbox', {
      name: 'Поиск по новостям и источникам',
    });
    await user.type(searchInput, 'PostgreSQL{Enter}');
    expect(await screen.findByText('Найдена 1 публикация')).toBeInTheDocument();
    expect(
      screen.getByText('PostgreSQL 18: асинхронный ввод-вывод на практике'),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Поиск' })).toBeInTheDocument();

    // Search with zero matches
    await user.clear(searchInput);
    await user.type(searchInput, 'нессуществующийзапросxyz{Enter}');
    expect(await screen.findByText('Ничего не найдено')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Сбросить поиск' }));
    expect(
      await screen.findByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).toBeInTheDocument();

    // Multi-platform + source filtering via FilterSheet
    await user.click(screen.getByRole('button', { name: 'Фильтры' }));
    const platformsGroup = screen.getByRole('group', {
      name: 'Фильтр по платформам',
    });
    await user.click(within(platformsGroup).getByRole('button', { name: 'YouTube' }));
    await user.click(within(platformsGroup).getByRole('button', { name: 'Habr' }));
    await user.click(screen.getByRole('button', { name: 'Применить фильтры' }));

    expect(
      screen.getByRole('button', { name: 'Убрать фильтр YouTube' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Убрать фильтр Habr' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Сбросить всё' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Разбор архитектуры уведомлений в крупном финтех-приложении'),
    ).toBeInTheDocument();
    expect(
      screen.queryByText('PostgreSQL 18: асинхронный ввод-вывод на практике'),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Сбросить всё' }));
    expect(
      screen.getByText('PostgreSQL 18: асинхронный ввод-вывод на практике'),
    ).toBeInTheDocument();
    expect(requestMock).not.toHaveBeenCalled();
  });

  it('switches card to inline hidden state on Не интересно with toast and restores on Отменить', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    const store = createAppStore();
    store.dispatch(enterDemoMode());

    const user = userEvent.setup();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('PostgreSQL 18: асинхронный ввод-вывод на практике'),
    ).toBeInTheDocument();

    const notInterestedButtons = screen.getAllByRole('button', {
      name: 'Не интересно',
    });
    await user.click(notInterestedButtons[0]);

    expect(await screen.findByText('Скрыто из вашей ленты')).toBeInTheDocument();
    expect(
      screen.getByText('Учтём это и будем реже показывать похожие темы'),
    ).toBeInTheDocument();
    expect(screen.queryByText('Оценка сохранена')).not.toBeInTheDocument();
    expect(
      Object.values(store.getState().feed.reactionsByKey),
    ).toContain('not_interested');

    await user.click(screen.getByRole('button', { name: 'Отменить' }));
    expect(screen.queryByText('Скрыто из вашей ленты')).not.toBeInTheDocument();
    expect(
      screen.getByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).toBeInTheDocument();
    expect(requestMock).not.toHaveBeenCalled();
  });

  it('shows empty feed, offline cache banner, and 500 error states', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    // 1. Empty feed
    requestMock.mockImplementation((config) => {
      const url = config.url ?? '';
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
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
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

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));
    const { unmount } = render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('В ленте пока пусто')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Добавить источник' }),
    ).toBeInTheDocument();
    unmount();

    // 2. 500 error with no cache
    requestMock.mockImplementation((config) => {
      const url = config.url ?? '';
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
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
      }
      if (url.startsWith('/api/feed')) {
        const err = new Error('Server error') as Error & {
          isAxiosError: boolean;
          response: { status: number; data: { detail: string } };
        };
        err.isAxiosError = true;
        err.response = { status: 500, data: { detail: 'Ошибка сервера' } };
        return Promise.reject(err);
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store2 = createAppStore();
    await store2.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));
    render(
      <Provider store={store2}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('Не удалось загрузить ленту'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Повторить' })).toBeInTheDocument();
  });

  it('shows offline banner above cached cards when offlineCached is true', async () => {
    const store = createAppStore();
    store.dispatch(enterDemoMode());
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    await screen.findByText(
      'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
    );
    store.dispatch({
      type: 'feed/loadPage/pending',
      meta: { requestId: 'offline-req', arg: { reset: true } },
    });
    store.dispatch({
      type: 'feed/loadPage/fulfilled',
      meta: { requestId: 'offline-req', arg: { reset: true } },
      payload: {
        items: store.getState().feed.items.slice(0, 1),
        total: 1,
        offset: 1,
        reset: true,
        reactionsByKey: {},
        offlineCached: true,
      },
    });

    expect(
      await screen.findByText(
        'Нет подключения к сети. Показаны сохранённые на устройстве новости.',
      ),
    ).toBeInTheDocument();
  });

  describe('initial run lifecycle (US2, US3, US4)', () => {
    it('shows active banner and 4 skeletons instead of empty state when queued/running with 0 items', async () => {
      const requestMock = vi.spyOn(httpClient, 'request');
      requestMock.mockImplementation((config) => {
        const url = config.url ?? '';
        if (url.includes('/api/auth/login')) {
          return Promise.resolve(
            axiosResponse({
              token: 't',
              token_type: 'bearer',
              user_id: 42,
              email: 'u@e.ru',
            }),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run')) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'queued',
                is_active: true,
                generation: 1,
                reason_code: 'waiting_for_lock',
                message:
                  'Сейчас выполняется другое обновление — ваша синхронизация начнётся сразу после него.',
              }),
            ),
          );
        }
        if (url.startsWith('/api/feed?')) {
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

      const store = createAppStore();
      await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

      render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      expect(
        await screen.findByText('Первичная синхронизация'),
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          'Сейчас выполняется другое обновление — ваша синхронизация начнётся сразу после него.',
        ),
      ).toBeInTheDocument();
      expect(
        screen.getByLabelText('Загрузка ленты').children,
      ).toHaveLength(4);
      expect(screen.queryByText('В ленте пока пусто')).not.toBeInTheDocument();
    });

    it('shows non-blocking active banner above existing shared cards without replacing them with skeletons', async () => {
      const requestMock = vi.spyOn(httpClient, 'request');
      requestMock.mockImplementation((config) => {
        const url = config.url ?? '';
        if (url.includes('/api/auth/login')) {
          return Promise.resolve(
            axiosResponse({
              token: 't',
              token_type: 'bearer',
              user_id: 42,
              email: 'u@e.ru',
            }),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run')) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'running',
                is_active: true,
                generation: 1,
                message:
                  'Собираем свежие публикации и готовим короткие выжимки по вашим источникам.',
              }),
            ),
          );
        }
        if (url.startsWith('/api/feed?')) {
          return Promise.resolve(
            axiosResponse({
              items: [makeFeedItem(201, 'Готовая карточка из общего каталога')],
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
        return Promise.resolve(axiosResponse([]));
      });

      const store = createAppStore();
      await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

      render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      expect(
        await screen.findByText('Первичная синхронизация'),
      ).toBeInTheDocument();
      expect(
        await screen.findByText('Готовая карточка из общего каталога'),
      ).toBeInTheDocument();
      expect(screen.queryByLabelText('Загрузка ленты')).not.toBeInTheDocument();
    });

    it('polls every 3s, pauses when tab is hidden, resumes immediately on visible, stops on completion, and reloads feed preserving filters', async () => {
      vi.useFakeTimers();

      let onboardingCalls = 0;
      const feedUrls: string[] = [];
      let currentRun = makeInitialRun({
        status: 'running',
        is_active: true,
        generation: 1,
        message: 'Собираем публикации.',
      });

      const requestMock = vi.spyOn(httpClient, 'request');
      requestMock.mockImplementation((config) => {
        const url = config.url ?? '';
        if (url.includes('/api/auth/login')) {
          return Promise.resolve(
            axiosResponse({
              token: 't',
              token_type: 'bearer',
              user_id: 42,
              email: 'u@e.ru',
            }),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run')) {
          onboardingCalls += 1;
          return Promise.resolve(axiosResponse(currentRun));
        }
        if (url.startsWith('/api/feed?')) {
          feedUrls.push(url);
          return Promise.resolve(
            axiosResponse({
              items:
                currentRun.status === 'completed'
                  ? [makeFeedItem(301, 'Обновлённая карточка после синка')]
                  : [],
              total: currentRun.status === 'completed' ? 1 : 0,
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

      const store = createAppStore();
      await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));
      store.dispatch(setFeedQuery('postgres'));
      store.dispatch(setFeedFilters({ sourceTypes: ['habr'], sourceIds: [7] }));

      render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(onboardingCalls).toBe(1);
      expect(feedUrls).toHaveLength(1);

      // Pause while document is hidden
      setDocumentVisibility('hidden');
      await act(async () => {
        vi.advanceTimersByTime(6000);
        await Promise.resolve();
      });
      expect(onboardingCalls).toBe(1);

      // Resume immediately when tab becomes visible
      setDocumentVisibility('visible');
      await act(async () => {
        document.dispatchEvent(new Event('visibilitychange'));
        await Promise.resolve();
      });
      expect(onboardingCalls).toBe(2);

      // Transition to completed on next 3s tick
      currentRun = makeInitialRun({
        status: 'completed',
        is_active: false,
        generation: 1,
        message: 'Первичная синхронизация завершена — лента обновлена по вашим источникам.',
      });
      await act(async () => {
        vi.advanceTimersByTime(3000);
        await Promise.resolve();
      });
      expect(onboardingCalls).toBe(3);

      await act(async () => {
        await Promise.resolve();
      });

      // In fallback_polling (no EventSource), feed refreshes on visibilitychange,
      // 3s polling ticks, and once more after terminal completion — every call
      // must preserve the active query and filters.
      expect(feedUrls.length).toBeGreaterThanOrEqual(2);
      for (const polledUrl of feedUrls) {
        const params = new URLSearchParams(polledUrl.split('?')[1] ?? '');
        expect(params.get('q')).toBe('postgres');
        expect(params.getAll('source_type')).toEqual(['habr']);
        expect(params.getAll('source_id')).toEqual(['7']);
      }
      expect(feedUrls).toHaveLength(4);
      expect(
        screen.getByText('Первичная синхронизация завершена'),
      ).toBeInTheDocument();

      // Polling stops immediately after terminal state
      await act(async () => {
        vi.advanceTimersByTime(9000);
        await Promise.resolve();
      });
      expect(onboardingCalls).toBe(3);
    });

    it('shows empty-result copy after completed run with 0 items and persists banner dismissal in localStorage', async () => {
      const completedRun = makeInitialRun({
        status: 'completed',
        is_active: false,
        generation: 1,
        message: 'Первичная синхронизация завершена — лента обновлена по вашим источникам.',
      });

      const requestMock = vi.spyOn(httpClient, 'request');
      requestMock.mockImplementation((config) => {
        const url = config.url ?? '';
        if (url.includes('/api/auth/login')) {
          return Promise.resolve(
            axiosResponse({
              token: 't',
              token_type: 'bearer',
              user_id: 42,
              email: 'u@e.ru',
            }),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run')) {
          return Promise.resolve(axiosResponse(completedRun));
        }
        if (url.startsWith('/api/feed?')) {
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

      const store = createAppStore();
      await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));
      const user = userEvent.setup();

      const { unmount } = render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      expect(
        await screen.findByText('Первичная синхронизация завершена'),
      ).toBeInTheDocument();
      expect(
        await screen.findByText('Свежих публикаций пока нет'),
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          'Мы проверили подключённые источники, но подходящих материалов пока не нашлось. Добавьте ещё источники или загляните позже.',
        ),
      ).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Скрыть' }));
      expect(
        screen.queryByText('Первичная синхронизация завершена'),
      ).not.toBeInTheDocument();
      expect(localStorage.getItem(INITIAL_RUN_DISMISSED_STORAGE_KEY)).toBe(
        buildInitialRunDismissKey(42, completedRun),
      );
      unmount();

      // Remount with same persisted session state keeps banner hidden
      render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      expect(
        await screen.findByText('Свежих публикаций пока нет'),
      ).toBeInTheDocument();
      expect(
        screen.queryByText('Первичная синхронизация завершена'),
      ).not.toBeInTheDocument();
    });

    it('renders warning banner over ready cards for completed_with_warnings without forbidden glossary terms', async () => {
      const requestMock = vi.spyOn(httpClient, 'request');
      requestMock.mockImplementation((config) => {
        const url = config.url ?? '';
        if (url.includes('/api/auth/login')) {
          return Promise.resolve(
            axiosResponse({
              token: 't',
              token_type: 'bearer',
              user_id: 42,
              email: 'u@e.ru',
            }),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run')) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'completed_with_warnings',
                is_active: false,
                generation: 1,
                reason_code: 'partial_source_failure',
                message:
                  'Материалы из доступных источников уже в ленте, но часть источников не удалось обновить.',
              }),
            ),
          );
        }
        if (url.startsWith('/api/feed?')) {
          return Promise.resolve(
            axiosResponse({
              items: [makeFeedItem(401, 'Доступный материал')],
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
        return Promise.resolve(axiosResponse([]));
      });

      const store = createAppStore();
      await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

      const { container } = render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      expect(
        await screen.findByText('Часть данных обновить не удалось'),
      ).toBeInTheDocument();
      expect(await screen.findByText('Доступный материал')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Скрыть' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Повторить' })).not.toBeInTheDocument();
      expect(container.textContent?.toLowerCase()).not.toContain('кластер');
      expect(container.textContent?.toLowerCase()).not.toContain('ранжирование');
    });

    it('renders failed banner with retry when can_retry is true and hides retry when exhausted', async () => {
      let retryCalls = 0;
      const requestMock = vi.spyOn(httpClient, 'request');
      requestMock.mockImplementation((config) => {
        const url = config.url ?? '';
        if (url.includes('/api/auth/login')) {
          return Promise.resolve(
            axiosResponse({
              token: 't',
              token_type: 'bearer',
              user_id: 42,
              email: 'u@e.ru',
            }),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run/retry')) {
          retryCalls += 1;
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'queued',
                is_active: true,
                generation: 2,
                manual_retries_used: 1,
                manual_retries_remaining: 1,
                message:
                  'Ставим первичную синхронизацию в очередь — скоро в ленте появятся материалы.',
              }),
            ),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run')) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'failed',
                is_active: false,
                generation: 1,
                reason_code: 'all_sources_failed',
                can_retry: true,
                manual_retries_used: 0,
                manual_retries_remaining: 2,
                message:
                  'Не удалось получить публикации ни из одного подключённого источника.',
              }),
            ),
          );
        }
        if (url.startsWith('/api/feed?')) {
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

      const store = createAppStore();
      await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));
      const user = userEvent.setup();

      const { unmount } = render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      expect(
        await screen.findByText('Не удалось завершить первичную синхронизацию'),
      ).toBeInTheDocument();
      const retryButton = screen.getByRole('button', { name: 'Повторить' });
      await user.click(retryButton);

      await waitFor(() => {
        expect(retryCalls).toBe(1);
      });
      expect(
        await screen.findByText('Первичная синхронизация'),
      ).toBeInTheDocument();
      unmount();

      // Exhausted retries (can_retry: false)
      requestMock.mockImplementation((config) => {
        const url = config.url ?? '';
        if (url.includes('/api/auth/login')) {
          return Promise.resolve(
            axiosResponse({
              token: 't',
              token_type: 'bearer',
              user_id: 42,
              email: 'u@e.ru',
            }),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run')) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'failed',
                is_active: false,
                generation: 3,
                reason_code: 'internal_error',
                can_retry: false,
                manual_retries_used: 2,
                manual_retries_remaining: 0,
                message:
                  'Во время первичной синхронизации произошла ошибка. Попробуйте ещё раз.',
              }),
            ),
          );
        }
        if (url.startsWith('/api/feed?')) {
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

      const store2 = createAppStore();
      await store2.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));
      render(
        <Provider store={store2}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      expect(
        await screen.findByText('Не удалось завершить первичную синхронизацию'),
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', { name: 'Повторить' }),
      ).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Скрыть' })).toBeInTheDocument();
    });

    it('renders standard empty feed without initial-run banner for skipped status', async () => {
      const requestMock = vi.spyOn(httpClient, 'request');
      requestMock.mockImplementation((config) => {
        const url = config.url ?? '';
        if (url.includes('/api/auth/login')) {
          return Promise.resolve(
            axiosResponse({
              token: 't',
              token_type: 'bearer',
              user_id: 42,
              email: 'u@e.ru',
            }),
          );
        }
        if (url.startsWith('/api/onboarding/initial-run')) {
          return Promise.resolve(
            axiosResponse(
              makeInitialRun({
                status: 'skipped',
                is_active: false,
                generation: 1,
                reason_code: 'no_active_sources',
              }),
            ),
          );
        }
        if (url.startsWith('/api/feed?')) {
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

      const store = createAppStore();
      await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

      render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      expect(await screen.findByText('В ленте пока пусто')).toBeInTheDocument();
      expect(
        screen.queryByText(/первичн/i),
      ).not.toBeInTheDocument();
    });

    it('keeps guest mode strictly isolated with 0 onboarding requests and no polling or banners', async () => {
      vi.useFakeTimers();
      const requestMock = vi.spyOn(httpClient, 'request');
      const store = createAppStore();
      store.dispatch(enterDemoMode());

      render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/feed']}>
            <FeedPage />
          </MemoryRouter>
        </Provider>,
      );

      await act(async () => {
        vi.advanceTimersByTime(10000);
        await Promise.resolve();
      });

      const calledUrls = requestMock.mock.calls.map(([config]) =>
        String(config.url ?? ''),
      );
      expect(calledUrls.filter((u) => u.includes('/api/onboarding/'))).toHaveLength(0);
      expect(requestMock).not.toHaveBeenCalled();
      expect(screen.queryByText(/Первичная синхронизация/)).not.toBeInTheDocument();
    });
  });

  it('clears guest demo feed and fetches real /api/feed after register and login', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    const store = createAppStore();
    store.dispatch(enterDemoMode());

    const { unmount } = render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).toBeInTheDocument();
    expect(store.getState().feed.status).toBe('succeeded');
    expect(requestMock).not.toHaveBeenCalled();
    unmount();

    // Register from guest mode -> /feed must call /api/feed and show empty state
    requestMock.mockImplementation((config) => {
      const url = config.url ?? '';
      if (url === '/api/auth/register') {
        return Promise.resolve(
          axiosResponse({
            id: 7,
            email: 'new@e.ru',
            created_at: '2026-12-21T00:00:00Z',
          }),
        );
      }
      if (url === '/api/auth/login') {
        return Promise.resolve(
          axiosResponse({
            token: 'tok-7',
            token_type: 'bearer',
            user_id: 7,
            email: 'new@e.ru',
          }),
        );
      }
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(axiosResponse(makeInitialRun()));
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

    await store.dispatch(
      registerThunk({ email: 'new@e.ru', password: 'password123' }),
    );
    expect(store.getState().feed.status).toBe('idle');
    expect(store.getState().feed.items).toEqual([]);

    const { unmount: unmountAfterReg } = render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('В ленте пока пусто')).toBeInTheDocument();
    expect(
      screen.queryByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).not.toBeInTheDocument();
    expect(requestMock).toHaveBeenCalledWith(
      expect.objectContaining({ url: expect.stringContaining('/api/feed') }),
    );
    unmountAfterReg();

    // Login from guest mode -> /feed must also reset demo feed and call /api/feed
    requestMock.mockClear();
    const store2 = createAppStore();
    store2.dispatch(enterDemoMode());
    const { unmount: unmountGuest2 } = render(
      <Provider store={store2}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );
    expect(
      await screen.findByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).toBeInTheDocument();
    expect(store2.getState().feed.status).toBe('succeeded');
    unmountGuest2();

    await store2.dispatch(loginThunk({ email: 'new@e.ru', password: 'password123' }));
    expect(store2.getState().feed.status).toBe('idle');
    expect(store2.getState().feed.items).toEqual([]);

    render(
      <Provider store={store2}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('В ленте пока пусто')).toBeInTheDocument();
    expect(
      screen.queryByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).not.toBeInTheDocument();
    expect(requestMock).toHaveBeenCalledWith(
      expect.objectContaining({ url: expect.stringContaining('/api/feed') }),
    );
  });
});
