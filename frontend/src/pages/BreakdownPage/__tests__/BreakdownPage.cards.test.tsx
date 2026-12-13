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

  it('renders deep_summary as connected paragraphs with <strong> and <code>, without "Ключевые выводы ИИ" or <ul><li>', async () => {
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
    expect(screen.queryByText('Ключевые выводы ИИ')).not.toBeInTheDocument();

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

  it('renders cluster fallback summary without "Ключевые выводы ИИ" or <ul><li>, empty image/opinion states, related_items, footer Источники, and XSS protection', async () => {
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
    expect(screen.queryByText('Ключевые выводы ИИ')).not.toBeInTheDocument();

    // Empty images list renders no media placeholder
    expect(screen.queryByText('Материал: Habr')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Изображение не загружено'),
    ).not.toBeInTheDocument();

    // Missing community opinion visible state
    expect(screen.getByText('Мнение сообщества')).toBeInTheDocument();
    expect(
      screen.getByText('Мнение сообщества пока не сформировано.'),
    ).toBeInTheDocument();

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

  it('renders single post fallback summary via SafeMarkdownText without "Ключевые выводы ИИ" when deep_summary is null', async () => {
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
    expect(screen.queryByText('Ключевые выводы ИИ')).not.toBeInTheDocument();
    expect(screen.getByText('Vite 6').tagName).toBe('STRONG');
    expect(screen.getByText('Environment API').tagName).toBe('CODE');
    expect(screen.getByText('· по 1 комментарию')).toBeInTheDocument();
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
      screen.getByText('Мнение сообщества пока не сформировано.'),
    ).toBeInTheDocument();
  });
});
