import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, AxiosHeaders } from 'axios';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { Toast } from '@/components/Toast/Toast';
import {
  addGuestSourceLink,
  getGuestSourceLinks,
} from '@/guest/guestSandboxHelpers';
import { BrokenSourcePage } from '@/pages/BrokenSourcePage/BrokenSourcePage';
import { SourcesPage } from '@/pages/SourcesPage/SourcesPage';
import { createAppStore } from '@/store';
import { checkSessionThunk, enterDemoMode, loginThunk } from '@/store/authSlice';
import { setSources } from '@/store/sourcesSlice';
import { axiosResponse } from '@/test/httpMock';
import {
  SOURCE_CONFLICT_CODES,
  type SourceLinkResponse,
} from '@/types/api';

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

  it('previews and adds a source via link fallback, deletes with confirmation, and shows global quota', async () => {
    const user = userEvent.setup();
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'GET' && config.url === '/api/users/3/sources') {
        return Promise.resolve(axiosResponse([ACTIVE_SOURCE]));
      }
      if (config.method === 'GET' && config.url === '/api/users/3/sources/quota') {
        return Promise.resolve(
          axiosResponse({ active_count: 1, max_active: 20, remaining: 19 }),
        );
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
    expect(screen.getByText('Активно 1 / 20')).toBeInTheDocument();

    // Add via Platform selector -> "Добавить по ссылке" -> AddSourceSheet
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    await user.click(screen.getByRole('button', { name: 'Добавить по ссылке' }));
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

  it('accepts @username and r/name shorthands and locks detected platform as read-only badge', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.method === 'GET' && config.url === '/api/users/3/sources') {
          return Promise.resolve(axiosResponse([]));
        }
        if (config.method === 'POST' && config.url === '/api/sources/preview') {
          const data = config.data as { url: string };
          if (data.url === '@durov') {
            return Promise.resolve(
              axiosResponse({
                platform: 'telegram',
                canonical_url: 'https://t.me/durov',
                external_id: 'durov',
                name: '@durov',
                existing_source_id: null,
              }),
            );
          }
          return Promise.resolve(
            axiosResponse({
              platform: 'reddit',
              canonical_url: 'https://www.reddit.com/r/rust/',
              external_id: 'rust',
              name: 'r/rust',
              existing_source_id: null,
            }),
          );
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

    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    await user.click(screen.getByRole('button', { name: 'Добавить по ссылке' }));
    const urlInput = screen.getByLabelText('Ссылка на канал или блог');
    expect(urlInput).toHaveAttribute('type', 'text');
    expect(urlInput).toHaveAttribute('inputmode', 'url');

    await user.type(urlInput, '@durov');
    await user.click(screen.getByRole('button', { name: 'Проверить ссылку' }));

    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText('https://t.me/durov')).toBeInTheDocument();
    expect(within(dialog).getByText('Telegram')).toBeInTheDocument();
    // Interactive PlatformPicker must not be rendered on preview step
    expect(
      within(dialog).queryByRole('radiogroup', { name: 'Платформа источника' }),
    ).toBeNull();
    expect(within(dialog).queryByRole('button', { name: 'Habr' })).toBeNull();

    await user.click(within(dialog).getByRole('button', { name: 'Изменить ссылку' }));
    const urlInput2 = within(dialog).getByLabelText('Ссылка на канал или блог');
    await user.clear(urlInput2);
    await user.type(urlInput2, 'r/rust');
    await user.click(within(dialog).getByRole('button', { name: 'Проверить ссылку' }));

    expect(
      await within(dialog).findByText('https://www.reddit.com/r/rust/'),
    ).toBeInTheDocument();
    expect(within(dialog).getByText('Reddit')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'POST',
        url: '/api/sources/preview',
        data: { url: 'r/rust' },
      }),
    );
  });

  it('handles 409 active and disabled duplicates with inline re-enable PATCH', async () => {
    const user = userEvent.setup();
    const disabledSource: SourceLinkResponse = {
      ...ACTIVE_SOURCE,
      id: 42,
      source_id: 42,
      enabled: false,
      status: 'disabled',
      name: 'Disabled Channel',
      canonical_url: 'https://t.me/disabled_ch',
    };

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.method === 'GET' && config.url === '/api/users/3/sources') {
          return Promise.resolve(axiosResponse([ACTIVE_SOURCE, disabledSource]));
        }
        if (config.method === 'POST' && config.url === '/api/sources/preview') {
          const data = config.data as { url: string };
          if (data.url === '@ainewz') {
            return Promise.resolve(
              axiosResponse({
                platform: 'telegram',
                canonical_url: 'https://t.me/ainewz',
                external_id: 'ainewz',
                name: '@ainewz',
                existing_source_id: 100,
              }),
            );
          }
          return Promise.resolve(
            axiosResponse({
              platform: 'telegram',
              canonical_url: 'https://t.me/disabled_ch',
              external_id: 'disabled_ch',
              name: '@disabled_ch',
              existing_source_id: 42,
            }),
          );
        }
        if (config.method === 'POST' && config.url === '/api/users/3/sources') {
          const data = config.data as { url: string };
          const reqConfig = { headers: new AxiosHeaders() };
          if (data.url === 'https://t.me/ainewz') {
            return Promise.reject(
              new AxiosError(
                'Conflict',
                AxiosError.ERR_BAD_REQUEST,
                reqConfig,
                undefined,
                {
                  data: {
                    detail: 'Вы уже подписаны на этот источник',
                    code: SOURCE_CONFLICT_CODES.ALREADY_SUBSCRIBED,
                    existing_source_id: 100,
                    existing_enabled: true,
                  },
                  status: 409,
                  statusText: 'Conflict',
                  headers: {},
                  config: reqConfig,
                },
              ),
            );
          }
          return Promise.reject(
            new AxiosError(
              'Conflict',
              AxiosError.ERR_BAD_REQUEST,
              reqConfig,
              undefined,
              {
                data: {
                  detail:
                    'Этот источник уже добавлен, но отключён. Включите его повторно.',
                  code: SOURCE_CONFLICT_CODES.ALREADY_EXISTS_DISABLED,
                  existing_source_id: 42,
                  existing_enabled: false,
                },
                status: 409,
                statusText: 'Conflict',
                headers: {},
                config: reqConfig,
              },
            ),
          );
        }
        if (config.method === 'PATCH' && config.url === '/api/users/3/sources/42') {
          return Promise.resolve(
            axiosResponse({
              ...disabledSource,
              enabled: true,
              status: 'active',
            }),
          );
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

    // Active duplicate
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    await user.click(screen.getByRole('button', { name: 'Добавить по ссылке' }));
    const dialog = screen.getByRole('dialog');
    await user.type(within(dialog).getByLabelText('Ссылка на канал или блог'), '@ainewz');
    await user.click(within(dialog).getByRole('button', { name: 'Проверить ссылку' }));
    await within(dialog).findByText('https://t.me/ainewz');
    await user.click(within(dialog).getByRole('button', { name: 'Добавить источник' }));

    expect(
      await within(dialog).findByText('Вы уже подписаны на этот источник'),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', { name: 'Включить снова' }),
    ).toBeNull();

    // Disabled duplicate -> re-enable
    await user.click(within(dialog).getByRole('button', { name: 'Изменить ссылку' }));
    const input = within(dialog).getByLabelText('Ссылка на канал или блог');
    await user.clear(input);
    await user.type(input, '@disabled_ch');
    await user.click(within(dialog).getByRole('button', { name: 'Проверить ссылку' }));
    await within(dialog).findByText('https://t.me/disabled_ch');
    await user.click(within(dialog).getByRole('button', { name: 'Добавить источник' }));

    expect(
      await within(dialog).findByText(
        'Этот источник уже добавлен, но отключён. Включите его повторно.',
      ),
    ).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Включить снова' }));
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'PATCH',
        url: '/api/users/3/sources/42',
        data: { enabled: true },
      }),
    );
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('uses live previewSource in guest mode and updates type on guest replace', async () => {
    const user = userEvent.setup();
    const guestSource = addGuestSourceLink(
      'habr',
      'https://habr.com/ru/rss/articles/',
      'Old Habr',
    );

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.method === 'POST' && config.url === '/api/sources/preview') {
          return Promise.resolve(
            axiosResponse({
              platform: 'youtube',
              canonical_url: 'https://www.youtube.com/channel/UC1234567890123456789012',
              external_id: 'UC1234567890123456789012',
              name: 'Veritasium',
              existing_source_id: null,
            }),
          );
        }
        return Promise.resolve(axiosResponse([]));
      });

    const store = createAppStore();
    store.dispatch(enterDemoMode());
    store.dispatch(setSources(getGuestSourceLinks()));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={[`/sources/${guestSource.source_id}/broken`]}>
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

    await user.click(screen.getByRole('button', { name: 'Заменить ссылку' }));
    const dialog = screen.getByRole('dialog');
    const urlInput = within(dialog).getByLabelText('Ссылка на канал или блог');
    await user.clear(urlInput);
    await user.type(urlInput, 'https://www.youtube.com/@veritasium');
    await user.click(within(dialog).getByRole('button', { name: 'Проверить ссылку' }));

    expect(
      await within(dialog).findByText(
        'https://www.youtube.com/channel/UC1234567890123456789012',
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByText('YouTube')).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Сохранить ссылку' }));

    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'POST',
        url: '/api/sources/preview',
        data: { url: 'https://www.youtube.com/@veritasium' },
      }),
    );

    const updated = getGuestSourceLinks();
    expect(updated).toHaveLength(1);
    expect(updated[0].type).toBe('youtube');
    expect(updated[0].canonical_url).toBe(
      'https://www.youtube.com/channel/UC1234567890123456789012',
    );
  });

  it('updates relinked source_id in store, shows Ссылка обновлена toast, and navigates to /sources', async () => {
    const user = userEvent.setup();
    const relinkedSource: SourceLinkResponse = {
      ...BROKEN_SOURCE,
      source_id: 202,
      type: 'telegram',
      name: 'Habr Broken',
      canonical_url: 'https://t.me/new_channel',
      external_id: null,
      status: 'syncing',
      error_reason: null,
    };

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'POST' && config.url === '/api/sources/preview') {
        return Promise.resolve(
          axiosResponse({
            platform: 'telegram',
            canonical_url: 'https://t.me/new_channel',
            external_id: 'new_channel',
            name: '@new_channel',
            existing_source_id: null,
          }),
        );
      }
      if (config.method === 'PATCH' && config.url === '/api/users/3/sources/101') {
        return Promise.resolve(axiosResponse(relinkedSource));
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    store.dispatch(setSources([BROKEN_SOURCE]));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/sources/101/broken']}>
          <Routes>
            <Route path="/sources" element={<div>SOURCES_LIST_PAGE</div>} />
            <Route
              path="/sources/:sourceId/broken"
              element={<BrokenSourcePage />}
            />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    await user.click(screen.getByRole('button', { name: 'Заменить ссылку' }));
    const dialog = screen.getByRole('dialog');
    const urlInput = within(dialog).getByLabelText('Ссылка на канал или блог');
    await user.clear(urlInput);
    await user.type(urlInput, 'https://t.me/new_channel');
    await user.click(within(dialog).getByRole('button', { name: 'Проверить ссылку' }));
    expect(await within(dialog).findByText('https://t.me/new_channel')).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Сохранить ссылку' }));

    expect(await screen.findByText('SOURCES_LIST_PAGE')).toBeInTheDocument();
    expect(screen.getByText('Ссылка обновлена')).toBeInTheDocument();
    const items = store.getState().sources.items;
    expect(items).toHaveLength(1);
    expect(items[0].source_id).toBe(202);
    expect(items[0].canonical_url).toBe('https://t.me/new_channel');
  });

  it('shows Источник включён toast when BrokenSourcePage replace re-enables a 409 disabled duplicate', async () => {
    const user = userEvent.setup();
    const disabledDuplicate: SourceLinkResponse = {
      ...ACTIVE_SOURCE,
      id: 33,
      source_id: 303,
      enabled: false,
      status: 'disabled',
      name: 'Disabled Target',
      canonical_url: 'https://t.me/disabled_target',
    };

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'POST' && config.url === '/api/sources/preview') {
        return Promise.resolve(
          axiosResponse({
            platform: 'telegram',
            canonical_url: 'https://t.me/disabled_target',
            external_id: 'disabled_target',
            name: '@disabled_target',
            existing_source_id: 303,
          }),
        );
      }
      if (config.method === 'PATCH' && config.url === '/api/users/3/sources/101') {
        const reqConfig = { headers: new AxiosHeaders() };
        return Promise.reject(
          new AxiosError(
            'Conflict',
            AxiosError.ERR_BAD_REQUEST,
            reqConfig,
            undefined,
            {
              data: {
                detail:
                  'Этот источник уже добавлен, но отключён. Включите его повторно.',
                code: SOURCE_CONFLICT_CODES.ALREADY_EXISTS_DISABLED,
                existing_source_id: 303,
                existing_enabled: false,
              },
              status: 409,
              statusText: 'Conflict',
              headers: {},
              config: reqConfig,
            },
          ),
        );
      }
      if (config.method === 'PATCH' && config.url === '/api/users/3/sources/303') {
        return Promise.resolve(
          axiosResponse({
            ...disabledDuplicate,
            enabled: true,
            status: 'active',
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    store.dispatch(setSources([BROKEN_SOURCE, disabledDuplicate]));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/sources/101/broken']}>
          <Routes>
            <Route path="/sources" element={<div>SOURCES_LIST_PAGE</div>} />
            <Route
              path="/sources/:sourceId/broken"
              element={<BrokenSourcePage />}
            />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    await user.click(screen.getByRole('button', { name: 'Заменить ссылку' }));
    const dialog = screen.getByRole('dialog');
    const urlInput = within(dialog).getByLabelText('Ссылка на канал или блог');
    await user.clear(urlInput);
    await user.type(urlInput, 'https://t.me/disabled_target');
    await user.click(within(dialog).getByRole('button', { name: 'Проверить ссылку' }));
    await within(dialog).findByText('https://t.me/disabled_target');
    await user.click(within(dialog).getByRole('button', { name: 'Сохранить ссылку' }));

    await user.click(await within(dialog).findByRole('button', { name: 'Включить снова' }));

    expect(await screen.findByText('Источник включён')).toBeInTheDocument();
    expect(screen.queryByText('SOURCES_LIST_PAGE')).toBeNull();
    const items = store.getState().sources.items;
    expect(items).toHaveLength(2);
    expect(items.find((i) => i.source_id === 303)?.enabled).toBe(true);
  });

  it('displays server 422 and 503 messages verbatim when preview rejects a Telegram source', async () => {
    const user = userEvent.setup();
    const personalDetail =
      'Личные аккаунты Telegram не поддерживаются. Укажите ссылку на публичный Telegram-канал.';
    const unavailableDetail =
      'Не удалось проверить источник прямо сейчас. Попробуйте повторить через минуту.';

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.method === 'GET' && config.url === '/api/users/3/sources') {
          return Promise.resolve(axiosResponse([ACTIVE_SOURCE]));
        }
        if (config.method === 'POST' && config.url === '/api/sources/preview') {
          const data = config.data as { url: string };
          const reqConfig = { headers: new AxiosHeaders() };
          if (data.url === '@alice_personal') {
            return Promise.reject(
              new AxiosError(
                'Unprocessable Entity',
                AxiosError.ERR_BAD_REQUEST,
                reqConfig,
                undefined,
                {
                  data: { detail: personalDetail },
                  status: 422,
                  statusText: 'Unprocessable Entity',
                  headers: {},
                  config: reqConfig,
                },
              ),
            );
          }
          return Promise.reject(
            new AxiosError(
              'Service Unavailable',
              AxiosError.ERR_BAD_RESPONSE,
              reqConfig,
              undefined,
              {
                data: { detail: unavailableDetail },
                status: 503,
                statusText: 'Service Unavailable',
                headers: {},
                config: reqConfig,
              },
            ),
          );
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

    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    await user.click(screen.getByRole('button', { name: 'Добавить по ссылке' }));
    const dialog = screen.getByRole('dialog');
    const urlInput = within(dialog).getByLabelText('Ссылка на канал или блог');

    await user.type(urlInput, '@alice_personal');
    await user.click(within(dialog).getByRole('button', { name: 'Проверить ссылку' }));
    expect(await within(dialog).findByText(personalDetail)).toBeInTheDocument();

    const retryUrlInput = within(dialog).getByLabelText('Ссылка на канал или блог');
    await user.clear(retryUrlInput);
    await user.type(retryUrlInput, '@flaky_channel');
    await user.click(within(dialog).getByRole('button', { name: 'Проверить ссылку' }));
    expect(await within(dialog).findByText(unavailableDetail)).toBeInTheDocument();

    expect(
      requestSpy.mock.calls.filter(
        ([cfg]) => cfg.method === 'POST' && cfg.url === '/api/users/3/sources',
      ),
    ).toHaveLength(0);
    expect(store.getState().sources.items).toHaveLength(1);
  });

  it('performs atomic batch-sync swap from PlatformSourcePicker', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.method === 'GET' && config.url === '/api/users/3/sources') {
          return Promise.resolve(axiosResponse([ACTIVE_SOURCE]));
        }
        if (
          config.method === 'GET' &&
          config.url === '/api/users/3/sources/quota'
        ) {
          return Promise.resolve(
            axiosResponse({ active_count: 1, max_active: 20, remaining: 19 }),
          );
        }
        if (
          config.method === 'GET' &&
          config.url?.startsWith('/api/source-discovery/catalog')
        ) {
          return Promise.resolve(
            axiosResponse({
              platform: 'telegram',
              categories: [{ slug: 'it_ai', title: 'IT и AI' }],
              items: [
                {
                  platform: 'telegram',
                  external_id: 'ainewz',
                  canonical_url: 'https://t.me/ainewz',
                  title: 'AI Newz',
                  subtitle: '@ainewz',
                  avatar_url: null,
                  subscribers_count: 50_000,
                  category: 'it_ai',
                  already_added: true,
                  existing_source_id: 100,
                  candidate_token: 'tok-ainewz',
                },
                {
                  platform: 'telegram',
                  external_id: 'rust_lang',
                  canonical_url: 'https://t.me/rust_lang',
                  title: 'Rust News',
                  subtitle: '@rust_lang',
                  avatar_url: null,
                  subscribers_count: 25_000,
                  category: 'it_ai',
                  already_added: false,
                  existing_source_id: null,
                  candidate_token: 'tok-rust',
                },
              ],
            }),
          );
        }
        if (
          config.method === 'POST' &&
          config.url === '/api/users/3/sources/batch-sync'
        ) {
          return Promise.resolve(
            axiosResponse({
              attached: [
                {
                  ...ACTIVE_SOURCE,
                  id: 20,
                  source_id: 200,
                  name: 'Rust News',
                  canonical_url: 'https://t.me/rust_lang',
                  external_id: 'rust_lang',
                },
              ],
              detached_ids: [100],
              skipped_existing: 0,
              active_count: 1,
              max_active: 20,
            }),
          );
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
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    await user.click(screen.getByRole('button', { name: /Telegram/ }));

    expect(await screen.findByText('Rust News')).toBeInTheDocument();
    const checkboxes = screen.getAllByRole('checkbox');
    expect(checkboxes[0]).toBeChecked();
    expect(checkboxes[1]).not.toBeChecked();

    await user.click(checkboxes[0]);
    await user.click(checkboxes[1]);
    await user.click(screen.getByRole('button', { name: 'Готово (выбрано 1)' }));

    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'POST',
        url: '/api/users/3/sources/batch-sync',
        data: {
          attach_tokens: ['tok-rust'],
          detach_source_ids: [100],
        },
      }),
    );
  });

  it('shows backend Russian message when re-enabling disabled source returns 409 SOURCE_QUOTA_EXCEEDED', async () => {
    const user = userEvent.setup();
    const disabledSource: SourceLinkResponse = {
      ...ACTIVE_SOURCE,
      id: 44,
      source_id: 404,
      enabled: false,
      status: 'disabled',
      name: 'Disabled Overflow',
      canonical_url: 'https://t.me/disabled_overflow',
    };
    const quotaMessage =
      'Достигнут лимит 20 активных источников. Отключите лишний источник, чтобы включить новый.';

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'GET' && config.url === '/api/users/3/sources') {
        return Promise.resolve(axiosResponse([disabledSource]));
      }
      if (
        config.method === 'GET' &&
        config.url === '/api/users/3/sources/quota'
      ) {
        return Promise.resolve(
          axiosResponse({ active_count: 20, max_active: 20, remaining: 0 }),
        );
      }
      if (
        config.method === 'PATCH' &&
        config.url === '/api/users/3/sources/404'
      ) {
        const reqConfig = { headers: new AxiosHeaders() };
        return Promise.reject(
          new AxiosError(
            'Conflict',
            AxiosError.ERR_BAD_REQUEST,
            reqConfig,
            undefined,
            {
              data: {
                detail: quotaMessage,
                code: SOURCE_CONFLICT_CODES.QUOTA_EXCEEDED,
              },
              status: 409,
              statusText: 'Conflict',
              headers: {},
              config: reqConfig,
            },
          ),
        );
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

    expect(await screen.findByText('Disabled Overflow')).toBeInTheDocument();
    await user.click(
      screen.getByRole('button', { name: 'Включить источник Disabled Overflow' }),
    );
    expect(await screen.findByText(quotaMessage)).toBeInTheDocument();
  });

  it('treats guest_live session as unregistered guest: fetches /capabilities and opens GuestRegisterPromptDialog on OAuth card click', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.method === 'GET' && config.url === '/api/users/77/sources') {
          return Promise.resolve(axiosResponse([]));
        }
        if (
          config.method === 'GET' &&
          config.url === '/api/users/77/sources/quota'
        ) {
          return Promise.resolve(
            axiosResponse({ active_count: 0, max_active: 20, remaining: 20 }),
          );
        }
        if (
          config.method === 'GET' &&
          config.url === '/api/source-import/capabilities'
        ) {
          return Promise.resolve(
            axiosResponse({
              youtube_oauth: true,
              reddit_oauth: false,
              telegram_mtproto: false,
            }),
          );
        }
        if (
          config.method === 'GET' &&
          config.url?.startsWith('/api/source-discovery/catalog')
        ) {
          return Promise.resolve(
            axiosResponse({ categories: [], items: [] }),
          );
        }
        return Promise.resolve(axiosResponse({}));
      });

    const store = createAppStore();
    const requestId = 'guest-live-init';
    store.dispatch({
      type: checkSessionThunk.pending.type,
      meta: { requestId },
    });
    store.dispatch({
      type: checkSessionThunk.fulfilled.type,
      payload: { userId: 77, email: null, isGuest: true },
      meta: { requestId },
    });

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

    // Open platform selector -> YouTube picker
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    await user.click(screen.getByRole('button', { name: /YouTube/i }));

    // OAuth card must be visible for guest_live
    const oauthCard = await screen.findByRole('button', {
      name: /Загрузить мои подписки YouTube/i,
    });
    expect(oauthCard).toBeInTheDocument();

    // Clicking OAuth card must open GuestRegisterPromptDialog
    await user.click(oauthCard);
    expect(await screen.findByText('Нужен аккаунт Upivo')).toBeInTheDocument();

    // Must call /api/source-import/capabilities even for guest_live
    const capabilitiesCalls = requestSpy.mock.calls.filter(
      ([cfg]) => cfg.url === '/api/source-import/capabilities',
    );
    expect(capabilitiesCalls).toHaveLength(1);
  });
});
