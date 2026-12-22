import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import {
  hasLiveGuestHint,
  loadGuestState,
  saveGuestState,
} from '@/guest/guestStorage';
import { createAppStore } from '@/store';
import { loginThunk } from '@/store/authSlice';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';
import type { InitialRunStatusResponse } from '@/types/api';
import { OnboardingInterestsPage } from '../OnboardingInterestsPage';

function makeQueuedRun(): InitialRunStatusResponse {
  return {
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
    queued_at: '2026-12-21T17:00:00Z',
    started_at: null,
    completed_at: null,
    updated_at: '2026-12-21T17:00:00Z',
  };
}

function renderPage(authenticated: boolean) {
  const store = createAppStore();
  if (authenticated) {
    store.dispatch(
      loginThunk.fulfilled(
        {
          userId: 7,
          email: 'user@example.com',
          isGuest: false,
        },
        'test-login',
        { email: 'user@example.com', password: 'password123' },
      ),
    );
  }

  render(
    <Provider store={store}>
      <MemoryRouter initialEntries={['/onboarding/interests']}>
        <Routes>
          <Route
            path="/onboarding/interests"
            element={<OnboardingInterestsPage />}
          />
          <Route
            path="/onboarding/sources"
            element={<div>ONBOARDING_SOURCES</div>}
          />
          <Route path="/feed" element={<div>FEED_HOME</div>} />
          <Route path="/register" element={<div>REGISTER_PAGE</div>} />
          <Route path="/login" element={<div>LOGIN_PAGE</div>} />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );

  return store;
}

describe('OnboardingInterestsPage', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('calls POST /api/onboarding/complete once and navigates to /feed on "Перейти в ленту"', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/users/7/interests') {
          return Promise.resolve(axiosResponse([]));
        }
        if (config.url === '/api/onboarding/complete') {
          return Promise.resolve(axiosResponse(makeQueuedRun(), 202));
        }
        return Promise.resolve(axiosResponse({}));
      });

    const store = renderPage(true);

    await user.click(screen.getByRole('button', { name: 'Перейти в ленту' }));

    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
    const completeCalls = requestSpy.mock.calls.filter(
      ([config]) => config.url === '/api/onboarding/complete',
    );
    expect(completeCalls).toHaveLength(1);
    expect(completeCalls[0]?.[0]).toEqual(
      expect.objectContaining({
        url: '/api/onboarding/complete',
        method: 'POST',
      }),
    );
    expect(store.getState().onboarding.run?.status).toBe('queued');
  });

  it('calls POST /api/onboarding/complete once and navigates to /feed on "Пропустить"', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/users/7/interests') {
          return Promise.resolve(axiosResponse([]));
        }
        if (config.url === '/api/onboarding/complete') {
          return Promise.resolve(axiosResponse(makeQueuedRun(), 202));
        }
        return Promise.resolve(axiosResponse({}));
      });

    renderPage(true);

    await user.click(screen.getByRole('button', { name: 'Пропустить' }));

    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
    const completeCalls = requestSpy.mock.calls.filter(
      ([config]) => config.url === '/api/onboarding/complete',
    );
    expect(completeCalls).toHaveLength(1);
    expect(completeCalls[0]?.[0]).toEqual(
      expect.objectContaining({
        url: '/api/onboarding/complete',
        method: 'POST',
      }),
    );
  });

  it('prevents duplicate /api/onboarding/complete calls on double click', async () => {
    const user = userEvent.setup();
    let resolveComplete: (() => void) | undefined;

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/users/7/interests') {
          return Promise.resolve(axiosResponse([]));
        }
        if (config.url === '/api/onboarding/complete') {
          return new Promise((resolve) => {
            resolveComplete = () =>
              resolve(axiosResponse(makeQueuedRun(), 202));
          });
        }
        return Promise.resolve(axiosResponse({}));
      });

    renderPage(true);

    const continueButton = screen.getByRole('button', {
      name: 'Перейти в ленту',
    });
    const skipButton = screen.getByRole('button', { name: 'Пропустить' });

    await user.click(continueButton);
    expect(continueButton).toBeDisabled();
    expect(skipButton).toBeDisabled();

    await user.click(continueButton);
    await user.click(skipButton);

    const completeCalls = requestSpy.mock.calls.filter(
      ([config]) => config.url === '/api/onboarding/complete',
    );
    expect(completeCalls).toHaveLength(1);

    resolveComplete?.();
    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
  });

  it('navigates to /feed even when POST /api/onboarding/complete fails transiently', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/users/7/interests') {
          return Promise.resolve(axiosResponse([]));
        }
        if (config.url === '/api/onboarding/complete') {
          return Promise.reject(
            axiosHttpError({ detail: 'Temporary error' }, 500),
          );
        }
        return Promise.resolve(axiosResponse({}));
      });

    renderPage(true);

    await user.click(screen.getByRole('button', { name: 'Перейти в ленту' }));

    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
    const completeCalls = requestSpy.mock.calls.filter(
      ([config]) => config.url === '/api/onboarding/complete',
    );
    expect(completeCalls).toHaveLength(1);
  });

  it('calls POST /api/onboarding/guest-complete for unauthenticated draft "Пропустить" and enters live guest mode', async () => {
    const user = userEvent.setup();
    saveGuestState({
      ...loadGuestState(),
      sources: [
        {
          id: -1,
          type: 'telegram',
          url: 'https://t.me/pg_news',
          name: '@pg_news',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-21T19:00:00Z',
        },
      ],
    });
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/onboarding/guest-complete') {
          return Promise.resolve(
            axiosResponse(
              {
                user_id: 42,
                is_guest: true,
                token: 'guest-jwt',
                token_type: 'bearer',
                initial_run: makeQueuedRun(),
              },
              202,
            ),
          );
        }
        return Promise.resolve(axiosResponse([]));
      });

    const store = renderPage(false);

    await user.click(screen.getByRole('button', { name: 'Пропустить' }));

    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
    expect(hasLiveGuestHint()).toBe(true);
    expect(loadGuestState().sources).toHaveLength(0);
    expect(store.getState().auth.mode).toBe('guest_live');
    expect(store.getState().onboarding.run?.status).toBe('queued');
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/onboarding/guest-complete',
        method: 'POST',
      }),
    );
  });

  it('stays on screen with recovery actions on 429/503 and preserves local draft', async () => {
    const user = userEvent.setup();
    saveGuestState({
      ...loadGuestState(),
      sources: [
        {
          id: -1,
          type: 'telegram',
          url: 'https://t.me/pg_news',
          name: '@pg_news',
          enabled: true,
          status: 'active',
          createdAt: '2026-12-21T19:00:00Z',
        },
      ],
      interests: [{ id: -1, text: 'PostgreSQL' }],
    });
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError(
        {
          detail:
            'Превышен лимит гостевых запусков с вашей сети. Создайте аккаунт, войдите или откройте демо.',
          code: 'guest_live_run_rate_limited',
          retry_after_seconds: 30,
        },
        429,
      ),
    );

    renderPage(false);

    await user.click(screen.getByRole('button', { name: 'Перейти в ленту' }));

    expect(await screen.findByText('Слишком много запусков')).toBeInTheDocument();
    expect(screen.getByText(/30 сек\./)).toBeInTheDocument();
    expect(loadGuestState().sources).toHaveLength(1);
    expect(loadGuestState().interests).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'Войти' })).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Открыть демо' }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Создать аккаунт' }));
    expect(await screen.findByText('REGISTER_PAGE')).toBeInTheDocument();
  });

  it('does not redirect back to /feed when user navigates back during in-flight complete', async () => {
    const user = userEvent.setup();
    let resolveComplete!: (value: unknown) => void;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.url === '/api/users/7/interests') {
        return Promise.resolve(axiosResponse([]));
      }
      if (config.url === '/api/onboarding/complete') {
        return new Promise((resolve) => {
          resolveComplete = resolve;
        }) as ReturnType<typeof httpClient.request>;
      }
      return Promise.resolve(axiosResponse({}));
    });

    const store = renderPage(true);

    await user.click(screen.getByRole('button', { name: 'Перейти в ленту' }));
    await user.click(screen.getByRole('button', { name: 'Назад' }));
    expect(await screen.findByText('ONBOARDING_SOURCES')).toBeInTheDocument();

    resolveComplete(axiosResponse(makeQueuedRun(), 202));
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(screen.getByText('ONBOARDING_SOURCES')).toBeInTheDocument();
    expect(screen.queryByText('FEED_HOME')).toBeNull();
    expect(store.getState().onboarding.run?.status).toBe('queued');
  });
});
