import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { createDefaultGuestState, loadFontSizePx, saveGuestState } from '@/guest/guestStorage';
import { AboutPage } from '@/pages/AboutPage/AboutPage';
import { AppSettingsPage } from '@/pages/AppSettingsPage/AppSettingsPage';
import { ChangePasswordPage } from '@/pages/ChangePasswordPage/ChangePasswordPage';
import { DocumentsPage } from '@/pages/DocumentsPage/DocumentsPage';
import { ProfilePage } from '@/pages/ProfilePage/ProfilePage';
import { createAppStore } from '@/store';
import {
  enterDemoMode,
  loginThunk,
  completeGuestOnboardingThunk,
} from '@/store/authSlice';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';

function createAuthedStore() {
  const store = createAppStore();
  store.dispatch({
    type: loginThunk.fulfilled.type,
    payload: { userId: 12, email: 'ivan.petrov@example.com', isGuest: false },
  });
  return store;
}

describe('Profile, Settings, ChangePassword, About & Documents', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('renders demo profile with local counts and zero tariff/quota blocks', () => {
    const guest = createDefaultGuestState();
    guest.demoMode = true;
    guest.sources = [
      {
        id: -1,
        type: 'habr',
        url: 'https://habr.com/ru/flows/develop/',
        name: 'Habr · develop',
        enabled: true,
        status: 'active',
        createdAt: '2026-12-20T00:00:00Z',
      },
    ];
    guest.interests = [
      { id: -1, text: 'Rust' },
      { id: -2, text: 'PostgreSQL' },
    ];
    saveGuestState(guest);

    const store = createAppStore();
    store.dispatch(enterDemoMode());

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/profile']}>
          <ProfilePage />
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('Профиль (демо)')).toBeInTheDocument();
    expect(screen.getByText('Демо-режим')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Настроить свои источники' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Выйти из демо-режима/i }),
    ).toBeInTheDocument();
    const sections = screen.getByRole('region', { name: 'Разделы' });
    const sourcesRow = within(sections).getByRole('button', {
      name: /Источники/i,
    });
    expect(within(sourcesRow).getByText('1')).toBeInTheDocument();
    const interestsRow = within(sections).getByRole('button', {
      name: /Интересы/i,
    });
    expect(within(interestsRow).getByText('2')).toBeInTheDocument();
    expect(screen.queryByText(/Базовый/i)).toBeNull();
    expect(screen.queryByText(/Тариф/i)).toBeNull();
  });

  it('renders live guest profile without password link and resets guest data via DELETE /api/auth/me', async () => {
    const user = userEvent.setup();
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/users/42/sources') {
          return Promise.resolve(
            axiosResponse([
              {
                id: 1,
                user_id: 42,
                source_id: 1,
                enabled: true,
                type: 'telegram',
                name: '@pg_news',
                canonical_url: 'https://t.me/pg_news',
                external_id: 'pg_news',
                created_at: '2026-12-21T00:00:00Z',
                status: 'active',
              },
            ]),
          );
        }
        if (config.url === '/api/users/42/interests') {
          return Promise.resolve(axiosResponse([]));
        }
        if (config.method === 'DELETE' && config.url === '/api/auth/me') {
          return Promise.resolve(axiosResponse(undefined, 204));
        }
        return Promise.resolve(axiosResponse([]));
      });

    const store = createAppStore();
    store.dispatch({
      type: completeGuestOnboardingThunk.fulfilled.type,
      payload: {
        session: { userId: 42, email: null, isGuest: true },
        initialRun: {
          status: 'completed',
          is_active: false,
          generation: 1,
          sources_total: 1,
          sources_processed: 1,
          sources_failed: 0,
          items_collected: 3,
          items_analyzed: 3,
          items_reused: 0,
          reason_code: null,
          message: null,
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

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/profile']}>
          <Routes>
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="/" element={<div>WELCOME_HOME</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('Профиль (гость)')).toBeInTheDocument();
    expect(screen.getByText('Сохраните свою ленту')).toBeInTheDocument();
    expect(screen.queryByText(/Сменить пароль/i)).toBeNull();
    expect(await screen.findByText('1 подключено')).toBeInTheDocument();

    await user.click(
      screen.getByRole('button', { name: /Выйти и сбросить гостевые данные/i }),
    );
    const dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText('Сбросить гостевые данные?')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Сбросить и выйти' }));

    expect(await screen.findByText('WELCOME_HOME')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({ method: 'DELETE', url: '/api/auth/me' }),
    );
    expect(store.getState().auth.session).toBeNull();
    expect(store.getState().ui.toast?.message).toBe('Гостевые данные сброшены');
  });

  it('renders authenticated profile without tariff badge and supports delete account confirmation', async () => {
    const user = userEvent.setup();
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'DELETE' && config.url === '/api/auth/me') {
        return Promise.resolve(axiosResponse(undefined, 204));
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/profile']}>
          <Routes>
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="/" element={<div>WELCOME_HOME</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('ivan.petrov@example.com')).toBeInTheDocument();
    expect(screen.getByText('IP')).toBeInTheDocument();
    expect(screen.queryByText(/Базовый/i)).toBeNull();
    expect(screen.queryByText(/Тариф/i)).toBeNull();

    await user.click(screen.getByRole('button', { name: /Удалить аккаунт/i }));
    const dialog = screen.getByRole('alertdialog');
    await user.click(within(dialog).getByRole('button', { name: 'Удалить аккаунт' }));

    expect(await screen.findByText('WELCOME_HOME')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({ method: 'DELETE', url: '/api/auth/me' }),
    );
    expect(store.getState().auth.session).toBeNull();
  });

  it('persists font size changes in AppSettingsPage and omits theme/push toggles', async () => {
    const user = userEvent.setup();
    const store = createAppStore();
    store.dispatch(enterDemoMode());

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/settings']}>
          <AppSettingsPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.queryByText(/Тёмная/i)).toBeNull();
    expect(screen.queryByText(/Push/i)).toBeNull();
    expect(screen.getByText(/Каждый день, 20:00/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Увеличить: Размер шрифта' }));
    expect(store.getState().ui.fontSizePx).toBe(17);
    expect(loadFontSizePx()).toBe(17);
    expect(document.documentElement.style.getPropertyValue('--reading-font-size')).toBe(
      '17px',
    );
  });

  it('validates ChangePasswordPage, handles 400 error, and submits successfully', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request')
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Неверный текущий пароль' }, 400))
      .mockResolvedValueOnce(axiosResponse({ ok: true }));

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/settings/password']}>
          <Routes>
            <Route path="/settings/password" element={<ChangePasswordPage />} />
            <Route path="/profile" element={<div>PROFILE_HOME</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    await user.type(screen.getByLabelText('Текущий пароль'), 'oldpass12');
    await user.type(screen.getByLabelText('Новый пароль'), 'newpass123');
    await user.type(screen.getByLabelText('Повторите новый пароль'), 'newpass123');
    await user.click(screen.getByRole('button', { name: 'Обновить пароль' }));

    expect(await screen.findByText('Неверный текущий пароль')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Обновить пароль' }));
    expect(await screen.findByText('PROFILE_HOME')).toBeInTheDocument();
    expect(store.getState().ui.toast?.message).toBe('Пароль обновлён');
  });

  it('renders AboutPage and switches DocumentsPage tab via query string', async () => {
    const user = userEvent.setup();
    render(
      <Provider store={createAppStore()}>
        <MemoryRouter initialEntries={['/about']}>
          <Routes>
            <Route path="/about" element={<AboutPage />} />
            <Route path="/documents" element={<DocumentsPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('Версия 1.4.0')).toBeInTheDocument();
    expect(screen.getByText(/Агрегатор новостей и дайджестов/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Написать в поддержку/i })).toHaveAttribute(
      'href',
      'mailto:support@upivo.ru',
    );

    await user.click(screen.getByRole('button', { name: /Правовые документы/i }));
    expect(await screen.findByText('Политика конфиденциальности')).toBeInTheDocument();

    await user.click(screen.getByRole('tab', { name: 'Условия' }));
    expect(await screen.findByText('Условия использования сервиса')).toBeInTheDocument();
  });
});
