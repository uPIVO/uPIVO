import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { Toast } from '@/components/Toast/Toast';
import {
  createDefaultGuestState,
  loadGuestState,
  saveGuestState,
} from '@/guest/guestStorage';
import { CreateDigestPage } from '@/pages/CreateDigestPage/CreateDigestPage';
import { DigestDetailPage } from '@/pages/DigestDetailPage/DigestDetailPage';
import { DigestsPage } from '@/pages/DigestsPage/DigestsPage';
import { createAppStore } from '@/store';
import { enterDemoMode, loginThunk } from '@/store/authSlice';
import { axiosResponse } from '@/test/httpMock';
import type { DigestDetailResponse } from '@/types/api';

function createAuthedStore() {
  const store = createAppStore();
  store.dispatch({
    type: loginThunk.fulfilled.type,
    payload: { userId: 7, email: 'user@example.com' },
  });
  return store;
}

const SAMPLE_DIGEST: DigestDetailResponse = {
  id: 42,
  user_id: 7,
  type: 'topic',
  title: 'Дайджест по теме: PostgreSQL',
  display_title: 'PostgreSQL за день',
  topic: 'PostgreSQL',
  summary_text: 'Главное про индексы и асинхронный ввод-вывод.',
  reading_time_minutes: 3,
  main_story: {
    order: 0,
    title: 'PostgreSQL 18 ускоряет сканирования',
    body: 'Замеры показали ощутимый прирост на NVMe.',
    sources: [{ name: 'Habr', url: 'https://habr.com/ru/articles/1/' }],
    item_id: 101,
  },
  other_stories: [],
  period_start: new Date(Date.now() - 86_400_000).toISOString(),
  period_end: new Date().toISOString(),
  items_count: 2,
  is_favorite: false,
  folder_id: null,
  created_at: new Date().toISOString(),
  items: [
    {
      id: 101,
      title: 'PostgreSQL 18 на практике',
      summary: 'Разбор настроек.',
      published_at: new Date().toISOString(),
      source: { id: 1, name: 'Habr', type: 'habr' },
      original_url: 'https://habr.com/ru/articles/1/',
      is_cluster: false,
      cluster_id: null,
      items_count: 1,
      related_sources: [],
      preview_image: null,
    },
  ],
};

describe('Digests flows', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('renders guest digests sandbox with 2 demo digests and no backend requests', async () => {
    const requestSpy = vi.spyOn(httpClient, 'request');
    const store = createAppStore();
    store.dispatch(enterDemoMode());

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/digests']}>
          <Routes>
            <Route path="/digests" element={<DigestsPage />} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Вечерний дайджест')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Разработка и архитектура' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Гостевой режим')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: /Вечерний выпуск настроен на/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Собрать дайджест сейчас' }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('group', { name: 'Тип дайджеста' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Обычные дайджесты хранятся 3 дня/),
    ).not.toBeInTheDocument();
    expect(screen.getAllByText(/Удалится через \d+ дн\./).length).toBeGreaterThan(0);
    expect(requestSpy).not.toHaveBeenCalled();
  });

  it('validates empty topic on CreateDigestPage and renders zero tariff banners', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.url === '/api/users/7/sources') {
        return Promise.resolve(axiosResponse([]));
      }
      if (config.url?.startsWith('/api/digests/settings')) {
        return Promise.resolve(
          axiosResponse({
            user_id: 7,
            period_hours: 24,
            max_items: 15,
            default_type: 'general',
            schedule_time: '20:00',
            source_ids: null,
            updated_at: null,
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/digests/create']}>
          <Routes>
            <Route path="/digests/create" element={<CreateDigestPage />} />
            <Route path="/digests/generating" element={<div>GENERATING</div>} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    await user.click(screen.getByRole('tab', { name: 'По теме' }));
    await user.click(
      screen.getByRole('button', { name: 'Собрать тематический дайджест' }),
    );

    expect(screen.getByText('Введите тему дайджеста')).toBeInTheDocument();
    expect(screen.queryByText(/Тариф/i)).toBeNull();
    expect(screen.queryByText(/12\/15/)).toBeNull();

    await user.type(screen.getByLabelText('Тема дайджеста'), 'PostgreSQL');
    await user.click(
      screen.getByRole('button', { name: 'Собрать тематический дайджест' }),
    );

    expect(await screen.findByText('GENERATING')).toBeInTheDocument();
  });

  it('opens ShareExportSheet without Telegram-bot and deletes digest via confirm dialog', async () => {
    const user = userEvent.setup();
    const requestSpy = vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (
        config.method === 'GET' &&
        config.url?.startsWith('/api/digests/42')
      ) {
        return Promise.resolve(axiosResponse(SAMPLE_DIGEST));
      }
      if (config.method === 'GET' && config.url === '/api/users/7/topics') {
        return Promise.resolve(axiosResponse([]));
      }
      if (
        config.method === 'DELETE' &&
        config.url?.startsWith('/api/digests/42')
      ) {
        return Promise.resolve(axiosResponse(undefined, 204));
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/digests/42']}>
          <Routes>
            <Route path="/digests/:id" element={<DigestDetailPage />} />
            <Route path="/digests" element={<div>DIGESTS_HUB</div>} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('PostgreSQL за день')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Поделиться' }));
    expect(
      screen.getByRole('button', { name: /Экспортировать в Markdown/i }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Telegram-бот/i)).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Закрыть' }));

    await user.click(screen.getByRole('button', { name: 'Меню дайджеста' }));
    await user.click(screen.getByRole('button', { name: /Удалить/i }));

    const dialog = screen.getByRole('alertdialog');
    await user.click(within(dialog).getByRole('button', { name: 'Удалить' }));

    expect(await screen.findByText('DIGESTS_HUB')).toBeInTheDocument();
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'DELETE',
        url: '/api/digests/42?user_id=7',
      }),
    );
  });

  it('derives schedule edition label from schedule_time (morning, daytime, invalid)', async () => {
    const renderWithSchedule = (scheduleTime: string) => {
      vi.spyOn(httpClient, 'request').mockImplementation((config) => {
        if (config.url?.startsWith('/api/digests/settings')) {
          return Promise.resolve(
            axiosResponse({
              user_id: 7,
              period_hours: 24,
              max_items: 15,
              default_type: 'general',
              schedule_time: scheduleTime,
              source_ids: null,
              updated_at: null,
            }),
          );
        }
        return Promise.resolve(axiosResponse([]));
      });

      const store = createAuthedStore();
      return render(
        <Provider store={store}>
          <MemoryRouter initialEntries={['/digests']}>
            <Routes>
              <Route path="/digests" element={<DigestsPage />} />
            </Routes>
          </MemoryRouter>
        </Provider>,
      );
    };

    const morning = renderWithSchedule('08:30');
    expect(
      await screen.findByRole('heading', {
        name: 'Утренний выпуск настроен на 08:30',
      }),
    ).toBeInTheDocument();
    expect(screen.getByText('Сегодня, 08:30')).toBeInTheDocument();
    morning.unmount();

    const daytime = renderWithSchedule('14:00');
    expect(
      await screen.findByRole('heading', {
        name: 'Дневной выпуск настроен на 14:00',
      }),
    ).toBeInTheDocument();
    expect(screen.getByText('Сегодня, 14:00')).toBeInTheDocument();
    daytime.unmount();

    const invalid = renderWithSchedule('скоро');
    expect(
      await screen.findByRole('heading', {
        name: 'Выпуск настроен на скоро',
      }),
    ).toBeInTheDocument();
    expect(screen.getByText('По расписанию, скоро')).toBeInTheDocument();
    invalid.unmount();
  });

  it('carries over selected period from DigestsPage to CreateDigestPage', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.url === '/api/users/7/sources') {
        return Promise.resolve(axiosResponse([]));
      }
      if (config.url?.startsWith('/api/digests/settings')) {
        return Promise.resolve(
          axiosResponse({
            user_id: 7,
            period_hours: 24,
            max_items: 15,
            default_type: 'general',
            schedule_time: '20:00',
            source_ids: null,
            updated_at: null,
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const weekStore = createAuthedStore();
    const weekView = render(
      <Provider store={weekStore}>
        <MemoryRouter initialEntries={['/digests']}>
          <Routes>
            <Route path="/digests" element={<DigestsPage />} />
            <Route path="/digests/create" element={<CreateDigestPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    await user.click(screen.getByRole('tab', { name: 'За неделю' }));
    await user.click(
      screen.getByRole('button', { name: 'Собрать дайджест сейчас' }),
    );

    expect(
      await screen.findByRole('tab', { name: 'За неделю' }),
    ).toHaveAttribute('aria-selected', 'true');
    weekView.unmount();

    const todayStore = createAuthedStore();
    const todayView = render(
      <Provider store={todayStore}>
        <MemoryRouter initialEntries={['/digests']}>
          <Routes>
            <Route path="/digests" element={<DigestsPage />} />
            <Route path="/digests/create" element={<CreateDigestPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    await user.click(
      screen.getByRole('button', { name: 'Собрать дайджест сейчас' }),
    );

    expect(await screen.findByRole('tab', { name: 'Сегодня' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    todayView.unmount();
  });

  it('moves and removes a favorite digest via FolderPickerSheet with Undo in demo mode on DigestsPage', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.demoMode = true;
    guest.folders = [
      { id: -1, name: 'Папка 1', description: null },
      { id: -2, name: 'Папка 2', description: null },
    ];
    guest.bookmarks = [
      {
        targetType: 'digest',
        targetId: 8001,
        folderId: -1,
        createdAt: new Date().toISOString(),
      },
    ];
    saveGuestState(guest);

    const store = createAppStore();
    store.dispatch(enterDemoMode());

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/digests']}>
          <Routes>
            <Route path="/digests" element={<DigestsPage />} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Вечерний дайджест')).toBeInTheDocument();

    // Tap active bookmark -> opens FolderPickerSheet with Папка 1 preselected
    await user.click(
      screen.getByRole('button', {
        name: 'Изменить папку или убрать из избранного',
      }),
    );
    const sheet = screen.getByRole('dialog');
    expect(
      within(sheet).getByRole('button', { name: /Папка 1/i }),
    ).toHaveAttribute('aria-pressed', 'true');

    // Move to Папка 2
    await user.click(within(sheet).getByRole('button', { name: /Папка 2/i }));
    await user.click(within(sheet).getByRole('button', { name: 'Сохранить' }));

    expect(screen.getByText('Перенесено в «Папка 2»')).toBeInTheDocument();
    expect(loadGuestState().bookmarks[0]?.folderId).toBe(-2);

    // Undo returns to Папка 1
    await user.click(screen.getByRole('button', { name: 'Отменить' }));
    expect(loadGuestState().bookmarks[0]?.folderId).toBe(-1);

    // Reopen and remove from favorites
    await user.click(
      screen.getByRole('button', {
        name: 'Изменить папку или убрать из избранного',
      }),
    );
    const sheet2 = screen.getByRole('dialog');
    await user.click(
      within(sheet2).getByRole('button', { name: 'Убрать из избранного' }),
    );

    expect(screen.getByText('Материал убран из избранного')).toBeInTheDocument();
    expect(loadGuestState().bookmarks).toHaveLength(0);

    // Undo restores digest in Папка 1
    await user.click(screen.getByRole('button', { name: 'Отменить' }));
    expect(loadGuestState().bookmarks).toHaveLength(1);
    expect(loadGuestState().bookmarks[0]?.folderId).toBe(-1);
  });

  it('opens FolderPickerSheet for active digest on direct DigestDetailPage visit, moves folder, updates favoriteItems, and removes via sheet', async () => {
    const user = userEvent.setup();
    const favoriteDigest: DigestDetailResponse = {
      ...SAMPLE_DIGEST,
      is_favorite: true,
      folder_id: 10,
    };

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (
          config.method === 'GET' &&
          config.url?.startsWith('/api/digests/42')
        ) {
          return Promise.resolve(axiosResponse(favoriteDigest));
        }
        if (config.method === 'GET' && config.url === '/api/users/7/topics') {
          return Promise.resolve(
            axiosResponse([
              {
                id: 10,
                user_id: 7,
                name: 'Базы',
                description: null,
                parent_id: null,
                feed_item_ids: [],
                created_at: '2026-12-01T10:00:00Z',
                updated_at: null,
              },
              {
                id: 20,
                user_id: 7,
                name: 'Архитектура',
                description: null,
                parent_id: null,
                feed_item_ids: [],
                created_at: '2026-12-01T10:00:00Z',
                updated_at: null,
              },
            ]),
          );
        }
        if (
          config.method === 'PATCH' &&
          config.url?.startsWith('/api/digests/42/favorite')
        ) {
          const body = config.data as {
            is_favorite: boolean;
            folder_id: number | null;
          };
          return Promise.resolve(
            axiosResponse({
              id: 42,
              is_favorite: body.is_favorite,
              folder_id: body.folder_id,
            }),
          );
        }
        return Promise.resolve(axiosResponse([]));
      });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/digests/42']}>
          <Routes>
            <Route path="/digests/:id" element={<DigestDetailPage />} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('PostgreSQL за день')).toBeInTheDocument();

    // Tap "В избранном" -> opens FolderPickerSheet in edit mode
    await user.click(screen.getByRole('button', { name: 'В избранном' }));
    const sheet = screen.getByRole('dialog');
    expect(
      within(sheet).getByRole('button', { name: /Базы/i }),
    ).toHaveAttribute('aria-pressed', 'true');

    // Move to "Архитектура"
    await user.click(within(sheet).getByRole('button', { name: /Архитектура/i }));
    await user.click(within(sheet).getByRole('button', { name: 'Сохранить' }));

    expect(
      await screen.findByText('Перенесено в «Архитектура»'),
    ).toBeInTheDocument();
    expect(store.getState().digests.activeDigest?.folder_id).toBe(20);
    // Even on direct DigestDetailPage visit (state.items is empty), favoriteItems gets populated
    expect(store.getState().digests.favoriteItems).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ id: 42, is_favorite: true, folder_id: 20 }),
      ]),
    );

    // Reopen and remove from favorites
    await user.click(screen.getByRole('button', { name: 'В избранном' }));
    const sheet2 = screen.getByRole('dialog');
    await user.click(
      within(sheet2).getByRole('button', { name: 'Убрать из избранного' }),
    );

    expect(
      await screen.findByText('Материал убран из избранного'),
    ).toBeInTheDocument();
    expect(store.getState().digests.activeDigest?.is_favorite).toBe(false);
    expect(store.getState().digests.favoriteItems).toHaveLength(0);
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'PATCH',
        url: '/api/digests/42/favorite?user_id=7',
        data: { is_favorite: false, folder_id: null },
      }),
    );
  });

  it('rolls back optimistic restore and shows error toast when digest remove Undo fails on DigestDetailPage', async () => {
    const user = userEvent.setup();
    const favoriteDigest: DigestDetailResponse = {
      ...SAMPLE_DIGEST,
      is_favorite: true,
      folder_id: 10,
    };

    let patchCalls = 0;
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (
        config.method === 'GET' &&
        config.url?.startsWith('/api/digests/42')
      ) {
        return Promise.resolve(axiosResponse(favoriteDigest));
      }
      if (config.method === 'GET' && config.url === '/api/users/7/topics') {
        return Promise.resolve(axiosResponse([]));
      }
      if (
        config.method === 'PATCH' &&
        config.url?.startsWith('/api/digests/42/favorite')
      ) {
        patchCalls += 1;
        if (patchCalls === 1) {
          return Promise.resolve(
            axiosResponse({ id: 42, is_favorite: false, folder_id: null }),
          );
        }
        return Promise.reject(new Error('network error'));
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/digests/42']}>
          <Routes>
            <Route path="/digests/:id" element={<DigestDetailPage />} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('PostgreSQL за день')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'В избранном' }));
    const sheet = screen.getByRole('dialog');
    await user.click(
      within(sheet).getByRole('button', { name: 'Убрать из избранного' }),
    );

    expect(
      await screen.findByText('Материал убран из избранного'),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Отменить' }));

    expect(
      await screen.findByText('Не удалось восстановить дайджест в избранном'),
    ).toBeInTheDocument();
    expect(store.getState().digests.activeDigest?.is_favorite).toBe(false);
    expect(store.getState().digests.activeDigest?.folder_id).toBeNull();
    expect(store.getState().digests.favoriteItems).toHaveLength(0);
  });

  it('creates a new folder directly from FolderPickerSheet when saving a digest in demo mode on DigestsPage', async () => {
    const user = userEvent.setup();
    const guest = createDefaultGuestState();
    guest.demoMode = true;
    guest.folders = [{ id: -1, name: 'Папка 1', description: null }];
    saveGuestState(guest);

    const store = createAppStore();
    store.dispatch(enterDemoMode());

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/digests']}>
          <Routes>
            <Route path="/digests" element={<DigestsPage />} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Вечерний дайджест')).toBeInTheDocument();

    const saveButtons = screen.getAllByRole('button', {
      name: 'Сохранить в избранное',
    });
    await user.click(saveButtons[0]!);

    const picker = screen.getByRole('dialog');
    await user.click(
      within(picker).getByRole('button', { name: 'Новая папка' }),
    );

    const createSheet = screen.getByRole('dialog');
    await user.type(
      within(createSheet).getByLabelText('Название папки'),
      'Дайджесты недели',
    );
    await user.click(
      within(createSheet).getByRole('button', { name: 'Создать папку' }),
    );

    expect(
      await screen.findByText('Сохранено в «Дайджесты недели»'),
    ).toBeInTheDocument();
    const after = loadGuestState();
    const createdFolder = after.folders.find(
      (f) => f.name === 'Дайджесты недели',
    );
    expect(createdFolder).toBeDefined();
    expect(
      after.bookmarks.some(
        (b) => b.targetType === 'digest' && b.folderId === createdFolder?.id,
      ),
    ).toBe(true);
  });

  it('creates a new folder directly from FolderPickerSheet when moving a digest on DigestDetailPage (auth) and handles partial failure cleanly', async () => {
    const user = userEvent.setup();
    const favoriteDigest: DigestDetailResponse = {
      ...SAMPLE_DIGEST,
      is_favorite: true,
      folder_id: 10,
    };

    let patchCalls = 0;
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (
          config.method === 'GET' &&
          config.url?.startsWith('/api/digests/42')
        ) {
          return Promise.resolve(axiosResponse(favoriteDigest));
        }
        if (config.method === 'GET' && config.url === '/api/users/7/topics') {
          return Promise.resolve(
            axiosResponse([
              {
                id: 10,
                user_id: 7,
                name: 'Базы',
                description: null,
                parent_id: null,
                feed_item_ids: [],
                created_at: '2026-12-01T10:00:00Z',
                updated_at: null,
              },
            ]),
          );
        }
        if (config.method === 'POST' && config.url === '/api/users/7/topics') {
          return Promise.resolve(
            axiosResponse({
              id: 77,
              user_id: 7,
              name: 'Свежая папка',
              description: null,
              parent_id: null,
              feed_item_ids: [],
              created_at: '2026-12-10T10:00:00Z',
              updated_at: null,
            }),
          );
        }
        if (
          config.method === 'PATCH' &&
          config.url?.startsWith('/api/digests/42/favorite')
        ) {
          patchCalls += 1;
          if (patchCalls === 1) {
            return Promise.reject(new Error('network error'));
          }
          const body = config.data as {
            is_favorite: boolean;
            folder_id: number | null;
          };
          return Promise.resolve(
            axiosResponse({
              id: 42,
              is_favorite: body.is_favorite,
              folder_id: body.folder_id,
            }),
          );
        }
        return Promise.resolve(axiosResponse([]));
      });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/digests/42']}>
          <Routes>
            <Route path="/digests/:id" element={<DigestDetailPage />} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('PostgreSQL за день')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'В избранном' }));
    await user.click(screen.getByRole('button', { name: 'Новая папка' }));

    await user.type(screen.getByLabelText('Название папки'), 'Свежая папка');
    await user.click(screen.getByRole('button', { name: 'Создать папку' }));

    // Partial failure: folder was created, move failed -> CreateFolderSheet closed, back in picker with new folder selected + error toast
    expect(
      await screen.findByRole('heading', { name: 'В избранном' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Свежая папка/i }),
    ).toHaveAttribute('aria-pressed', 'true');
    expect(store.getState().ui.toast?.tone).toBe('error');

    // Retry save directly from picker -> no duplicate POST /topics, succeeds with exact folder name + Undo
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(
      await screen.findByText('Перенесено в «Свежая папка»'),
    ).toBeInTheDocument();
    expect(store.getState().digests.activeDigest?.folder_id).toBe(77);

    const postTopicCalls = requestSpy.mock.calls.filter(
      ([cfg]) => cfg.method === 'POST' && cfg.url === '/api/users/7/topics',
    );
    expect(postTopicCalls).toHaveLength(1);

    // Undo restores folder 10
    await user.click(screen.getByRole('button', { name: 'Отменить' }));
    expect(store.getState().digests.activeDigest?.folder_id).toBe(10);
  });
});
