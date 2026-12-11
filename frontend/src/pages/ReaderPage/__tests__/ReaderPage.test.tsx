import { render, screen } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { ReaderPage } from '../ReaderPage';

function jsonResponse(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ReaderPage', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('renders plain-text paragraphs, domain header, and external link', async () => {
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
          id: 30,
          title: 'Заголовок первоисточника',
          summary: 'Краткое описание',
          body_text: 'Первый абзац текста.\n\nВторой абзац текста.',
          author: 'Автор',
          published_at: '2026-12-11T10:00:00Z',
          original_url: 'https://www.habr.com/ru/articles/30/',
          source: { id: 1, name: 'Habr', type: 'habr' },
          tags: [],
          extracted_entities: null,
          is_cluster: false,
          cluster_id: null,
          items_count: 1,
          related_items: [],
          images: [],
        }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/30/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('habr.com/ru/articles/30'),
    ).toBeInTheDocument();
    expect(screen.getByText('Первый абзац текста.')).toBeInTheDocument();
    expect(screen.getByText('Второй абзац текста.')).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Открыть в браузере' }),
    ).toHaveAttribute('href', 'https://www.habr.com/ru/articles/30/');
  });

  it('shows fallback CTA when body_text is empty', async () => {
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
          id: 31,
          title: 'Пост без полного текста',
          summary: 'Доступна только выжимка',
          body_text: '',
          author: null,
          published_at: null,
          original_url: 'https://t.me/channel/31',
          source: { id: 2, name: 'Telegram', type: 'telegram' },
          tags: [],
          extracted_entities: null,
          is_cluster: false,
          cluster_id: null,
          items_count: 1,
          related_items: [],
          images: [],
        }),
      );

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/31/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('Доступна только выжимка'),
    ).toBeInTheDocument();
    const links = screen.getAllByRole('link', { name: 'Открыть в браузере' });
    expect(links.length).toBeGreaterThanOrEqual(2);
    expect(links[links.length - 1]).toHaveAttribute(
      'href',
      'https://t.me/channel/31',
    );
  });

  it('shows not-found state for invalid item id without infinite skeleton', () => {
    const store = createAppStore();

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/abc/source_reader']}>
          <Routes>
            <Route path="/item/:id/source_reader" element={<ReaderPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(screen.getByText('Материал не найден')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Вернуться в ленту' }),
    ).toBeInTheDocument();
  });
});
