import { createSelector } from '@reduxjs/toolkit';
import {
  getTargetRef,
  type FeedItemListItem,
  type FeedbackType,
} from '../types/api';
import type { RootState } from './index';

export interface FeedCardViewItem {
  item: FeedItemListItem;
  targetRef: ReturnType<typeof getTargetRef>;
  bookmarked: boolean;
  reaction: FeedbackType | undefined;
}

export const selectAuthSession = (state: RootState) => state.auth.session;
export const selectAuthStatus = (state: RootState) => state.auth.status;
export const selectAuthError = (state: RootState) => state.auth.error;
export const selectAuthErrorField = (state: RootState) => state.auth.errorField;
export const selectSessionNotice = (state: RootState) =>
  state.auth.sessionNotice;

export const selectToast = (state: RootState) => state.ui.toast;

export const selectFeedItems = (state: RootState) => state.feed.items;
export const selectFeedStatus = (state: RootState) => state.feed.status;
export const selectFeedError = (state: RootState) => state.feed.error;
export const selectFeedHasMore = (state: RootState) => state.feed.hasMore;
export const selectFeedScrollY = (state: RootState) => state.feed.scrollY;
export const selectBookmarkedKeys = (state: RootState) =>
  state.feed.bookmarkedKeys;
export const selectReactionsByKey = (state: RootState) =>
  state.feed.reactionsByKey;

export const selectFeedItemDetail = (state: RootState, itemId: number) =>
  state.feed.detailsById[itemId];

export const selectFeedItemDetailStatus = (state: RootState, itemId: number) =>
  state.feed.detailStatus[itemId] ?? 'idle';

export const selectFeedItemDetailError = (state: RootState, itemId: number) =>
  state.feed.detailError[itemId];

export const selectFeedCardItems = createSelector(
  [selectFeedItems, selectBookmarkedKeys, selectReactionsByKey],
  (items, bookmarkedKeys, reactionsByKey): FeedCardViewItem[] =>
    items.map((item) => {
      const targetRef = getTargetRef(item);
      return {
        item,
        targetRef,
        bookmarked: Boolean(bookmarkedKeys[targetRef.targetKey]),
        reaction: reactionsByKey[targetRef.targetKey],
      };
    }),
);

export const selectIsItemBookmarked = createSelector(
  [selectFeedItemDetail, selectBookmarkedKeys],
  (detail, bookmarkedKeys): boolean => {
    if (!detail) {
      return false;
    }
    return Boolean(bookmarkedKeys[getTargetRef(detail).targetKey]);
  },
);

export const selectItemReaction = createSelector(
  [selectFeedItemDetail, selectReactionsByKey],
  (detail, reactionsByKey): FeedbackType | undefined => {
    if (!detail) {
      return undefined;
    }
    return reactionsByKey[getTargetRef(detail).targetKey];
  },
);
