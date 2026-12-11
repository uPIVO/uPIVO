import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAppStore } from '../../../store';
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
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Invalid credentials' }), {
        status: 401,
        headers: { 'Content-Type': 'application/json' },
      }),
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
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'email'],
              msg: 'Value error, email is not valid',
            },
          ],
        }),
        {
          status: 422,
          headers: { 'Content-Type': 'application/json' },
        },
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
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({ detail: 'Authentication is not configured' }),
        {
          status: 503,
          headers: { 'Content-Type': 'application/json' },
        },
      ),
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
});
