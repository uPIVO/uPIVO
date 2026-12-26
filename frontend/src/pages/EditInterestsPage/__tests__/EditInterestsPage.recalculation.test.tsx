import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { Toast } from '@/components/Toast/Toast';
import { FeedPage } from '@/pages/FeedPage/FeedPage';
import { createAppStore } from '@/store';
import { loginThunk } from '@/store/authSlice';
import { setInterestsRecalculation } from '@/store/interestsSlice';
import { axiosResponse } from '@/test/httpMock';
import type { InterestsRecalculationStatusResponse } from '@/types/api';
import { EditInterestsPage } from '../EditInterestsPage';

function makeRecalcStatus(
  overrides: Partial<InterestsRecalculationStatusResponse> = {},
): InterestsRecalculationStatusResponse {
  return {
    status: 'queued',
    generation: 1,
    total_units: 12,
    processed_units: 0,
    failed_units: 0,
    retry_after_seconds: null,
    message: 'Интересы сохранены — подстраиваем ленту под новые темы…',
    updated_at: '2026-12-26T12:00:00Z',
    ...overrides,
  };
}

function createAuthedStore() {
  const store = createAppStore();
  store.dispatch({
    type: loginThunk.fulfilled.type,
    payload: { userId: 5, email: 'user@example.com', isGuest: false },
  });
  return store;
}

describe('EditInterestsPage & FeedPage interests recalculation (US3)', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it.each([
    [
      'queued',
      'Интересы сохранены — подстраиваем ленту под новые темы…',
      'success',
      null,
    ],
    [
      'rate_limited',
      'Интересы сохранены. Пересчёт временно ограничен — попробуйте чуть позже.',
      'info',
      null,
    ],
    ['idle', 'Интересы сохранены — лента обновлена', 'success', null],
    [
      'failed',
      'Сервис оценки временно недоступен',
      'error',
      'Сервис оценки временно недоступен',
    ],
    [
      'completed_with_warnings',
      'Часть материалов не удалось переоценить',
      'info',
      'Часть материалов не удалось переоценить',
    ],
  ] as const)(
    'sends single PUT /api/users/{id}/interests and shows honest toast for status=%s',
    async (recalcStatus, expectedToast, expectedTone, serverMessage) => {
      const user = userEvent.setup();
      const putCalls: Array<{ url: string; data: unknown }> = [];

      vi.spyOn(httpClient, 'request').mockImplementation((config) => {
        const method = (config.method ?? 'GET').toUpperCase();
        const url = config.url ?? '';
        if (method === 'GET' && url === '/api/users/5/interests') {
          return Promise.resolve(
            axiosResponse([
              {
                id: 1,
                user_id: 5,
                text: 'TypeScript',
                created_at: '',
                updated_at: null,
              },
            ]),
          );
        }
        if (method === 'PUT' && url === '/api/users/5/interests') {
          putCalls.push({ url, data: config.data });
          return Promise.resolve(
            axiosResponse({
              interests: [
                {
                  id: 2,
                  user_id: 5,
                  text: 'Rust',
                  created_at: '',
                  updated_at: null,
                },
              ],
              recalculation: makeRecalcStatus({
                status: recalcStatus,
                message: serverMessage,
                retry_after_seconds: recalcStatus === 'rate_limited' ? 120 : null,
              }),
            }),
          );
        }
        return Promise.resolve(axiosResponse([]));
      });

      const store = createAuthedStore();
      render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/interests/edit']}>
            <Routes>
              <Route path="/interests/edit" element={<EditInterestsPage />} />
              <Route path="/interests" element={<div>INTERESTS_LIST</div>} />
            </Routes>
            <Toast />
          </MemoryRouter>
        </Provider>,
      );

      expect(await screen.findByText('TypeScript')).toBeInTheDocument();
      await user.click(
        screen.getByRole('button', { name: 'Удалить интерес TypeScript' }),
      );
      await user.type(screen.getByLabelText('Новая тема'), 'Rust');
      await user.click(
        screen.getByRole('button', { name: 'Добавить интерес' }),
      );
      await user.click(screen.getByRole('button', { name: 'Сохранить' }));

      expect(await screen.findByText('INTERESTS_LIST')).toBeInTheDocument();
      expect(putCalls).toHaveLength(1);
      expect(putCalls[0]).toEqual({
        url: '/api/users/5/interests',
        data: { interests: [{ text: 'Rust' }] },
      });
      expect(store.getState().ui.toast?.message).toBe(expectedToast);
      expect(store.getState().ui.toast?.tone).toBe(expectedTone);
    },
  );

  it('invalidates feedSlice on replaceInterestsThunk.fulfilled (including idle/rate_limited) so returning to /feed triggers fresh load', async () => {
    const store = createAuthedStore();
    let feedCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const method = (config.method ?? 'GET').toUpperCase();
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(
          axiosResponse({ status: 'not_started', is_active: false, generation: 0 }),
        );
      }
      if (url === '/api/users/5/interests/recalculation-status') {
        return Promise.resolve(
          axiosResponse(makeRecalcStatus({ status: 'idle', generation: 0 })),
        );
      }
      if (url.startsWith('/api/favorites')) {
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (method === 'PUT' && url === '/api/users/5/interests') {
        return Promise.resolve(
          axiosResponse({
            interests: [],
            recalculation: makeRecalcStatus({ status: 'idle', generation: 0 }),
          }),
        );
      }
      if (url.startsWith('/api/feed')) {
        feedCalls += 1;
        return Promise.resolve(
          axiosResponse({
            items: [
              {
                id: feedCalls === 1 ? 10 : 30,
                title:
                  feedCalls === 1
                    ? 'Старый порядок до очистки интересов'
                    : 'Свежий порядок после очистки интересов',
                summary: 'Выжимка',
                published_at: '2026-12-26T10:00:00Z',
                source: { id: 1, name: 'Habr', type: 'habr' },
                original_url: 'https://habr.com/ru/articles/1/',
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
      return Promise.resolve(axiosResponse([]));
    });

    const firstView = render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );
    expect(
      await screen.findByText('Старый порядок до очистки интересов'),
    ).toBeInTheDocument();
    expect(feedCalls).toBe(1);
    firstView.unmount();

    // Имитация очистки всех интересов (status: 'idle')
    const { replaceInterestsThunk } = await import('@/store/interestsSlice');
    await store.dispatch(replaceInterestsThunk([]));
    expect(store.getState().feed.status).toBe('idle');
    expect(store.getState().feed.items).toEqual([]);
    expect(store.getState().feed.unfilteredPool).toEqual([]);

    // Возврат на /feed запрашивает свежую ленту с сервера
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );
    expect(
      await screen.findByText('Свежий порядок после очистки интересов'),
    ).toBeInTheDocument();
    expect(feedCalls).toBe(2);
  });

  it('hides stale cards on FeedPage during recalculation, polls every 2s, and reloads feed when completed', async () => {
    vi.useFakeTimers();
    let statusCalls = 0;
    let feedCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(
          axiosResponse({ status: 'not_started', is_active: false, generation: 0 }),
        );
      }
      if (url === '/api/users/5/interests/recalculation-status') {
        statusCalls += 1;
        if (statusCalls === 1) {
          return Promise.resolve(
            axiosResponse(
              makeRecalcStatus({
                status: 'running',
                generation: 2,
                total_units: 10,
                processed_units: 4,
              }),
            ),
          );
        }
        return Promise.resolve(
          axiosResponse(
            makeRecalcStatus({
              status: 'completed',
              generation: 2,
              total_units: 10,
              processed_units: 10,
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
            items: [
              {
                id: feedCalls === 1 ? 10 : 20,
                title:
                  feedCalls === 1
                    ? 'Устаревшая карточка'
                    : 'Обновлённая карточка по Rust',
                summary: 'Выжимка',
                published_at: '2026-12-26T10:00:00Z',
                source: { id: 1, name: 'Habr', type: 'habr' },
                original_url: 'https://habr.com/ru/articles/1/',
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
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    store.dispatch(
      setInterestsRecalculation(
        makeRecalcStatus({ status: 'queued', generation: 2 }),
      ),
    );

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    await act(async () => {
      await Promise.resolve();
    });

    // Во время пересчёта показывается баннер + скелетон, а устаревшая карточка скрыта
    expect(
      screen.getByText('Подстраиваем ленту под новые интересы…'),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Загрузка ленты')).toBeInTheDocument();
    expect(screen.queryByText('Устаревшая карточка')).not.toBeInTheDocument();
    expect(statusCalls).toBe(1);

    // Через 2 секунды опрос получает completed -> лента автоперезагружается
    await act(async () => {
      vi.advanceTimersByTime(2000);
      await Promise.resolve();
    });
    await act(async () => {
      await Promise.resolve();
    });

    expect(statusCalls).toBe(2);
    expect(
      screen.getByText('Обновлённая карточка по Rust'),
    ).toBeInTheDocument();
    expect(
      screen.queryByText('Подстраиваем ленту под новые интересы…'),
    ).not.toBeInTheDocument();
    expect(store.getState().ui.toast?.message).toBe(
      'Лента обновлена под новые интересы',
    );

    // После завершения polling остановлен
    await act(async () => {
      vi.advanceTimersByTime(6000);
      await Promise.resolve();
    });
    expect(statusCalls).toBe(2);
  });
});
