import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '../../../api/client';
import { createAppStore } from '../../../store';
import { loginThunk } from '../../../store/authSlice';
import { axiosResponse } from '../../../test/httpMock';
import type { FeedItemDetail } from '../../../types/api';
import { BreakdownPage } from '../BreakdownPage';

function mockDetailApi(detail: FeedItemDetail) {
  vi.spyOn(httpClient, 'request').mockImplementation(async (config) => {
    const url = config.url ?? '';
    if (url.includes('/api/auth/login')) {
      return axiosResponse({
        token: 'test-token',
        token_type: 'bearer',
        user_id: 1,
        email: 'u@e.ru',
      });
    }
    if (url.includes(`/api/feed/${detail.id}`)) {
      return axiosResponse(detail);
    }
    if (url.includes('/api/favorites')) {
      return axiosResponse({ items: [], total: 0, limit: 100, offset: 0 });
    }
    if (url.includes('/feedback')) {
      return axiosResponse([]);
    }
    return axiosResponse({});
  });
}

async function renderBreakdown(detail: FeedItemDetail) {
  mockDetailApi(detail);
  const store = createAppStore();
  await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));
  return render(
    <Provider store={store}>
      <MemoryRouter initialEntries={[`/item/${detail.id}`]}>
        <Routes>
          <Route path="/item/:id" element={<BreakdownPage />} />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );
}

describe('BreakdownPage (Card 2 format & edge cases)', () => {
  beforeEach(() => {
    if (typeof localStorage !== 'undefined' && localStorage) {
      localStorage.clear();
    }
    vi.restoreAllMocks();
  });

  it('renders deep_summary as connected paragraphs with <strong> and <code>, with "Ключевые выводы ИИ" heading and without <ul><li>', async () => {
    const detail: FeedItemDetail = {
      id: 301,
      title: 'Внутреннее устройство FastAPI 0.115',
      summary: '- Устаревший буллет',
      deep_summary:
        'Под капотом **FastAPI 0.115** перенесли валидацию на `TypeAdapter` из `Pydantic v2`.\n\nВ отличие от `0.114.x`, ответы собираются без промежуточных словарей.',
      body_text: 'Полный текст статьи.',
      author: 'Редакция',
      published_at: '2026-12-11T10:00:00Z',
      original_url: 'https://habr.com/ru/articles/301/',
      source: { id: 1, name: 'Habr / Python', type: 'habr' },
      tags: [],
      extracted_entities: null,
      is_cluster: false,
      cluster_id: null,
      items_count: 1,
      related_items: [],
      images: [
        {
          id: 1,
          url: '/media/valid-chart.png',
          mime_type: 'image/png',
          width: 800,
          height: 400,
          is_primary: true,
          position: 0,
          caption: 'График из оригинала',
        },
        {
          id: 2,
          url: 'javascript:alert(1)',
          mime_type: 'image/png',
          width: 100,
          height: 100,
          is_primary: false,
          position: 1,
          caption: 'Небезопасная картинка',
        },
      ],
      community_opinion: {
        summary:
          'Инженеры хвалят **прирост скорости**, но советуют проверить `json_encoders`.',
        comment_count: 12,
        generated_at: '2026-12-11T11:00:00Z',
      },
      comments: [
        {
          id: 11,
          external_id: 'c11',
          parent_external_id: null,
          reply_depth: 0,
          author_label: 'Alice',
          body_text: 'На продакшене -20% CPU.',
          score: 15,
          selection_bucket: 'top',
          published_at: '2026-12-11T10:15:00Z',
        },
        {
          id: 12,
          external_id: 'c12',
          parent_external_id: 'c11',
          reply_depth: 2,
          author_label: null,
          body_text: 'Подтверждаю замеры.',
          score: 0,
          selection_bucket: 'latest',
          published_at: null,
        },
        {
          id: 13,
          external_id: 'c13',
          parent_external_id: 'c12',
          reply_depth: 6,
          author_label: 'Bob',
          body_text: 'У нас сломался кастомный тип.',
          score: -3,
          selection_bucket: 'recent',
          published_at: null,
        },
      ],
    };

    const user = userEvent.setup();
    const { container } = await renderBreakdown(detail);

    const deepSection = await screen.findByLabelText('Глубокий разбор');
    expect(deepSection.querySelectorAll('p')).toHaveLength(2);
    expect(deepSection.querySelector('ul')).toBeNull();
    expect(deepSection.querySelector('li')).toBeNull();
    expect(screen.getByText('Ключевые выводы ИИ')).toBeInTheDocument();

    expect(screen.getByText('FastAPI 0.115').tagName).toBe('STRONG');
    expect(screen.getByText('TypeAdapter').tagName).toBe('CODE');
    expect(screen.getByText('Pydantic v2').tagName).toBe('CODE');

    // Images: valid image with caption rendered, javascript: filtered out
    const imgs = container.querySelectorAll('img');
    expect(imgs).toHaveLength(1);
    expect(imgs[0]).toHaveAttribute('src', '/media/valid-chart.png');
    expect(screen.getByText('График из оригинала')).toBeInTheDocument();
    expect(screen.queryByText('Небезопасная картинка')).not.toBeInTheDocument();

    // Image error triggers placeholder
    fireEvent.error(imgs[0]);
    expect(screen.getByText('Материал: Habr / Python')).toBeInTheDocument();
    expect(screen.getByText('Изображение не загружено')).toBeInTheDocument();

    // Community opinion
    expect(screen.getByText('Мнение сообщества')).toBeInTheDocument();
    expect(screen.getByText('· по 12 комментариям')).toBeInTheDocument();
    expect(screen.getByText('прирост скорости').tagName).toBe('STRONG');
    expect(screen.getByText('json_encoders').tagName).toBe('CODE');

    // Comments <details>: collapsed by default -> click -> opened, depths & scores
    const detailsEl = container.querySelector('details');
    expect(detailsEl).not.toBeNull();
    if (!detailsEl) {
      throw new Error('Expected <details> element');
    }
    expect(detailsEl.open).toBe(false);

    await user.click(screen.getByText('Показать комментарии (3)'));
    expect(detailsEl.open).toBe(true);

    expect(screen.getByText('Alice')).toBeInTheDocument();
    expect(screen.getByText('Участник')).toBeInTheDocument();
    expect(screen.getByText('Bob')).toBeInTheDocument();
    expect(screen.getByText('+15')).toBeInTheDocument();
    expect(screen.getByText('0')).toBeInTheDocument();
    expect(screen.getByText('-3')).toBeInTheDocument();

    const articles = detailsEl.querySelectorAll('article');
    expect(articles[0].getAttribute('style')).toBeNull();
    expect(articles[1]).toHaveStyle({ marginLeft: '28px' });
    // reply_depth 6 is clamped to max depth 4 => 4 * 14 = 56px
    expect(articles[2]).toHaveStyle({ marginLeft: '56px' });
  });

  it('renders cluster fallback summary with "Ключевые выводы ИИ" heading and without <ul><li>, empty image/opinion states, related_items, footer Источники, and XSS protection', async () => {
    const clusterDetail: FeedItemDetail = {
      id: 401,
      title: 'Кластер: uv + duckdb',
      summary:
        'Связка `uv` и `duckdb` заменяет тяжёлые ETL. Прирост скорости **до 4 раз**.\n\nПодходит для аналитики на одном сервере <script>alert(1)</script>.',
      deep_summary: null,
      body_text: '',
      author: null,
      published_at: '2026-12-11T10:00:00Z',
      original_url: 'https://habr.com/ru/articles/401/',
      source: { id: 1, name: 'Habr', type: 'habr' },
      tags: ['Python'],
      extracted_entities: null,
      is_cluster: true,
      cluster_id: 22,
      items_count: 3,
      related_items: [
        {
          id: 401,
          title: 'Разбор на Habr',
          summary: 'Бенчмарки **DuckDB** на 10 ГБ CSV.',
          published_at: '2026-12-11T10:00:00Z',
          source: { id: 1, name: 'Habr', type: 'habr' },
          original_url: 'https://habr.com/ru/articles/401/',
          is_cluster: false,
          cluster_id: null,
          items_count: 1,
          related_sources: [],
          preview_image: null,
        },
        {
          id: 402,
          title: 'Заметка в Telegram',
          summary: '...',
          published_at: '2026-12-11T10:10:00Z',
          source: { id: 2, name: 'DataChannel', type: 'telegram' },
          original_url: 'https://t.me/data/402',
          is_cluster: false,
          cluster_id: null,
          items_count: 1,
          related_sources: [],
          preview_image: null,
        },
        {
          id: 403,
          title: 'Опасный источник',
          summary:
            '<img src=x onerror=alert(1)> [злая ссылка](javascript:alert(1))',
          published_at: '2026-12-11T10:20:00Z',
          source: { id: 3, name: 'EvilSite', type: 'website' },
          original_url: 'javascript:alert(99)',
          is_cluster: false,
          cluster_id: null,
          items_count: 1,
          related_sources: [],
          preview_image: null,
        },
      ],
      images: [],
      community_opinion: null,
      comments: [],
    };

    const { container } = await renderBreakdown(clusterDetail);

    const summarySection = await screen.findByLabelText('Сводка');
    expect(summarySection.querySelectorAll('p')).toHaveLength(2);
    expect(summarySection.querySelector('ul')).toBeNull();
    expect(summarySection.querySelector('li')).toBeNull();
    expect(screen.getByText('Ключевые выводы ИИ')).toBeInTheDocument();

    // Empty images list renders no media placeholder
    expect(screen.queryByText('Материал: Habr')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Изображение не загружено'),
    ).not.toBeInTheDocument();

    // Community opinion is hidden when fewer than 3 comments exist (spec FR-008)
    expect(screen.queryByText('Мнение сообщества')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Мнение сообщества пока не сформировано.'),
    ).not.toBeInTheDocument();

    // Related items & '...' hidden
    expect(screen.getByText('Источники (3)')).toBeInTheDocument();
    expect(screen.getByText('DuckDB').tagName).toBe('STRONG');
    expect(screen.queryByText('...')).not.toBeInTheDocument();

    // Bottom Источники: footer includes safe links and excludes javascript:
    expect(screen.getByText('Источники:')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Habr' })).toHaveAttribute(
      'href',
      'https://habr.com/ru/articles/401/',
    );
    expect(screen.getByRole('link', { name: 'DataChannel' })).toHaveAttribute(
      'href',
      'https://t.me/data/402',
    );
    expect(
      screen.queryByRole('link', { name: 'EvilSite' }),
    ).not.toBeInTheDocument();

    // XSS protection
    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    const allLinks = Array.from(container.querySelectorAll('a'));
    for (const a of allLinks) {
      expect(a.getAttribute('href') ?? '').not.toMatch(/^javascript:/i);
    }
  });

  it('renders single post fallback summary via SafeMarkdownText with "Ключевые выводы ИИ" when deep_summary is null', async () => {
    const singleWithSummary: FeedItemDetail = {
      id: 405,
      title: 'Одиночный пост со сводкой и без deep_summary',
      summary:
        'Короткий разбор **Vite 6** с новым `Environment API`.\n\nВторой абзац сводки.',
      deep_summary: null,
      body_text: 'Полный текст материала.',
      author: null,
      published_at: '2026-12-11T10:00:00Z',
      original_url: 'https://habr.com/ru/articles/405/',
      source: { id: 1, name: 'Habr', type: 'habr' },
      tags: [],
      extracted_entities: null,
      is_cluster: false,
      cluster_id: null,
      items_count: 1,
      related_items: [],
      images: [],
      community_opinion: {
        summary: 'Первое впечатление положительное.',
        comment_count: 1,
        generated_at: '2026-12-11T11:00:00Z',
      },
      comments: [],
    };

    await renderBreakdown(singleWithSummary);
    const summarySection = await screen.findByLabelText('Сводка');
    expect(summarySection.querySelectorAll('p')).toHaveLength(2);
    expect(screen.getByText('Ключевые выводы ИИ')).toBeInTheDocument();
    expect(screen.getByText('Vite 6').tagName).toBe('STRONG');
    expect(screen.getByText('Environment API').tagName).toBe('CODE');
    // Only 1 comment (< 3): Мнение сообщества must remain hidden
    expect(screen.queryByText('Мнение сообщества')).not.toBeInTheDocument();
    expect(screen.queryByText('· по 1 комментарию')).not.toBeInTheDocument();
  });

  it('handles deep_summary: null and summary: null on single post gracefully without crashing', async () => {
    const singleFallback: FeedItemDetail = {
      id: 404,
      title: 'Одиночный пост без deep_summary',
      summary: null,
      deep_summary: null,
      body_text: 'Полный текст материала.',
      author: null,
      published_at: '2026-12-11T10:00:00Z',
      original_url: 'https://habr.com/ru/articles/404/',
      source: { id: 1, name: 'Habr', type: 'habr' },
      tags: [],
      extracted_entities: null,
      is_cluster: false,
      cluster_id: null,
      items_count: 1,
      related_items: [],
      images: [],
      community_opinion: null,
      comments: [],
    };

    await renderBreakdown(singleFallback);
    expect(
      await screen.findByText('Выжимка для этого материала пока не готова.'),
    ).toBeInTheDocument();
    expect(
      screen.queryByText('Изображение не загружено'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('Мнение сообщества пока не сформировано.'),
    ).not.toBeInTheDocument();
    expect(screen.queryByText('Мнение сообщества')).not.toBeInTheDocument();
  });

  it('shows Мнение сообщества at 3 comments and strictly hides it at 2 comments', async () => {
    const baseDetail: FeedItemDetail = {
      id: 500,
      title: 'Тест порога комментариев',
      summary: 'Сводка',
      body_text: 'Полный текст',
      author: 'Автор',
      published_at: new Date().toISOString(),
      original_url: 'https://habr.com/ru/articles/500/',
      source: { id: 1, name: 'Habr', type: 'habr' },
      tags: ['Backend'],
      extracted_entities: null,
      is_cluster: false,
      cluster_id: null,
      items_count: 1,
      related_items: [],
      images: [],
      community_opinion: {
        summary: 'Сообщество разделилось.',
        comment_count: 2,
        generated_at: new Date().toISOString(),
      },
      comments: [
        {
          id: 1,
          external_id: 'c1',
          parent_external_id: null,
          reply_depth: 0,
          author_label: 'A',
          body_text: 'Первый',
          score: 1,
          selection_bucket: 'top',
          published_at: null,
        },
        {
          id: 2,
          external_id: 'c2',
          parent_external_id: null,
          reply_depth: 0,
          author_label: 'B',
          body_text: 'Второй',
          score: 2,
          selection_bucket: 'top',
          published_at: null,
        },
      ],
    };

    const { unmount } = await renderBreakdown(baseDetail);
    expect(await screen.findByText('Тест порога комментариев')).toBeInTheDocument();
    expect(screen.queryByText('Мнение сообщества')).not.toBeInTheDocument();
    unmount();

    const detailThree: FeedItemDetail = {
      ...baseDetail,
      id: 501,
      community_opinion: {
        summary: 'Сообщество поддерживает обновление.',
        comment_count: 3,
        generated_at: new Date().toISOString(),
      },
      comments: [
        ...(baseDetail.comments ?? []),
        {
          id: 3,
          external_id: 'c3',
          parent_external_id: null,
          reply_depth: 0,
          author_label: 'C',
          body_text: 'Третий',
          score: 5,
          selection_bucket: 'top',
          published_at: null,
        },
      ],
    };

    await renderBreakdown(detailThree);
    expect(await screen.findByText('Мнение сообщества')).toBeInTheDocument();
    expect(
      screen.getByText('Сообщество поддерживает обновление.'),
    ).toBeInTheDocument();
  });

  it('shows 404 empty state when item detail returns 404', async () => {
    vi.spyOn(httpClient, 'request').mockImplementation(async (config) => {
      const url = config.url ?? '';
      if (url.includes('/api/auth/login')) {
        return axiosResponse({
          token: 'test-token',
          token_type: 'bearer',
          user_id: 1,
          email: 'u@e.ru',
        });
      }
      if (url.includes('/api/feed/99999')) {
        const err = new Error('Not found') as Error & {
          isAxiosError: boolean;
          response: { status: number; data: { detail: string } };
        };
        err.isAxiosError = true;
        err.response = { status: 404, data: { detail: 'Материал не найден' } };
        throw err;
      }
      return axiosResponse({});
    });

    const store = createAppStore();
    await store.dispatch(loginThunk({ email: 'u@e.ru', password: '123' }));
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/99999']}>
          <Routes>
            <Route path="/item/:id" element={<BreakdownPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText('Пост или дайджест не найден'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Вернуться в ленту' }),
    ).toBeInTheDocument();
  });

  it('loads demo breakdown in guest mode with zero API calls and opens ShareExportSheet without Telegram-bot', async () => {
    const requestMock = vi.spyOn(httpClient, 'request');
    const store = createAppStore();
    store.dispatch({ type: 'auth/enterGuestMode' });

    const user = userEvent.setup();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/item/9001']}>
          <Routes>
            <Route path="/item/:id" element={<BreakdownPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(
      await screen.findByText(
        'Локальный запуск языковых моделей на ноутбуках с 16 ГБ памяти',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('Мнение сообщества')).toBeInTheDocument();
    expect(requestMock).not.toHaveBeenCalled();

    // Reading time format check (never "Разбор - N мин")
    expect(screen.getByText(/мин чтения/)).toBeInTheDocument();
    expect(screen.queryByText(/Разбор\s*[-–—]\s*\d+\s*мин/i)).not.toBeInTheDocument();

    // Open ShareExportSheet
    await user.click(screen.getByRole('button', { name: 'Поделиться' }));
    expect(screen.getByText('Поделиться и экспорт')).toBeInTheDocument();
    expect(screen.getByText('Скопировать ссылку')).toBeInTheDocument();
    expect(
      screen.getByText('Экспортировать в Markdown (.md)'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Telegram/i)).not.toBeInTheDocument();
  });

  it('collapses cluster related sources at 5 items and expands on click, plus collapses entity chips with +N', async () => {
    const relatedItems = Array.from({ length: 7 }, (_, i) => ({
      id: 600 + i,
      title: `Связанный материал ${i + 1}`,
      summary: 'Кратко',
      published_at: new Date().toISOString(),
      source: { id: i + 1, name: `Source ${i + 1}`, type: 'habr' as const },
      original_url: `https://habr.com/ru/articles/${600 + i}/`,
      is_cluster: false,
      cluster_id: null,
      items_count: 1,
      related_sources: [],
      preview_image: null,
    }));

    const detail: FeedItemDetail = {
      id: 600,
      title: 'Большой сюжет',
      summary: 'Сводка сюжета',
      body_text: '',
      author: null,
      published_at: new Date().toISOString(),
      original_url: 'https://habr.com/ru/articles/600/',
      source: { id: 1, name: 'Habr', type: 'habr' },
      tags: ['Тег1', 'Тег2', 'Тег3', 'Тег4', 'Тег5', 'Тег6', 'Тег7'],
      extracted_entities: null,
      is_cluster: true,
      cluster_id: 77,
      items_count: 7,
      related_items: relatedItems,
      images: [],
      community_opinion: null,
      comments: [],
    };

    const user = userEvent.setup();
    await renderBreakdown(detail);

    expect(await screen.findByText('Связанный материал 5')).toBeInTheDocument();
    expect(screen.queryByText('Связанный материал 6')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Показать все (7)' }));
    expect(screen.getByText('Связанный материал 7')).toBeInTheDocument();

    // Entity chips collapsed with +2
    expect(screen.queryByText('Тег6')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '+2' }));
    expect(screen.getByText('Тег6')).toBeInTheDocument();
    expect(screen.getByText('Тег7')).toBeInTheDocument();
  });
});
