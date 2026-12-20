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
  hidden: boolean;
}

/* --- Auth --- */
export const selectAuthSession = (state: RootState) => state.auth.session;
export const selectAuthMode = (state: RootState) => state.auth.mode;
export const selectIsGuestMode = (state: RootState) =>
  state.auth.mode === 'guest' && !state.auth.session;
export const selectAuthInitStatus = (state: RootState) => state.auth.initStatus;
export const selectAuthInitError = (state: RootState) => state.auth.initError;
export const selectAuthStatus = (state: RootState) => state.auth.status;
export const selectAuthError = (state: RootState) => state.auth.error;
export const selectAuthErrorField = (state: RootState) => state.auth.errorField;
export const selectSessionNotice = (state: RootState) =>
  state.auth.sessionNotice;
export const selectSessionExpiredFlag = (state: RootState) =>
  state.auth.sessionExpiredFlag;

/* --- UI --- */
export const selectToast = (state: RootState) => state.ui.toast;
export const selectFontSizePx = (state: RootState) => state.ui.fontSizePx;

/* --- Feed --- */
export const selectFeedItems = (state: RootState) => state.feed.items;
export const selectFeedTotal = (state: RootState) => state.feed.total;
export const selectFeedStatus = (state: RootState) => state.feed.status;
export const selectFeedError = (state: RootState) => state.feed.error;
export const selectFeedHasMore = (state: RootState) => state.feed.hasMore;
export const selectFeedScrollY = (state: RootState) => state.feed.scrollY;
export const selectFeedQuery = (state: RootState) => state.feed.query;
export const selectFeedSourceTypes = (state: RootState) =>
  state.feed.sourceTypes;
export const selectFeedSourceIds = (state: RootState) => state.feed.sourceIds;
export const selectFeedHiddenIds = (state: RootState) => state.feed.hiddenIds;
export const selectFeedOfflineCached = (state: RootState) =>
  state.feed.offlineCached;
export const selectBookmarkedKeys = (state: RootState) =>
  state.feed.bookmarkedKeys;
export const selectReactionsByKey = (state: RootState) =>
  state.feed.reactionsByKey;

export const selectActiveFeedFiltersCount = createSelector(
  [selectFeedSourceTypes, selectFeedSourceIds],
  (sourceTypes, sourceIds) => sourceTypes.length + sourceIds.length,
);

export const selectFeedItemDetail = (state: RootState, itemId: number) =>
  state.feed.detailsById[itemId];

export const selectFeedItemDetailStatus = (state: RootState, itemId: number) =>
  state.feed.detailStatus[itemId] ?? 'idle';

export const selectFeedItemDetailError = (state: RootState, itemId: number) =>
  state.feed.detailError[itemId];

export const selectFeedCardItems = createSelector(
  [
    selectFeedItems,
    selectBookmarkedKeys,
    selectReactionsByKey,
    selectFeedHiddenIds,
  ],
  (items, bookmarkedKeys, reactionsByKey, hiddenIds): FeedCardViewItem[] =>
    items.map((item) => {
      const targetRef = getTargetRef(item);
      return {
        item,
        targetRef,
        bookmarked: Boolean(bookmarkedKeys[targetRef.targetKey]),
        reaction: reactionsByKey[targetRef.targetKey],
        hidden: Boolean(hiddenIds[targetRef.targetKey]),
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

/* --- Digests --- */
export const selectDigestsItems = (state: RootState) => state.digests.items;
export const selectDigestsLoading = (state: RootState) => state.digests.loading;
export const selectDigestsError = (state: RootState) => state.digests.error;
export const selectActiveDigest = (state: RootState) =>
  state.digests.activeDigest;
export const selectDigestDetailById = (state: RootState, digestId: number) =>
  state.digests.detailsById[digestId];
export const selectDigestSettings = (state: RootState) =>
  state.digests.settings;
export const selectDigestGenerating = (state: RootState) =>
  state.digests.generating;
export const selectDigestGenerateError = (state: RootState) =>
  state.digests.generateError;

export const selectFavoriteDigests = createSelector(
  [selectDigestsItems],
  (items) => items.filter((item) => item.is_favorite),
);

export const selectFavoriteDigestsByFolder = createSelector(
  [
    selectFavoriteDigests,
    (_state: RootState, folderId: number | null) => folderId,
  ],
  (items, folderId) =>
    folderId === null
      ? items.filter((item) => item.folder_id == null)
      : items.filter((item) => item.folder_id === folderId),
);

/* --- Favorites & Folders --- */
export const selectFavoritesItems = (state: RootState) => state.favorites.items;
export const selectFavoritesFolders = (state: RootState) =>
  state.favorites.folders;
export const selectFavoritesLoading = (state: RootState) =>
  state.favorites.loading;
export const selectFavoritesError = (state: RootState) => state.favorites.error;

export const selectFavoritesByFolder = createSelector(
  [selectFavoritesItems, (_state: RootState, folderId: number | null) => folderId],
  (items, folderId) =>
    folderId === null
      ? items.filter((item) => item.folder_id == null)
      : items.filter((item) => item.folder_id === folderId),
);

/* --- Sources --- */
export const selectSourcesItems = (state: RootState) => state.sources.items;
export const selectSourcesLoading = (state: RootState) => state.sources.loading;
export const selectSourcesError = (state: RootState) => state.sources.error;
export const selectSourceCooldownUntil = (state: RootState, sourceId: number) =>
  state.sources.checkCooldownUntil[sourceId] ?? 0;

export const selectEnabledSourcesCount = createSelector(
  [selectSourcesItems],
  (items) => items.filter((item) => item.enabled).length,
);

/* --- Interests --- */
export const selectInterestsItems = (state: RootState) => state.interests.items;
export const selectInterestsLoading = (state: RootState) =>
  state.interests.loading;
export const selectInterestsError = (state: RootState) => state.interests.error;
