import { render, screen } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { BreakdownPage } from '../BreakdownPage';

function jsonResponse(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('BreakdownPage', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('renders single-item breakdown with AI takeaways and reader CTA', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: 15,
          title: 'Одиночная статья на Habr',
          summary: '- Первый вывод\n- Второй вывод',
          body_text: 'Полный текст статьи',
          author: 'Иван',
          published_at: '2026-12-11T10:00:00Z',
          original_url: 'https://habr.com/ru/articles/15/',
          source: { id: 1, name: 'Habr', type: 'habr' },
          tags: ['react'],
          extracted_entities: null,
          is_cluster: false,
          cluster_id: null,
          items_count: 1,
          related_items: [],
          images: [],
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          items: [
            {
              id: 101,
              user_id: 1,
              target_type: 'feed_item',
              target_id: 15,
              feed_item_id: 15,
              cluster_id: null,
              note: null,
              created_at: '2026-12-11T10:01:00Z',
              card: {},
            },
          ],
          total: 1,
          limit: 100,
          offset: 0,
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse([
          {
            id: 55,
            user_id: 1,
            kind: 'feed_item',
            unit_id: 15,
            reaction: 'interested',
            created_at: '2026-12-11T10:02:00Z',
            updated_at: null,
          },
        ]),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/15']}>
          <Routes>
            <Route path="/item/:id" element={<BreakdownPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Ключевые выводы ИИ')).toBeInTheDocument();
    expect(screen.getByText('Первый вывод')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Убрать из избранного' }),
    ).toHaveAttribute('aria-pressed', 'true');
    expect(
      screen.getByRole('button', { name: 'Интересно' }),
    ).toHaveAttribute('aria-pressed', 'true');
    expect(
      screen.getByRole('button', { name: 'Открыть первоисточник' }),
    ).toBeInTheDocument();
  });

  it('renders cluster breakdown with merged badge and sources list', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          token: 't',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: 20,
          title: 'Главное событие дня',
          summary: 'Общая сводка по нескольким источникам.',
          body_text: '',
          author: null,
          published_at: '2026-12-11T10:00:00Z',
          original_url: 'https://habr.com/ru/articles/20/',
          source: { id: 1, name: 'Habr', type: 'habr' },
          tags: ['AI', 'Frontend'],
          extracted_entities: null,
          is_cluster: true,
          cluster_id: 5,
          items_count: 2,
          related_items: [
            {
              id: 20,
              title: 'Разбор на Habr',
              summary: '...',
              published_at: '2026-12-11T10:00:00Z',
              source: { id: 1, name: 'Habr', type: 'habr' },
              original_url: 'https://habr.com/ru/articles/20/',
              is_cluster: false,
              cluster_id: null,
              items_count: 1,
              related_sources: [],
              preview_image: null,
            },
            {
              id: 21,
              title: 'Пост в Telegram',
              summary: '...',
              published_at: '2026-12-11T10:05:00Z',
              source: { id: 2, name: 'Telegram', type: 'telegram' },
              original_url: 'https://t.me/channel/21',
              is_cluster: false,
              cluster_id: null,
              items_count: 1,
              related_sources: [],
              preview_image: null,
            },
          ],
          images: [],
        }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/20']}>
          <Routes>
            <Route path="/item/:id" element={<BreakdownPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Разбор новости')).toBeInTheDocument();
    expect(screen.getByText('Объединено · 2 источника')).toBeInTheDocument();
    expect(screen.getByText('Источники (2)')).toBeInTheDocument();
    expect(screen.getByText('Разбор на Habr')).toBeInTheDocument();
    expect(screen.getByText('Пост в Telegram')).toBeInTheDocument();
  });
});
