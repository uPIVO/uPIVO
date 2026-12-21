import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { saveGuestState, createDefaultGuestState } from '@/guest/guestStorage';
import { createAppStore } from '@/store';
import { enterGuestMode } from '@/store/authSlice';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';
import { RegisterPage } from '../RegisterPage';

function renderRegister(store = createAppStore()) {
  render(
    <Provider store={store}>
      <MemoryRouter initialEntries={['/register']}>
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
  });

  it('skips step subtitle, migrates guest data, and lands straight on /feed from completed guest mode', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.onboarded = true;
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
      return Promise.resolve(axiosResponse({}));
    });

    const store = createAppStore();
    store.dispatch(enterGuestMode());
    renderRegister(store);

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
  });

  it('shows honest warning toast when guest migration partially fails', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.onboarded = true;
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

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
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
    store.dispatch(enterGuestMode());
    renderRegister(store);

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
  });
});
