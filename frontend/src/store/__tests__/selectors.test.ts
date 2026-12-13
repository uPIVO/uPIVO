import { describe, expect, it } from 'vitest';
import { createAppStore } from '../index';
import { setScrollY } from '../feedSlice';
import {
  selectFeedCardItems,
  selectFeedItemDetailStatus,
  selectIsItemBookmarked,
  selectItemReaction,
} from '../selectors';
import type { RootState } from '../index';

describe('store selectors', () => {
  it('memoizes selectFeedCardItems across unrelated feed state updates', () => {
    const store = createAppStore();
    const first = selectFeedCardItems(store.getState());

    store.dispatch(setScrollY(420));

    const second = selectFeedCardItems(store.getState());
    expect(second).toBe(first);
  });

  it('returns default idle status for unknown item details', () => {
    const store = createAppStore();
    expect(selectFeedItemDetailStatus(store.getState(), 999)).toBe('idle');
  });

  it('resolves bookmark and reaction for single item and cluster details', () => {
    const baseState = createAppStore().getState();
    const state: RootState = {
      ...baseState,
      feed: {
        ...baseState.feed,
        items: [
          {
            id: 10,
            title: 'Single item',
            summary: 'Summary',
            published_at: '2026-12-11T10:00:00Z',
            source: { id: 1, name: 'Habr', type: 'habr' },
            original_url: 'https://habr.com/ru/articles/10/',
            is_cluster: false,
            cluster_id: null,
            items_count: 1,
            related_sources: [],
            preview_image: null,
          },
        ],
        detailsById: {
          10: {
            id: 10,
            title: 'Single item',
            summary: 'Summary',
            body_text: 'Body',
            author: null,
            published_at: '2026-12-11T10:00:00Z',
            original_url: 'https://habr.com/ru/articles/10/',
            source: { id: 1, name: 'Habr', type: 'habr' },
            tags: [],
            extracted_entities: null,
            is_cluster: false,
            cluster_id: null,
            items_count: 1,
            related_items: [],
            images: [],
          },
          20: {
            id: 20,
            title: 'Cluster item',
            summary: 'Cluster summary',
            body_text: '',
            author: null,
            published_at: '2026-12-11T10:00:00Z',
            original_url: 'https://habr.com/ru/articles/20/',
            source: { id: 1, name: 'Habr', type: 'habr' },
            tags: [],
            extracted_entities: null,
            is_cluster: true,
            cluster_id: 7,
            items_count: 2,
            related_items: [],
            images: [],
          },
        },
        bookmarkedKeys: {
          'feed_item:10': true,
          'cluster:7': true,
        },
        reactionsByKey: {
          'feed_item:10': 'interested',
          'cluster:7': 'not_interested',
        },
      },
    };

    const cards = selectFeedCardItems(state);
    expect(cards).toHaveLength(1);
    expect(cards[0]?.bookmarked).toBe(true);
    expect(cards[0]?.reaction).toBe('interested');

    expect(selectIsItemBookmarked(state, 10)).toBe(true);
    expect(selectItemReaction(state, 10)).toBe('interested');

    expect(selectIsItemBookmarked(state, 20)).toBe(true);
    expect(selectItemReaction(state, 20)).toBe('not_interested');

    expect(selectIsItemBookmarked(state, 999)).toBe(false);
    expect(selectItemReaction(state, 999)).toBeUndefined();
  });
});
