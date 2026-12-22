import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { saveGuestState, createDefaultGuestState } from '@/guest/guestStorage';
import { createAppStore } from '@/store';
import {
  completeGuestOnboardingThunk,
  enterDemoMode,
} from '@/store/authSlice';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';
import { RegisterPage } from '../RegisterPage';

function renderRegister(
  store = createAppStore(),
  initialEntry: string | { pathname: string; state?: unknown } = '/register',
) {
  render(
    <Provider store={store}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/onboarding/sources" element={<div>ONBOARDING_SOURCES</div>} />
          <Route path="/feed" element={<div>FEED_HOME</div>} />
          <Route path="/documents" element={<div>DOCUMENTS_PAGE</div>} />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );
  return store;
}

describe('RegisterPage', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('validates password length, match, and both unchecked 152-FZ checkboxes without OAuth/OTP', async () => {
    const user = userEvent.setup();
    renderRegister();

    expect(screen.getByText('Шаг 1 из 3')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Яндекс/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /VK/i })).toBeNull();
    expect(screen.queryByText(/код подтверждения/i)).toBeNull();

    const termsCheckbox = screen.getByRole('checkbox', { name: /условия сервиса/i });
    const privacyCheckbox = screen.getByRole('checkbox', { name: /персональных данных/i });
    expect(termsCheckbox).not.toBeChecked();
    expect(privacyCheckbox).not.toBeChecked();

    await user.type(screen.getByLabelText('Электронная почта'), 'user@example.com');
    await user.type(screen.getByLabelText('Пароль'), 'short');
    await user.type(screen.getByLabelText('Повторите пароль'), 'different');
    await user.click(screen.getByRole('button', { name: 'Продолжить' }));

    expect(screen.getByText('Пароль должен быть не короче 8 символов')).toBeInTheDocument();
    expect(screen.getByText('Пароли не совпадают')).toBeInTheDocument();
    expect(screen.getByText('Необходимо принять условия сервиса')).toBeInTheDocument();
    expect(
      screen.getByText('Необходимо дать согласие на обработку персональных данных'),
    ).toBeInTheDocument();
  });

  it('shows 409 duplicate email error and navigates fresh user to /onboarding/sources', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Email exists' }, 409))
      .mockResolvedValueOnce(
        axiosResponse({ id: 1, email: 'new@example.com', created_at: '2026-12-20T00:00:00Z' }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok',
          token_type: 'bearer',
          user_id: 1,
          email: 'new@example.com',
        }),
      );

    renderRegister();

    await user.type(screen.getByLabelText('Электронная почта'), 'new@example.com');
    await user.type(screen.getByLabelText('Пароль'), 'strongpass1');
    await user.type(screen.getByLabelText('Повторите пароль'), 'strongpass1');
    await user.click(screen.getByRole('checkbox', { name: /условия сервиса/i }));
    await user.click(screen.getByRole('checkbox', { name: /персональных данных/i }));
    await user.click(screen.getByRole('button', { name: 'Продолжить' }));

    expect(
      await screen.findByText('Аккаунт с такой почтой уже зарегистрирован'),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Продолжить' }));

    expect(await screen.findByText('ONBOARDING_SOURCES')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenCalledTimes(3);
    expect(requestSpy).not.toHaveBeenCalledWith(
      expect.objectContaining({ url: '/api/onboarding/complete' }),
    );
  });

  it('skips step subtitle, migrates guest data, and lands straight on /feed from completed guest mode', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.demoMode = false;
    guest.sources = [
      {
        id: -1,
        type: 'telegram',
        url: 'https://t.me/dev_news',
        name: '@dev_news',
        enabled: true,
        status: 'active',
        createdAt: '2026-12-20T00:00:00Z',
      },
    ];
    guest.interests = [{ id: -1, text: 'PostgreSQL' }];
    saveGuestState(guest);

    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.url === '/api/auth/register') {
        return Promise.resolve(
          axiosResponse({ id: 5, email: 'guest@example.com', created_at: '2026-12-20T00:00:00Z' }),
        );
      }
      if (config.url === '/api/auth/login') {
        return Promise.resolve(
          axiosResponse({
            token: 'tok',
            token_type: 'bearer',
            user_id: 5,
            email: 'guest@example.com',
          }),
        );
      }
      if (config.url === '/api/users/5/sources') {
        return Promise.resolve(axiosResponse({ id: 10, source_id: 10 }));
      }
      if (config.url === '/api/users/5/interests') {
        return Promise.resolve(axiosResponse({ id: 20, text: 'PostgreSQL' }));
      }
      if (config.url === '/api/onboarding/complete') {
        return Promise.resolve(
          axiosResponse(
            {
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
            },
            202,
          ),
        );
      }
      return Promise.resolve(axiosResponse({}));
    });

    const store = createAppStore();
    renderRegister(store, {
      pathname: '/register',
      state: { fromBlockedDraft: true },
    });

    expect(screen.queryByText('Шаг 1 из 3')).toBeNull();

    await user.type(screen.getByLabelText('Электронная почта'), 'guest@example.com');
    await user.type(screen.getByLabelText('Пароль'), 'strongpass1');
    await user.type(screen.getByLabelText('Повторите пароль'), 'strongpass1');
    await user.click(screen.getByRole('checkbox', { name: /условия сервиса/i }));
    await user.click(screen.getByRole('checkbox', { name: /персональных данных/i }));
    await user.click(screen.getByRole('button', { name: 'Создать аккаунт' }));

    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
    expect(store.getState().ui.toast?.message).toBe(
      'Аккаунт создан, настройки перенесены',
    );
    expect(localStorage.getItem('upivo_guest_v1')).toBeNull();
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({ url: '/api/users/5/sources', method: 'POST' }),
    );
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({ url: '/api/users/5/interests', method: 'POST' }),
    );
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

  it('shows honest warning toast when guest migration partially fails', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.demoMode = false;
    guest.sources = [
      {
        id: -1,
        type: 'telegram',
        url: 'https://t.me/dev_news',
        name: '@dev_news',
        enabled: true,
        status: 'active',
        createdAt: '2026-12-20T00:00:00Z',
      },
    ];
    guest.interests = [{ id: -1, text: 'PostgreSQL' }];
    saveGuestState(guest);

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/auth/register') {
          return Promise.resolve(
            axiosResponse({ id: 5, email: 'guest@example.com', created_at: '2026-12-20T00:00:00Z' }),
          );
        }
        if (config.url === '/api/auth/login') {
          return Promise.resolve(
            axiosResponse({
              token: 'tok',
              token_type: 'bearer',
              user_id: 5,
              email: 'guest@example.com',
            }),
          );
        }
        if (config.url === '/api/users/5/sources') {
          return Promise.reject(axiosHttpError({ detail: 'Server Error' }, 500));
        }
        if (config.url === '/api/users/5/interests') {
          return Promise.resolve(axiosResponse({ id: 20, text: 'PostgreSQL' }));
        }
        return Promise.resolve(axiosResponse({}));
      });

    const store = createAppStore();
    renderRegister(store, {
      pathname: '/register',
      state: { fromBlockedDraft: true },
    });

    await user.type(screen.getByLabelText('Электронная почта'), 'guest@example.com');
    await user.type(screen.getByLabelText('Пароль'), 'strongpass1');
    await user.type(screen.getByLabelText('Повторите пароль'), 'strongpass1');
    await user.click(screen.getByRole('checkbox', { name: /условия сервиса/i }));
    await user.click(screen.getByRole('checkbox', { name: /персональных данных/i }));
    await user.click(screen.getByRole('button', { name: 'Создать аккаунт' }));

    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
    expect(store.getState().ui.toast?.message).toContain(
      'часть настроек не перенеслась',
    );
    expect(store.getState().ui.toast?.message).toContain(
      'источники: @dev_news (Server Error)',
    );
    expect(localStorage.getItem('upivo_guest_v1')).not.toBeNull();
    expect(requestSpy).not.toHaveBeenCalledWith(
      expect.objectContaining({ url: '/api/onboarding/complete' }),
    );
  });

  it('keeps submit button disabled while POST /api/onboarding/complete is in-flight after guest migration', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.demoMode = false;
    guest.sources = [
      {
        id: -1,
        type: 'telegram',
        url: 'https://t.me/dev_news',
        name: '@dev_news',
        enabled: true,
        status: 'active',
        createdAt: '2026-12-20T00:00:00Z',
      },
    ];
    saveGuestState(guest);

    let resolveComplete!: (value: unknown) => void;
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/auth/register') {
          return Promise.resolve(
            axiosResponse({
              id: 5,
              email: 'guest@example.com',
              created_at: '2026-12-20T00:00:00Z',
            }),
          );
        }
        if (config.url === '/api/auth/login') {
          return Promise.resolve(
            axiosResponse({
              token: 'tok',
              token_type: 'bearer',
              user_id: 5,
              email: 'guest@example.com',
            }),
          );
        }
        if (config.url === '/api/users/5/sources') {
          return Promise.resolve(axiosResponse({ id: 10, source_id: 10 }));
        }
        if (config.url === '/api/onboarding/complete') {
          return new Promise((resolve) => {
            resolveComplete = resolve;
          }) as ReturnType<typeof httpClient.request>;
        }
        return Promise.resolve(axiosResponse({}));
      });

    const store = createAppStore();
    renderRegister(store, {
      pathname: '/register',
      state: { fromBlockedDraft: true },
    });

    await user.type(screen.getByLabelText('Электронная почта'), 'guest@example.com');
    await user.type(screen.getByLabelText('Пароль'), 'strongpass1');
    await user.type(screen.getByLabelText('Повторите пароль'), 'strongpass1');
    await user.click(screen.getByRole('checkbox', { name: /условия сервиса/i }));
    await user.click(screen.getByRole('checkbox', { name: /персональных данных/i }));
    await user.click(screen.getByRole('button', { name: 'Создать аккаунт' }));

    const pendingButton = await screen.findByRole('button', {
      name: 'Создаём аккаунт…',
    });
    expect(pendingButton).toBeDisabled();
    expect(screen.queryByText('FEED_HOME')).toBeNull();

    await user.click(pendingButton);
    const completeCalls = requestSpy.mock.calls.filter(
      ([config]) => config.url === '/api/onboarding/complete',
    );
    expect(completeCalls).toHaveLength(1);

    resolveComplete(
      axiosResponse(
        {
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
        },
        202,
      ),
    );
    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
  });

  it('upgrades active Live Guest in place via POST /api/auth/guest/upgrade preserving initial run with zero duplicate complete calls', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/auth/guest/upgrade') {
          return Promise.resolve(
            axiosResponse({
              token: 'upgraded-jwt',
              token_type: 'bearer',
              user_id: 42,
              email: 'upgraded@example.com',
              is_guest: false,
            }),
          );
        }
        return Promise.resolve(axiosResponse({}));
      });

    const store = createAppStore();
    store.dispatch({
      type: completeGuestOnboardingThunk.fulfilled.type,
      payload: {
        session: { userId: 42, email: null, isGuest: true },
        initialRun: {
          status: 'running',
          is_active: true,
          generation: 1,
          sources_total: 2,
          sources_processed: 1,
          sources_failed: 0,
          items_collected: 4,
          items_analyzed: 2,
          items_reused: 0,
          reason_code: null,
          message: 'Собираем публикации.',
          can_retry: false,
          manual_retries_used: 0,
          manual_retries_remaining: 2,
          queued_at: null,
          started_at: null,
          completed_at: null,
          updated_at: null,
        },
      },
    });

    renderRegister(store);
    expect(screen.queryByText('Шаг 1 из 3')).toBeNull();

    await user.type(
      screen.getByLabelText('Электронная почта'),
      'upgraded@example.com',
    );
    await user.type(screen.getByLabelText('Пароль'), 'strongpass1');
    await user.type(screen.getByLabelText('Повторите пароль'), 'strongpass1');
    await user.click(screen.getByRole('checkbox', { name: /условия сервиса/i }));
    await user.click(
      screen.getByRole('checkbox', { name: /персональных данных/i }),
    );
    await user.click(screen.getByRole('button', { name: 'Создать аккаунт' }));

    expect(await screen.findByText('FEED_HOME')).toBeInTheDocument();
    expect(store.getState().auth.mode).toBe('authenticated');
    expect(store.getState().auth.session).toEqual({
      userId: 42,
      email: 'upgraded@example.com',
      isGuest: false,
      guestUnrestrictedMode: false,
    });
    expect(store.getState().onboarding.run?.status).toBe('running');
    expect(store.getState().ui.toast?.message).toBe(
      'Аккаунт создан, ваши данные сохранены',
    );
    expect(requestSpy).not.toHaveBeenCalledWith(
      expect.objectContaining({ url: '/api/onboarding/complete' }),
    );
  });

  it('registers from Demo Mode cleanly with zero demo sources migrated', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.demoMode = true;
    guest.sources = [
      {
        id: -1,
        type: 'telegram',
        url: 'https://t.me/demo_source',
        name: '@demo_source',
        enabled: true,
        status: 'active',
        createdAt: '2026-12-20T00:00:00Z',
      },
    ];
    saveGuestState(guest);

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          id: 9,
          email: 'demo-user@example.com',
          created_at: '2026-12-21T00:00:00Z',
        }),
      )
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok',
          token_type: 'bearer',
          user_id: 9,
          email: 'demo-user@example.com',
          is_guest: false,
        }),
      );

    const store = createAppStore();
    store.dispatch(enterDemoMode());
    renderRegister(store);

    expect(screen.getByText('Шаг 1 из 3')).toBeInTheDocument();
    await user.type(
      screen.getByLabelText('Электронная почта'),
      'demo-user@example.com',
    );
    await user.type(screen.getByLabelText('Пароль'), 'strongpass1');
    await user.type(screen.getByLabelText('Повторите пароль'), 'strongpass1');
    await user.click(screen.getByRole('checkbox', { name: /условия сервиса/i }));
    await user.click(
      screen.getByRole('checkbox', { name: /персональных данных/i }),
    );
    await user.click(screen.getByRole('button', { name: 'Продолжить' }));

    expect(await screen.findByText('ONBOARDING_SOURCES')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenCalledTimes(2);
    expect(localStorage.getItem('upivo_guest_v1')).toBeNull();
  });
});
