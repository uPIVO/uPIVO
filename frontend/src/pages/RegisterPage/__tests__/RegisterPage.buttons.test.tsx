import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { OnboardingSourcesPage } from '@/pages/OnboardingSourcesPage/OnboardingSourcesPage';
import { createAppStore } from '@/store';
import { axiosResponse } from '@/test/httpMock';
import { RegisterPage } from '../RegisterPage';

describe('3-tier button hierarchy & clickable aria-disabled states', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('RegisterPage renders submit button visually inactive until ready, shows validation error & focuses first invalid field on click, and turns orange when ready', async () => {
    const user = userEvent.setup();
    const store = createAppStore();

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/register']}>
          <Routes>
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/onboarding/sources" element={<div>SOURCES_STEP</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    const submitButton = screen.getByRole('button', { name: 'Продолжить' });
    expect(submitButton).toHaveAttribute('aria-disabled', 'true');
    expect(submitButton).not.toBeDisabled();
    expect(submitButton.className).toContain('bg-surface-muted');
    expect(submitButton.className).toContain('text-text-muted');
    expect(submitButton.className).not.toContain('bg-action-primary');

    // Клик по визуально неактивной кнопке показывает ошибки и фокусирует первое поле
    await user.click(submitButton);
    expect(screen.getByText('Введите электронную почту')).toBeInTheDocument();
    expect(screen.getByLabelText('Электронная почта')).toHaveFocus();
    expect(screen.queryByText('SOURCES_STEP')).toBeNull();

    // Заполняем поля, но без чекбоксов — кнопка всё ещё неактивна
    await user.type(screen.getByLabelText('Электронная почта'), 'user@example.com');
    await user.type(screen.getByLabelText('Пароль'), 'StrongPass123');
    await user.type(screen.getByLabelText('Повторите пароль'), 'StrongPass123');
    expect(submitButton).toHaveAttribute('aria-disabled', 'true');
    expect(submitButton.className).not.toContain('bg-action-primary');

    await user.click(submitButton);
    expect(
      screen.getByText('Необходимо принять условия сервиса'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Необходимо дать согласие на обработку персональных данных'),
    ).toBeInTheDocument();

    // Отмечаем оба согласия — кнопка переключается в активный Tier 1 (оранжевый)
    await user.click(screen.getByRole('checkbox', { name: /условия сервиса/i }));
    await user.click(screen.getByRole('checkbox', { name: /персональных данных/i }));

    expect(submitButton).toHaveAttribute('aria-disabled', 'false');
    expect(submitButton.className).toContain('bg-action-primary');
    expect(submitButton.className).toContain('text-text-on-action');
  });

  it('OnboardingSourcesPage uses 3-tier hierarchy and clickable aria-disabled "Продолжить" with inline error', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'POST' && config.url === '/api/sources/preview') {
        return Promise.resolve(
          axiosResponse({
            platform: 'telegram',
            canonical_url: 'https://t.me/dev_news',
            external_id: 'dev_news',
            name: '@dev_news',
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
            <Route
              path="/onboarding/interests"
              element={<div>INTERESTS_STEP</div>}
            />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    // Tier 2 Secondary Accent — кнопка ручного добавления источника
    const manualAddButton = screen.getByRole('button', {
      name: 'Есть прямая ссылка? Добавить вручную',
    });
    expect(manualAddButton.className).toContain('bg-action-primary-soft');
    expect(manualAddButton.className).toContain('text-action-primary');
    expect(manualAddButton.className).toContain('border-action-primary-border');

    // Tier 3 Neutral — «Открыть демо без настройки»
    const demoButton = screen.getByRole('button', {
      name: 'Открыть демо без настройки',
    });
    expect(demoButton.className).toContain('bg-surface-subtle');

    // Tier 1 Primary (aria-disabled при 0 источниках) — «Продолжить»
    const continueButton = screen.getByRole('button', { name: 'Продолжить' });
    expect(continueButton).toHaveAttribute('aria-disabled', 'true');
    expect(continueButton).not.toBeDisabled();
    expect(continueButton.className).toContain('bg-surface-muted');
    expect(continueButton.className).not.toContain('bg-action-primary');

    // Клик по неактивной «Продолжить» показывает понятное сообщение и переводит фокус на выбор платформы
    await user.click(continueButton);
    expect(
      screen.getByText('Добавьте хотя бы один источник, чтобы продолжить'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Telegram/ }),
    ).toHaveFocus();
    expect(screen.queryByText('INTERESTS_STEP')).toBeNull();

    // После добавления источника через AddSourceSheet кнопка становится активной оранжевой
    await user.click(manualAddButton);
    await user.type(
      screen.getByLabelText('Ссылка на канал или блог'),
      'https://t.me/dev_news',
    );
    await user.click(screen.getByRole('button', { name: 'Проверить ссылку' }));
    expect(await screen.findByText('https://t.me/dev_news')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));

    expect(await screen.findByText('Telegram · @dev_news')).toBeInTheDocument();
    expect(continueButton).toHaveAttribute('aria-disabled', 'false');
    expect(continueButton.className).toContain('bg-action-primary');
    expect(continueButton.className).toContain('text-text-on-action');
    expect(
      screen.queryByText('Добавьте хотя бы один источник, чтобы продолжить'),
    ).toBeNull();

    await user.click(continueButton);
    expect(await screen.findByText('INTERESTS_STEP')).toBeInTheDocument();
  });
});
