import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { loadGuestState } from '@/guest/guestStorage';
import { OnboardingInterestsPage } from '@/pages/OnboardingInterestsPage/OnboardingInterestsPage';
import { OnboardingSourcesPage } from '@/pages/OnboardingSourcesPage/OnboardingSourcesPage';
import { WelcomePage } from '@/pages/WelcomePage/WelcomePage';
import { createAppStore } from '@/store';

describe('Guest onboarding flow', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('completes Welcome -> Sources (guest) -> Interests (guest) -> /feed with zero backend requests', async () => {
    const user = userEvent.setup();
    const requestSpy = vi.spyOn(httpClient, 'request');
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
    expect(continueButton).toBeDisabled();
    expect(continueButton).toHaveAttribute('aria-disabled', 'true');

    const urlInput = screen.getByLabelText('Ссылка на источник');
    await user.type(urlInput, 'https://vc.ru/tech');
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Поддерживаются ссылки Telegram, Habr, Reddit и YouTube',
    );
    expect(continueButton).toBeDisabled();

    await user.clear(urlInput);
    await user.type(urlInput, 'https://t.me/pg_news');
    await user.click(screen.getByRole('button', { name: 'Добавить источник' }));
    expect(screen.getByText('Telegram · @pg_news')).toBeInTheDocument();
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

    const saved = loadGuestState();
    expect(saved.onboarded).toBe(true);
    expect(saved.sources).toHaveLength(1);
    expect(saved.interests).toHaveLength(1);
    expect(store.getState().auth.mode).toBe('guest');
    expect(requestSpy).not.toHaveBeenCalled();
  });
});
