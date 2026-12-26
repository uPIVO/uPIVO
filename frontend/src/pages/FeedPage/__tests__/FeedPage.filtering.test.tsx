import type { AxiosResponse } from 'axios';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { createAppStore } from '@/store';
import { loginThunk } from '@/store/authSlice';
import { axiosResponse } from '@/test/httpMock';
import type { FeedItemListItem } from '@/types/api';
import { FeedPage } from '../FeedPage';

function makeCard(
  id: number,
  title: string,
  source: FeedItemListItem['source'],
): FeedItemListItem {
  return {
    id,
    title,
    summary: `Кратко: ${title}`,
    published_at: '2026-12-26T10:00:00Z',
    source,
    original_url: `https://example.com/${id}`,
    is_cluster: false,
    cluster_id: null,
    items_count: 1,
    related_sources: [],
    preview_image: null,
  };
}

describe('FeedPage instant client-side filtering (US2)', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('filters locally immediately, shows FeedSkeleton on 0 local matches while syncing, appends tail without jumping top cards, and restores instantly on reset', async () => {
    const user = userEvent.setup();
    const habrCard = makeCard(1, 'Статья на Habr', {
      id: 1,
      name: 'Habr',
      type: 'habr',
    });
    const tgCard = makeCard(2, 'Пост в Telegram', {
      id: 2,
      name: '@tg_dev',
      type: 'telegram',
    });
    const serverOnlyHabr = makeCard(3, 'Догруженная статья Habr', {
      id: 1,
      name: 'Habr',
      type: 'habr',
    });

    const pendingResolvers: Array<(res: AxiosResponse<unknown>) => void> = [];
    let favoritesCalls = 0;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const url = config.url ?? '';
      if (url.includes('/api/auth/login')) {
        return Promise.resolve(
          axiosResponse({
            token: 't',
            token_type: 'bearer',
            user_id: 7,
            email: 'u@e.ru',
          }),
        );
      }
      if (url.startsWith('/api/onboarding/initial-run')) {
        return Promise.resolve(
          axiosResponse({ status: 'not_started', is_active: false, generation: 0 }),
        );
      }
      if (url.startsWith('/api/favorites')) {
        favoritesCalls += 1;
        return Promise.resolve(
          axiosResponse({ items: [], total: 0, limit: 100, offset: 0 }),
        );
      }
      if (url.startsWith('/api/feed')) {
        if (url.includes('source_type=youtube') || url.includes('source_type=habr')) {
          return new Promise((resolve) => {
            pendingResolvers.push(resolve);
          }) as ReturnType<typeof httpClient.request>;
        }
        return Promise.resolve(
          axiosResponse({
            items: [habrCard, tgCard],
            total: 2,
            limit: 20,
            offset: 0,
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: 'pw' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Статья на Habr')).toBeInTheDocument();
    expect(screen.getByText('Пост в Telegram')).toBeInTheDocument();
    expect(favoritesCalls).toBe(1);

    // 1. Фильтр с 0 локальных совпадений (YouTube): скелетон вместо «Ничего не найдено»
    await user.click(screen.getByRole('button', { name: 'Фильтры' }));
    const platformsGroup = screen.getByRole('group', {
      name: 'Фильтр по платформам',
    });
    await user.click(
      within(platformsGroup).getByRole('button', { name: 'YouTube' }),
    );
    await user.click(screen.getByRole('button', { name: 'Применить фильтры' }));

    expect(screen.getByLabelText('Загрузка ленты')).toBeInTheDocument();
    expect(screen.queryByText('Ничего не найдено')).not.toBeInTheDocument();

    // Сервер отвечает 0 карточек -> теперь появляется «Ничего не найдено»
    pendingResolvers.pop()?.(
      axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
    );
    expect(await screen.findByText('Ничего не найдено')).toBeInTheDocument();

    // 2. Сброс фильтра мгновенно возвращает исходные карточки из пула
    await user.click(
      screen.getAllByRole('button', { name: 'Сбросить всё' })[0],
    );
    expect(screen.getByText('Статья на Habr')).toBeInTheDocument();
    expect(screen.getByText('Пост в Telegram')).toBeInTheDocument();

    // 3. Фильтр Habr: мгновенно видна «Статья на Habr», догруженная добавляется в хвост
    await user.click(screen.getByRole('button', { name: 'Фильтры' }));
    const platformsGroup2 = screen.getByRole('group', {
      name: 'Фильтр по платформам',
    });
    await user.click(
      within(platformsGroup2).getByRole('button', { name: 'Habr' }),
    );
    await user.click(screen.getByRole('button', { name: 'Применить фильтры' }));

    expect(screen.getByText('Статья на Habr')).toBeInTheDocument();
    expect(screen.queryByText('Пост в Telegram')).not.toBeInTheDocument();

    pendingResolvers.pop()?.(
      axiosResponse({
        items: [serverOnlyHabr, habrCard],
        total: 2,
        limit: 20,
        offset: 0,
      }),
    );

    expect(
      await screen.findByText('Догруженная статья Habr'),
    ).toBeInTheDocument();
    // Верхняя карточка не прыгнула: habrCard остаётся первой, serverOnlyHabr в хвосте
    expect(store.getState().feed.items.map((item) => item.id)).toEqual([1, 3]);
    expect(favoritesCalls).toBe(1);
  });
});
