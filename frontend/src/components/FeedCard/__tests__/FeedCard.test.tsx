import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { FeedItemListItem } from '../../../types/api';
import { FeedCard } from '../FeedCard';

const clusterItem: FeedItemListItem = {
  id: 42,
  title: 'Вышел новый релиз React',
  summary: 'Короткая выжимка о главных изменениях.',
  published_at: new Date().toISOString(),
  source: { id: 1, name: 'Habr', type: 'habr' },
  original_url: 'https://habr.com/ru/articles/42/',
  is_cluster: true,
  cluster_id: 9,
  items_count: 3,
  related_sources: [],
  preview_image: null,
};

describe('FeedCard', () => {
  it('renders cluster badge and fires bookmark/reaction without opening card', async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    const onToggleBookmark = vi.fn();
    const onReact = vi.fn();

    render(
      <FeedCard
        item={clusterItem}
        bookmarked={false}
        onOpen={onOpen}
        onToggleBookmark={onToggleBookmark}
        onReact={onReact}
      />,
    );

    expect(screen.getByText('Объединено · 3 источника')).toBeInTheDocument();

    const bookmarkBtn = screen.getByRole('button', {
      name: 'Сохранить в избранное',
    });
    bookmarkBtn.focus();
    await user.keyboard('{Enter}');
    expect(onToggleBookmark).toHaveBeenCalledTimes(1);
    expect(onOpen).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Интересно' }));
    expect(onReact).toHaveBeenCalledWith('interested');
    expect(onOpen).not.toHaveBeenCalled();

    await user.click(screen.getByText('Вышел новый релиз React'));
    expect(onOpen).toHaveBeenCalledWith(42);
  });
});
