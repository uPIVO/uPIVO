import { act, render, screen } from '@testing-library/react';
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
import {
  REGISTER_DRAFT_STORAGE_KEY,
  addDraftInterest,
  addDraftSource,
  setDraftAcceptedPrivacy,
  setDraftAcceptedTerms,
  setDraftConfirmPassword,
  setDraftEmail,
  setDraftPassword,
  setRegistrationFlow,
} from '@/store/onboardingDraftSlice';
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

  it('finalizes deferred registration atomically on step 3, handles 409 preserving draft, and redirects after F5 reload', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockRejectedValueOnce(
        axiosHttpError({ detail: 'Email already registered' }, 409),
      )
      .mockResolvedValueOnce(
        axiosResponse(
          {
            id: 99,
            email: 'fresh@example.com',
            created_at: '2026-12-26T12:00:00Z',
            token: 'jwt',
            token_type: 'bearer',
            is_guest: false,
            initial_run: makeQueuedRun(),
          },
          201,
        ),
      );

    const store = createAppStore();
    store.dispatch(setRegistrationFlow(true));
    store.dispatch(setDraftEmail('taken@example.com'));
    store.dispatch(setDraftPassword('StrongPass123'));
    store.dispatch(setDraftConfirmPassword('StrongPass123'));
    store.dispatch(setDraftAcceptedTerms(true));
    store.dispatch(setDraftAcceptedPrivacy(true));
    store.dispatch(
      addDraftSource({
        type: 'telegram',
        url: 'https://t.me/pg_news',
        name: '@pg_news',
      }),
    );
    store.dispatch(addDraftInterest('PostgreSQL'));

    const view = render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/onboarding/interests']}>
          <Routes>
            <Route
              path="/onboarding/interests"
              element={<OnboardingInterestsPage />}
            />
            <Route path="/register" element={<div>REGISTER_PAGE</div>} />
            <Route path="/login" element={<div>LOGIN_PAGE</div>} />
            <Route path="/feed" element={<div>FEED_HOME</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('Шаг 3 из 3')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Перейти в ленту' }));

    // 409: ошибка занятой почты + кнопки «Изменить почту» и «Войти», черновик сохранён
    expect(
      await screen.findByText('Аккаунт с такой почтой уже зарегистрирован'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Изменить почту' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Войти' })).toBeInTheDocument();
    expect(store.getState().onboardingDraft.sources).toHaveLength(1);
    expect(store.getState().onboardingDraft.interests).toHaveLength(1);

    // Меняем почту в черновике и повторяем завершение
    act(() => {
      store.dispatch(setDraftEmail('fresh@example.com'));
    });
    await user.click(screen.getByRole('button', { name: 'Перейти в ленту' }));

    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({
        url: '/api/auth/register',
        method: 'POST',
        data: {
          email: 'fresh@example.com',
          password: 'StrongPass123',
          sources: [
            {
              type: 'telegram',
              url: 'https://t.me/pg_news',
              name: '@pg_news',
            },
          ],
          interests: [{ text: 'PostgreSQL' }],
          complete_onboarding: true,
        },
      }),
    );
    expect(store.getState().auth.mode).toBe('authenticated');
    expect(store.getState().onboardingDraft.sources).toHaveLength(0);
    expect(sessionStorage.getItem(REGISTER_DRAFT_STORAGE_KEY)).toBeNull();
    view.unmount();

    // Имитация F5: в sessionStorage остались источники/интересы, но память очищена
    sessionStorage.setItem(
      REGISTER_DRAFT_STORAGE_KEY,
      JSON.stringify({
        acceptedTerms: true,
        acceptedPrivacy: true,
        sources: [
          {
            type: 'telegram',
            url: 'https://t.me/pg_news',
            name: '@pg_news',
          },
        ],
        interests: [{ localId: 1, text: 'Rust' }],
      }),
    );
    const reloadedStore = createAppStore();
    render(
      <Provider store={reloadedStore}>
        <MemoryRouter initialEntries={['/onboarding/interests']}>
          <Routes>
            <Route
              path="/onboarding/interests"
              element={<OnboardingInterestsPage />}
            />
            <Route path="/register" element={<div>REGISTER_PAGE</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    await user.click(screen.getByRole('button', { name: 'Перейти в ленту' }));
    expect(await screen.findByText('REGISTER_PAGE')).toBeInTheDocument();
    expect(reloadedStore.getState().onboardingDraft.sources).toHaveLength(1);
    expect(reloadedStore.getState().onboardingDraft.interests).toHaveLength(1);
  });
});
