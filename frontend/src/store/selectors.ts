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
export const selectAuthInitStatus = (state: RootState) => state.auth.initStatus;
export const selectAuthInitError = (state: RootState) => state.auth.initError;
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

export const selectIsItemBookmarked = (
  state: RootState,
  itemId: number,
): boolean => {
  const detail = state.feed.detailsById[itemId];
  if (!detail) {
    return false;
  }
  return Boolean(state.feed.bookmarkedKeys[getTargetRef(detail).targetKey]);
};

export const selectItemReaction = (
  state: RootState,
  itemId: number,
): FeedbackType | undefined => {
  const detail = state.feed.detailsById[itemId];
  if (!detail) {
    return undefined;
  }
  return state.feed.reactionsByKey[getTargetRef(detail).targetKey];
};
