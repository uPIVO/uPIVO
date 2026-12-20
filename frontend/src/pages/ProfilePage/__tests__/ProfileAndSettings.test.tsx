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
import { enterGuestMode, loginThunk } from '@/store/authSlice';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';

function createAuthedStore() {
  const store = createAppStore();
  store.dispatch({
    type: loginThunk.fulfilled.type,
    payload: { userId: 12, email: 'ivan.petrov@example.com' },
  });
  return store;
}

describe('Profile, Settings, ChangePassword, About & Documents', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('renders guest profile with local counts and zero tariff/quota blocks', () => {
    const guest = createDefaultGuestState();
    guest.onboarded = true;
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
    store.dispatch(enterGuestMode());

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/profile']}>
          <ProfilePage />
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('Профиль (гость)')).toBeInTheDocument();
    expect(screen.getByText('Сохраните свои настройки')).toBeInTheDocument();
    const sourcesRow = screen.getByRole('button', { name: /Источники/i });
    expect(within(sourcesRow).getByText('1')).toBeInTheDocument();
    const interestsRow = screen.getByRole('button', { name: /Интересы/i });
    expect(within(interestsRow).getByText('2')).toBeInTheDocument();
    expect(screen.queryByText(/Базовый/i)).toBeNull();
    expect(screen.queryByText(/Тариф/i)).toBeNull();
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
    store.dispatch(enterGuestMode());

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
