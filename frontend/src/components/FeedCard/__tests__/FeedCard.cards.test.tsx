import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { FeedItemListItem } from '../../../types/api';
import { FeedCard } from '../FeedCard';

const singleCardWithPreview: FeedItemListItem = {
  id: 101,
  title: 'Релиз FastAPI 0.115: сериализация ответов ускорилась',
  summary:
    'В `FastAPI 0.115` обновили слой `Pydantic v2`, благодаря чему **сериализация ответов ускорилась до 25%**. Для миграции достаточно обновить зависимость.',
  published_at: new Date().toISOString(),
  source: { id: 1, name: 'Habr / Python', type: 'habr' },
  original_url: 'https://habr.com/ru/articles/101/',
  is_cluster: false,
  cluster_id: null,
  items_count: 1,
  related_sources: [{ id: 1, name: 'Habr / Python', type: 'habr' }],
  preview_image: {
    id: 55,
    url: '/media/preview-should-not-render-in-feed.png',
    mime_type: 'image/png',
    width: 1200,
    height: 630,
    is_primary: true,
    position: 0,
    caption: 'График производительности',
  },
};

const clusterCard: FeedItemListItem = {
  ...singleCardWithPreview,
  id: 202,
  is_cluster: true,
  cluster_id: 15,
  items_count: 5,
  related_sources: [
    { id: 1, name: 'Habr / Python', type: 'habr' },
    { id: 2, name: 'Python Daily', type: 'telegram' },
  ],
};

describe('FeedCard (Card 1 format & anti-neuroslop)', () => {
  it('renders strong/code markdown, no read hint, no bullets, no img even with preview_image, and no neuroslop', () => {
    const { container } = render(
      <FeedCard
        item={singleCardWithPreview}
        bookmarked={false}
        onOpen={vi.fn()}
        onToggleBookmark={vi.fn()}
        onReact={vi.fn()}
      />,
    );

    expect(screen.getByText('Habr · Habr / Python')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {
        name: 'Релиз FastAPI 0.115: сериализация ответов ускорилась',
      }),
    ).toBeInTheDocument();

    const strongEl = screen.getByText('сериализация ответов ускорилась до 25%');
    expect(strongEl.tagName).toBe('STRONG');
    expect(strongEl.closest('p')).toHaveClass('line-clamp-10');

    const codeEl = screen.getByText('FastAPI 0.115');
    expect(codeEl.tagName).toBe('CODE');
    expect(screen.getByText('Pydantic v2').tagName).toBe('CODE');

    // No bullet lists in Card 1
    expect(container.querySelector('ul')).toBeNull();
    expect(container.querySelector('ol')).toBeNull();
    expect(container.querySelector('li')).toBeNull();

    // No <img> in FeedCard even when preview_image is provided
    expect(container.querySelector('img')).toBeNull();

    // No footer read hint
    expect(screen.queryByText('Читать разбор →')).not.toBeInTheDocument();

    // Anti-neuroslop & no decorative emojis
    const fullText = container.textContent ?? '';
    for (const forbidden of [
      'Главное в цифрах',
      'Топовые фичи',
      'Кому и зачем важно',
      'Скорость / API / Риски',
      'Ключевые выводы ИИ',
      '[Важность:',
      '[Читать далее]',
      '⚡',
      '📌',
      '🔥',
      '🚀',
    ]) {
      expect(fullText).not.toContain(forbidden);
    }
  });

  it('formats cluster source counter with Russian pluralization and isolates 👍/👎/☆ clicks from onOpen', async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    const onToggleBookmark = vi.fn();
    const onReact = vi.fn();

    render(
      <FeedCard
        item={clusterCard}
        bookmarked={false}
        onOpen={onOpen}
        onToggleBookmark={onToggleBookmark}
        onReact={onReact}
      />,
    );

    expect(screen.getByText('Объединено · 5 источников')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Интересно' }));
    expect(onReact).toHaveBeenCalledWith('interested');
    expect(onOpen).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Не интересно' }));
    expect(onReact).toHaveBeenCalledWith('not_interested');
    expect(onOpen).not.toHaveBeenCalled();

    await user.click(
      screen.getByRole('button', { name: 'Сохранить в избранное' }),
    );
    expect(onToggleBookmark).toHaveBeenCalledTimes(1);
    expect(onOpen).not.toHaveBeenCalled();

    await user.click(
      screen.getByRole('heading', {
        name: 'Релиз FastAPI 0.115: сериализация ответов ускорилась',
      }),
    );
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onOpen).toHaveBeenCalledWith(202);
  });

  it('shows source type with author in badge for Habr items', () => {
    const habrWithAuthor: FeedItemListItem = {
      ...singleCardWithPreview,
      id: 303,
      source: { id: 1, name: 'Habr', type: 'habr' },
      author: 'okdeskadmin',
    };

    render(
      <FeedCard
        item={habrWithAuthor}
        bookmarked={false}
        onOpen={vi.fn()}
        onToggleBookmark={vi.fn()}
        onReact={vi.fn()}
      />,
    );

    expect(screen.getByText('Habr · okdeskadmin')).toBeInTheDocument();
  });
});
