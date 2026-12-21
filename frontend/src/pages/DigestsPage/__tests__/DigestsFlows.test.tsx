import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { Toast } from '@/components/Toast/Toast';
import { CreateDigestPage } from '@/pages/CreateDigestPage/CreateDigestPage';
import { DigestDetailPage } from '@/pages/DigestDetailPage/DigestDetailPage';
import { DigestsPage } from '@/pages/DigestsPage/DigestsPage';
import { createAppStore } from '@/store';
import { enterGuestMode, loginThunk } from '@/store/authSlice';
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
    store.dispatch(enterGuestMode());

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
});
