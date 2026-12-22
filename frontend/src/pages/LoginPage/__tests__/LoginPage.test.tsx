import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '../../../api/client';
import { createAppStore } from '../../../store';
import { axiosHttpError, axiosResponse } from '../../../test/httpMock';
import { LoginPage } from '../LoginPage';

function renderLoginPage() {
  const store = createAppStore();
  render(
    <Provider store={store}>
      <MemoryRouter initialEntries={['/login']}>
        <LoginPage />
      </MemoryRouter>
    </Provider>,
  );
  return store;
}

describe('LoginPage', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('validates empty fields, invalid email format, and toggles password visibility', async () => {
    const user = userEvent.setup();
    renderLoginPage();

    await user.click(screen.getByRole('button', { name: 'Войти' }));
    const alerts = screen.getAllByRole('alert');
    expect(alerts).toHaveLength(2);
    expect(alerts[0]).toHaveTextContent('Введите электронную почту');
    expect(alerts[1]).toHaveTextContent('Введите пароль');

    const emailInput = screen.getByLabelText('Электронная почта');
    const passwordInput = screen.getByLabelText('Пароль');
    await user.type(emailInput, 'not-an-email');
    await user.type(passwordInput, 'secret');
    await user.click(screen.getByRole('button', { name: 'Войти' }));

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Введите корректный адрес электронной почты',
    );

    expect(passwordInput).toHaveAttribute('type', 'password');
    await user.click(screen.getByRole('button', { name: 'Показать пароль' }));
    expect(passwordInput).toHaveAttribute('type', 'text');
  });

  it('shows Russian error on 401 without clearing entered email', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError({ detail: 'Invalid credentials' }, 401),
    );

    renderLoginPage();

    const emailInput = screen.getByLabelText('Электронная почта');
    await user.type(emailInput, 'test@example.com');
    await user.type(screen.getByLabelText('Пароль'), 'wrongpass');
    await user.click(screen.getByRole('button', { name: 'Войти' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Неверная почта или пароль',
    );
    expect(emailInput).toHaveValue('test@example.com');
  });

  it('maps Pydantic 422 email error to Russian message under email field', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError(
        {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'email'],
              msg: 'Value error, email is not valid',
            },
          ],
        },
        422,
      ),
    );

    renderLoginPage();

    await user.type(
      screen.getByLabelText('Электронная почта'),
      'test@example.com',
    );
    await user.type(screen.getByLabelText('Пароль'), 'secret');
    await user.click(screen.getByRole('button', { name: 'Войти' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(
      'Введите корректный адрес электронной почты',
    );
    expect(screen.getByLabelText('Электронная почта')).toHaveAttribute(
      'aria-invalid',
      'true',
    );
  });

  it('maps 503 Authentication is not configured to Russian banner', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError({ detail: 'Authentication is not configured' }, 503),
    );

    renderLoginPage();

    await user.type(
      screen.getByLabelText('Электронная почта'),
      'test@example.com',
    );
    await user.type(screen.getByLabelText('Пароль'), 'secret');
    await user.click(screen.getByRole('button', { name: 'Войти' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Сервис авторизации временно недоступен. Попробуйте позже.',
    );
  });

  it('signs in into in-memory session without writing tokens to localStorage or sessionStorage', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse({
        token: 'jwt-should-not-be-stored',
        token_type: 'bearer',
        user_id: 7,
        email: 'test@example.com',
      }),
    );

    const store = renderLoginPage();

    await user.type(
      screen.getByLabelText('Электронная почта'),
      'test@example.com',
    );
    await user.type(screen.getByLabelText('Пароль'), 'secret');
    await user.click(screen.getByRole('button', { name: 'Войти' }));

    await vi.waitFor(() => {
      expect(store.getState().auth.session).toEqual({
        userId: 7,
        email: 'test@example.com',
        isGuest: false,
        guestUnrestrictedMode: false,
      });
    });
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it('omits deferred OAuth and password recovery elements and discards guest draft on login', async () => {
    const user = userEvent.setup();
    localStorage.setItem(
      'upivo_guest_v1',
      JSON.stringify({
        onboarded: true,
        sources: [
          {
            id: -1,
            type: 'telegram',
            url: 'https://t.me/demo_channel',
            name: '@demo_channel',
            enabled: true,
            status: 'active',
            createdAt: '2026-12-20T00:00:00Z',
          },
        ],
        interests: [{ id: -1, text: 'Базы данных' }],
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

    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse({
        token: 'jwt',
        token_type: 'bearer',
        user_id: 7,
        email: 'test@example.com',
      }),
    );

    renderLoginPage();

    expect(screen.queryByRole('button', { name: /Яндекс/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /VK/i })).toBeNull();
    expect(screen.queryByText(/Забыли пароль/i)).toBeNull();
    expect(screen.getByRole('link', { name: 'Создать аккаунт' })).toHaveAttribute(
      'href',
      '/register',
    );

    await user.type(
      screen.getByLabelText('Электронная почта'),
      'test@example.com',
    );
    await user.type(screen.getByLabelText('Пароль'), 'secret123');
    await user.click(screen.getByRole('button', { name: 'Войти' }));

    await vi.waitFor(() => {
      expect(localStorage.getItem('upivo_guest_v1')).toBeNull();
    });
  });
});
