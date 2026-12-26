import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, AxiosHeaders } from 'axios';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import {
  addGuestSourceLink,
  getGuestSourceLinks,
  updateGuestSourceLink,
} from '@/guest/guestSandboxHelpers';
import {
  hasLiveGuestHint,
  loadGuestState,
} from '@/guest/guestStorage';
import { OnboardingInterestsPage } from '@/pages/OnboardingInterestsPage/OnboardingInterestsPage';
import { OnboardingSourcesPage } from '@/pages/OnboardingSourcesPage/OnboardingSourcesPage';
import { WelcomePage } from '@/pages/WelcomePage/WelcomePage';
import { createAppStore } from '@/store';
import { loginThunk } from '@/store/authSlice';
import { axiosResponse } from '@/test/httpMock';
import { SOURCE_ERROR_MESSAGES } from '@/utils/sourceUrl';

describe('Guest onboarding flow', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('completes Welcome -> Sources (guest with server preview) -> Interests (guest-complete) -> /feed', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.method === 'POST' && config.url === '/api/sources/preview') {
          return Promise.resolve(
            axiosResponse({
              platform: 'telegram',
              canonical_url: 'https://t.me/pg_news',
              external_id: 'pg_news',
              name: '@pg_news',
              existing_source_id: null,
            }),
          );
        }
        if (
          config.method === 'POST' &&
          config.url === '/api/onboarding/guest-complete'
        ) {
          return Promise.resolve(
            axiosResponse(
              {
                user_id: 42,
                is_guest: true,
                token: 'guest-jwt',
                token_type: 'bearer',
                initial_run: {
                  status: 'queued',
                  is_active: true,
                  generation: 1,
                  sources_total: 1,
                  sources_processed: 0,
                  sources_failed: 0,
                  items_collected: 0,
                  items_analyzed: 0,
                  items_reused: 0,
                  reason_code: null,
                  message: 'Ставим первичную синхронизацию в очередь.',
                  can_retry: false,
                  manual_retries_used: 0,
                  manual_retries_remaining: 2,
                  queued_at: '2026-12-21T19:00:00Z',
                  started_at: null,
                  completed_at: null,
                  updated_at: '2026-12-21T19:00:00Z',
                },
              },
              202,
            ),
          );
        }
        return Promise.resolve(axiosResponse([]));
      });
    const store = createAppStore();

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/']}>
          <Routes>
            <Route path="/" element={<WelcomePage />} />
            <Route path="/onboarding/sources" element={<OnboardingSourcesPage />} />
            <Route path="/onboarding/interests" element={<OnboardingInterestsPage />} />
            <Route path="/feed" element={<div>FEED_HOME</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText(/PostgreSQL 18/)).toBeInTheDocument();
    expect(screen.getByText('Пример карточки в вашей ленте')).toBeInTheDocument();
    expect(screen.getByText('4 источника')).toBeInTheDocument();
    expect(screen.queryByText(/Умная лента/i)).toBeNull();
    expect(screen.queryByText(/Кластер/i)).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Начать настройку' }));
    expect(screen.getByText('Шаг 1 из 2')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Пока ничего не добавлено. Добавьте хотя бы один источник, чтобы продолжить настройку ленты.',
      ),
    ).toBeInTheDocument();
    const continueButton = screen.getByRole('button', { name: 'Продолжить' });
    expect(continueButton).not.toBeDisabled();
    expect(continueButton).toHaveAttribute('aria-disabled', 'true');

    const urlInput = screen.getByLabelText('Ссылка на источник');
    expect(urlInput).toHaveAttribute('type', 'text');
    expect(urlInput).toHaveAttribute('inputmode', 'url');

    await user.type(urlInput, 'https://vc.ru/tech');
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      SOURCE_ERROR_MESSAGES.UNSUPPORTED_DOMAIN,
    );
    expect(requestSpy).not.toHaveBeenCalled();
    expect(continueButton).toHaveAttribute('aria-disabled', 'true');

    await user.clear(urlInput);
    await user.type(urlInput, 'https://t.me/pg_news');
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    expect(await screen.findByText('Telegram · @pg_news')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'POST',
        url: '/api/sources/preview',
        data: { url: 'https://t.me/pg_news' },
      }),
    );
    expect(continueButton).toBeEnabled();

    await user.click(continueButton);
    expect(screen.getByText('Шаг 2 из 2')).toBeInTheDocument();

    const interestInput = screen.getByLabelText('Новая тема');
    await user.type(interestInput, 'PostgreSQL');
    await user.click(screen.getByRole('button', { name: 'Добавить' }));
    expect(screen.getByText('PostgreSQL')).toBeInTheDocument();

    await user.type(interestInput, 'postgresql');
    await user.click(screen.getByRole('button', { name: 'Добавить' }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Эта тема уже есть в вашем списке',
    );

    await user.click(screen.getByRole('button', { name: 'Перейти в ленту' }));
    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();

    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'POST',
        url: '/api/onboarding/guest-complete',
        data: expect.objectContaining({
          sources: [
            {
              type: 'telegram',
              url: 'https://t.me/pg_news',
              name: '@pg_news',
            },
          ],
          interests: [{ text: 'PostgreSQL' }],
        }),
      }),
    );
    expect(hasLiveGuestHint()).toBe(true);
    expect(loadGuestState().sources).toHaveLength(0);
    expect(store.getState().auth.mode).toBe('guest_live');
    expect(store.getState().auth.session).toEqual({
      userId: 42,
      email: null,
      isGuest: true,
      guestUnrestrictedMode: false,
    });
    expect(store.getState().onboarding.run?.status).toBe('queued');
  });

  it('enables Demo Mode button at 0 sources, skips interests with zero API calls, and hides it for authenticated users', async () => {
    const user = userEvent.setup();
    const requestSpy = vi.spyOn(httpClient, 'request');
    const store = createAppStore();

    const guestView = render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/onboarding/sources']}>
          <Routes>
            <Route path="/onboarding/sources" element={<OnboardingSourcesPage />} />
            <Route path="/feed" element={<div>DEMO_FEED</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      screen.getByRole('button', { name: 'Продолжить' }),
    ).toHaveAttribute('aria-disabled', 'true');
    const demoButton = screen.getByRole('button', {
      name: 'Открыть демо без настройки',
    });
    expect(demoButton).toBeEnabled();

    await user.click(demoButton);
    expect(await screen.findByText('DEMO_FEED')).toBeInTheDocument();
    expect(store.getState().auth.mode).toBe('demo');
    expect(loadGuestState().demoMode).toBe(true);
    expect(requestSpy).not.toHaveBeenCalled();
    guestView.unmount();

    const authedStore = createAppStore();
    authedStore.dispatch(
      loginThunk.fulfilled(
        { userId: 7, email: 'user@example.com', isGuest: false },
        'login',
        { email: 'user@example.com', password: 'pw' },
      ),
    );
    render(
      <Provider store={authedStore}>
        <MemoryRouter initialEntries={['/onboarding/sources']}>
          <Routes>
            <Route path="/onboarding/sources" element={<OnboardingSourcesPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );
    expect(
      screen.queryByRole('button', { name: 'Открыть демо без настройки' }),
    ).toBeNull();
  });

  it('resolves YouTube @handle and Habr hub via server preview in guest mode and shows exact 422 detail', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'POST' && config.url === '/api/sources/preview') {
        const data = config.data as { url: string };
        if (data.url === 'https://www.youtube.com/@veritasium') {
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
        if (data.url === 'habr.com/ru/hubs/python/') {
          return Promise.resolve(
            axiosResponse({
              platform: 'habr',
              canonical_url: 'https://habr.com/ru/rss/hubs/python/articles/',
              external_id: 'habr:hub:python',
              name: 'Habr · Python',
              existing_source_id: null,
            }),
          );
        }
        const reqConfig = { headers: new AxiosHeaders() };
        return Promise.reject(
          new AxiosError(
            'Unprocessable Entity',
            AxiosError.ERR_BAD_REQUEST,
            reqConfig,
            undefined,
            {
              data: { detail: 'YouTube-канал не найден. Проверьте ссылку на канал.' },
              status: 422,
              statusText: 'Unprocessable Entity',
              headers: {},
              config: reqConfig,
            },
          ),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAppStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/onboarding/sources']}>
          <Routes>
            <Route path="/onboarding/sources" element={<OnboardingSourcesPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    const urlInput = screen.getByLabelText('Ссылка на источник');

    // Exact 422 detail is preserved (no generic override)
    await user.type(urlInput, 'https://www.youtube.com/@missing_channel');
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'YouTube-канал не найден. Проверьте ссылку на канал.',
    );

    // YouTube @handle resolved
    await user.clear(urlInput);
    await user.type(urlInput, 'https://www.youtube.com/@veritasium');
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    expect(await screen.findByText('YouTube · Veritasium')).toBeInTheDocument();

    // Habr hub resolved
    await user.clear(urlInput);
    await user.type(urlInput, 'habr.com/ru/hubs/python/');
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    expect(await screen.findByText('Habr · Habr · Python')).toBeInTheDocument();

    const saved = loadGuestState();
    expect(saved.sources).toHaveLength(2);
    expect(saved.sources.map((s) => s.url)).toContain(
      'https://www.youtube.com/channel/UC1234567890123456789012',
    );
    expect(saved.sources.map((s) => s.url)).toContain(
      'https://habr.com/ru/rss/hubs/python/articles/',
    );
  });

  it('re-enables a disabled duplicate guest source inline', async () => {
    const user = userEvent.setup();
    const existing = addGuestSourceLink(
      'telegram',
      'https://t.me/disabled_guest',
      '@disabled_guest',
    );
    updateGuestSourceLink(existing.source_id, { enabled: false });

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'POST' && config.url === '/api/sources/preview') {
        return Promise.resolve(
          axiosResponse({
            platform: 'telegram',
            canonical_url: 'https://t.me/disabled_guest',
            external_id: 'disabled_guest',
            name: '@disabled_guest',
            existing_source_id: null,
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAppStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/onboarding/sources']}>
          <Routes>
            <Route path="/onboarding/sources" element={<OnboardingSourcesPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    const urlInput = screen.getByLabelText('Ссылка на источник');
    await user.type(urlInput, '@disabled_guest');
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Этот источник уже добавлен, но отключён. Включите его повторно.',
    );

    await user.click(screen.getByRole('button', { name: 'Включить источник' }));

    const sources = getGuestSourceLinks();
    expect(sources).toHaveLength(1);
    expect(sources[0].enabled).toBe(true);
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
