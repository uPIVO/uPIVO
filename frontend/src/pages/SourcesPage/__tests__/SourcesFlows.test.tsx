import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, AxiosHeaders } from 'axios';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { Toast } from '@/components/Toast/Toast';
import { BrokenSourcePage } from '@/pages/BrokenSourcePage/BrokenSourcePage';
import { SourcesPage } from '@/pages/SourcesPage/SourcesPage';
import { createAppStore } from '@/store';
import { loginThunk } from '@/store/authSlice';
import { setSources } from '@/store/sourcesSlice';
import { axiosResponse } from '@/test/httpMock';
import type { SourceLinkResponse } from '@/types/api';

function createAuthedStore() {
  const store = createAppStore();
  store.dispatch({
    type: loginThunk.fulfilled.type,
    payload: { userId: 3, email: 'test@example.com' },
  });
  return store;
}

const ACTIVE_SOURCE: SourceLinkResponse = {
  id: 10,
  user_id: 3,
  source_id: 100,
  enabled: true,
  type: 'telegram',
  name: 'AI Newz',
  canonical_url: 'https://t.me/ainewz',
  external_id: 'ainewz',
  created_at: new Date().toISOString(),
  status: 'active',
  last_synced_at: new Date().toISOString(),
  error_reason: null,
};

const BROKEN_SOURCE: SourceLinkResponse = {
  id: 11,
  user_id: 3,
  source_id: 101,
  enabled: true,
  type: 'habr',
  name: 'Habr Broken',
  canonical_url: 'https://habr.com/ru/flows/broken',
  external_id: 'broken',
  created_at: new Date().toISOString(),
  status: 'error',
  last_synced_at: new Date().toISOString(),
  error_reason: 'Страница не найдена (404)',
};

describe('Sources and BrokenSource flows', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('previews and adds a source, deletes with confirmation, and shows zero quota badges', async () => {
    const user = userEvent.setup();
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'GET' && config.url === '/api/users/3/sources') {
        return Promise.resolve(axiosResponse([ACTIVE_SOURCE]));
      }
      if (config.method === 'POST' && config.url === '/api/sources/preview') {
        return Promise.resolve(
          axiosResponse({
            platform: 'habr',
            canonical_url: 'https://habr.com/ru/flows/develop',
            external_id: 'develop',
            name: 'Habr Develop',
            existing_source_id: null,
          }),
        );
      }
      if (config.method === 'POST' && config.url === '/api/users/3/sources') {
        return Promise.resolve(
          axiosResponse({
            ...ACTIVE_SOURCE,
            id: 12,
            source_id: 102,
            type: 'habr',
            name: 'Habr Dev Custom',
            canonical_url: 'https://habr.com/ru/flows/develop',
          }),
        );
      }
      if (config.method === 'DELETE' && config.url === '/api/users/3/sources/100') {
        return Promise.resolve(axiosResponse(undefined, 204));
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/sources']}>
          <Routes>
            <Route path="/sources" element={<SourcesPage />} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('AI Newz')).toBeInTheDocument();
    expect(screen.queryByText(/12\/15/)).toBeNull();
    expect(screen.queryByText(/Лимит источников/i)).toBeNull();
    expect(screen.queryByText(/Тариф/i)).toBeNull();

    // Add via AddSourceSheet
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    await user.type(
      screen.getByLabelText('Ссылка на канал или блог'),
      'https://habr.com/ru/flows/develop',
    );
    await user.click(screen.getByRole('button', { name: 'Проверить ссылку' }));

    expect(
      await screen.findByText('Платформа определена автоматически'),
    ).toBeInTheDocument();
    const nameField = screen.getByLabelText('Название источника');
    await user.clear(nameField);
    await user.type(nameField, 'Habr Dev Custom');
    await user.click(
      within(screen.getByRole('dialog')).getByRole('button', {
        name: 'Добавить источник',
      }),
    );

    expect(await screen.findByText('Habr Dev Custom')).toBeInTheDocument();
    expect(screen.getByText('Источник добавлен')).toBeInTheDocument();

    // Delete with confirm dialog
    await user.click(
      screen.getByRole('button', { name: 'Удалить источник AI Newz' }),
    );
    const dialog = screen.getByRole('alertdialog');
    await user.click(within(dialog).getByRole('button', { name: 'Удалить' }));

    expect(screen.queryByText('AI Newz')).toBeNull();
    expect(screen.getByText('Источник удалён')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'DELETE',
        url: '/api/users/3/sources/100',
      }),
    );
  });

  it('shows live 429 countdown timer on BrokenSourcePage and disables retry until 0', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'POST' && config.url === '/api/users/3/sources/101/check') {
        const reqConfig = { headers: new AxiosHeaders() };
        return Promise.reject(
          new AxiosError(
            'Too Many Requests',
            AxiosError.ERR_BAD_REQUEST,
            reqConfig,
            undefined,
            {
              data: { detail: 'Слишком частые проверки', retry_after_seconds: 3 },
              status: 429,
              statusText: 'Too Many Requests',
              headers: { 'retry-after': '3' },
              config: reqConfig,
            },
          ),
        );
      }
      return Promise.resolve(axiosResponse([BROKEN_SOURCE]));
    });

    const store = createAuthedStore();
    store.dispatch(setSources([BROKEN_SOURCE]));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/sources/101/broken']}>
          <Routes>
            <Route
              path="/sources/:sourceId/broken"
              element={<BrokenSourcePage />}
            />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('Страница не найдена (404)')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Проверить снова' }));

    const retryBtn = await screen.findByRole('button', {
      name: /Повторить через 3 сек/,
    });
    expect(retryBtn).toBeDisabled();
    expect(
      screen.getByText('Повторить проверку можно через 3 сек.'),
    ).toBeInTheDocument();

    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    expect(
      screen.getByRole('button', { name: /Повторить через 2 сек/ }),
    ).toBeDisabled();

    await act(async () => {
      vi.advanceTimersByTime(2500);
    });
    expect(
      screen.getByRole('button', { name: 'Проверить снова' }),
    ).toBeEnabled();
  });
});
