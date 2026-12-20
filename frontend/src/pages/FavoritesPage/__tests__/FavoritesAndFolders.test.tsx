import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Toast } from '@/components/Toast/Toast';
import {
  createDefaultGuestState,
  loadGuestState,
  saveGuestState,
} from '@/guest/guestStorage';
import { FavoritesPage } from '@/pages/FavoritesPage/FavoritesPage';
import { FolderDetailPage } from '@/pages/FolderDetailPage/FolderDetailPage';
import { createAppStore } from '@/store';
import { enterGuestMode } from '@/store/authSlice';

describe('Favorites and Folders flows', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('creates, renames, and deletes a folder while preserving items in Без папки', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.onboarded = true;
    guest.folders = [{ id: -1, name: 'Базы данных', description: 'PostgreSQL' }];
    guest.bookmarks = [
      {
        targetType: 'feed_item',
        targetId: 9003,
        folderId: -1,
        createdAt: new Date().toISOString(),
      },
      {
        targetType: 'digest',
        targetId: 8001,
        folderId: -1,
        createdAt: new Date().toISOString(),
      },
    ];
    saveGuestState(guest);

    const store = createAppStore();
    store.dispatch(enterGuestMode());

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/favorites?tab=folders']}>
          <Routes>
            <Route path="/favorites" element={<FavoritesPage />} />
            <Route
              path="/favorites/folders/:folderId"
              element={<FolderDetailPage />}
            />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Базы данных')).toBeInTheDocument();
    expect(screen.getByText('Без папки')).toBeInTheDocument();

    // Create a new folder
    await user.click(screen.getByRole('button', { name: 'Создать папку' }));
    await user.type(screen.getByLabelText('Название папки'), 'Фронтенд');
    await user.click(
      within(screen.getByRole('dialog')).getByRole('button', {
        name: 'Создать папку',
      }),
    );
    expect(await screen.findByText('Фронтенд')).toBeInTheDocument();

    // Rename existing folder
    await user.click(
      screen.getByRole('button', { name: 'Меню папки Базы данных' }),
    );
    await user.click(screen.getByRole('button', { name: 'Переименовать папку' }));
    const nameInput = screen.getByLabelText('Название папки');
    await user.clear(nameInput);
    await user.type(nameInput, 'БД и SQL');
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByText('БД и SQL')).toBeInTheDocument();

    // Delete folder keeping 2 materials in Без папки
    await user.click(
      screen.getByRole('button', { name: 'Меню папки БД и SQL' }),
    );
    await user.click(screen.getByRole('button', { name: /Удалить папку/i }));
    const dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText(/2 материала/)).toBeInTheDocument();
    await user.click(
      within(dialog).getByRole('button', { name: 'Удалить папку' }),
    );

    expect(screen.queryByText('БД и SQL')).toBeNull();
    const afterState = loadGuestState();
    expect(afterState.bookmarks).toHaveLength(2);
    expect(afterState.bookmarks.every((b) => b.folderId === null)).toBe(true);
  });

  it('filters FolderDetailPage strictly by Все/Статьи/Дайджесты without С заметкой and supports unbookmark Undo', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.onboarded = true;
    guest.bookmarks = [
      {
        targetType: 'feed_item',
        targetId: 9003,
        folderId: null,
        createdAt: new Date().toISOString(),
      },
      {
        targetType: 'digest',
        targetId: 8001,
        folderId: null,
        createdAt: new Date().toISOString(),
      },
    ];
    saveGuestState(guest);

    const store = createAppStore();
    store.dispatch(enterGuestMode());

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/favorites/folders/none']}>
          <Routes>
            <Route
              path="/favorites/folders/:folderId"
              element={<FolderDetailPage />}
            />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByRole('tab', { name: 'Все' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Статьи' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Дайджесты' })).toBeInTheDocument();
    expect(screen.queryByText(/С заметкой/i)).toBeNull();
    expect(screen.queryByText(/заметк/i)).toBeNull();

    expect(
      screen.getByText('PostgreSQL 18: асинхронный ввод-вывод на практике'),
    ).toBeInTheDocument();
    expect(screen.getByText('Вечерний дайджест')).toBeInTheDocument();

    await user.click(screen.getByRole('tab', { name: 'Статьи' }));
    expect(
      screen.getByText('PostgreSQL 18: асинхронный ввод-вывод на практике'),
    ).toBeInTheDocument();
    expect(screen.queryByText('Вечерний дайджест')).toBeNull();

    await user.click(screen.getByRole('tab', { name: 'Дайджесты' }));
    expect(screen.getByText('Вечерний дайджест')).toBeInTheDocument();
    expect(
      screen.queryByText('PostgreSQL 18: асинхронный ввод-вывод на практике'),
    ).toBeNull();

    // Unbookmark digest and undo
    await user.click(
      screen.getByRole('button', { name: 'Убрать из избранного' }),
    );
    expect(screen.queryByText('Вечерний дайджест')).toBeNull();
    expect(screen.getByText('Материал убран из избранного')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Отменить' }));
    expect(await screen.findByText('Вечерний дайджест')).toBeInTheDocument();
  });
});
