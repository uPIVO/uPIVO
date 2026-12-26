import {
  createAsyncThunk,
  createSelector,
  createSlice,
  type PayloadAction,
} from '@reduxjs/toolkit';
import { ApiError, isAbortError } from '../api/client';
import {
  addFavorite,
  fetchFavorites,
  removeFavoriteByTarget,
} from '../api/favoritesApi';
import { fetchFeed, fetchFeedItemDetail } from '../api/feedApi';
import {
  deleteFeedback,
  fetchFeedbackBatch,
  putFeedback,
} from '../api/feedbackApi';
import {
  loadOfflineFeedCache,
  saveOfflineFeedCache,
} from '../guest/guestStorage';
import {
  getTargetRef,
  type FeedItemDetail,
  type FeedItemEnrichmentStatus,
  type FeedItemListItem,
  type FeedbackType,
  type SourceType,
  type TargetType,
} from '../types/api';
import {
  completeDeferredRegistrationThunk,
  completeGuestOnboardingThunk,
  deleteAccountThunk,
  enterDemoMode,
  exitDemoMode,
  loginThunk,
  logout,
  logoutThunk,
  registerThunk,
  sessionExpired,
} from './authSlice';
import { replaceInterestsThunk } from './interestsSlice';
import { showToast } from './uiSlice';
import type { RootState } from './index';

export type FeedStreamStatus =
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'fallback_polling';

export interface FeedState {
  unfilteredPool: FeedItemListItem[];
  items: FeedItemListItem[];
  pendingNewItems: FeedItemListItem[];
  streamStatus: FeedStreamStatus;
  enrichmentByItemId: Record<number, FeedItemEnrichmentStatus>;
  total: number;
  limit: number;
  offset: number;
  hasMore: boolean;
  status: 'idle' | 'loading' | 'loadingMore' | 'succeeded' | 'failed';
  error: string | null;
  activeFeedRequestId: string | null;
  filterRequestId: number;
  isBackgroundSyncing: boolean;
  scrollY: number;
  query: string;
  sourceTypes: SourceType[];
  sourceIds: number[];
  hiddenIds: Record<string, boolean>;
  offlineCached: boolean;
  detailsById: Record<number, FeedItemDetail>;
  detailStatus: Record<number, 'idle' | 'loading' | 'succeeded' | 'failed'>;
  detailError: Record<number, string | null>;
  activeDetailRequestIds: Record<number, string | undefined>;
  bookmarkedKeys: Record<string, boolean>;
  favoritesHydrated: boolean;
  reactionsByKey: Record<string, FeedbackType | undefined>;
  pendingPreviousReactions: Record<string, FeedbackType | undefined>;
  pendingReactionRequestIds: Record<string, string | undefined>;
  pendingReactionPreviousById: Record<string, FeedbackType | undefined>;
}

const initialState: FeedState = {
  unfilteredPool: [],
  items: [],
  pendingNewItems: [],
  streamStatus: 'idle',
  enrichmentByItemId: {},
  total: 0,
  limit: 20,
  offset: 0,
  hasMore: true,
  status: 'idle',
  error: null,
  activeFeedRequestId: null,
  filterRequestId: 0,
  isBackgroundSyncing: false,
  scrollY: 0,
  query: '',
  sourceTypes: [],
  sourceIds: [],
  hiddenIds: {},
  offlineCached: false,
  detailsById: {},
  detailStatus: {},
  detailError: {},
  activeDetailRequestIds: {},
  bookmarkedKeys: {},
  favoritesHydrated: false,
  reactionsByKey: {},
  pendingPreviousReactions: {},
  pendingReactionRequestIds: {},
  pendingReactionPreviousById: {},
};

const OFFLINE_CACHE_FALLBACK_STATUSES = new Set([0, 502, 503, 504]);

function makeKey(targetType: TargetType, targetId: number): string {
  return `${targetType}:${targetId}`;
}

function matchesSameFeedUnit(
  existing: FeedItemListItem,
  incoming: FeedItemListItem,
): boolean {
  if (existing.id === incoming.id) {
    return true;
  }
  return (
    existing.is_cluster &&
    incoming.is_cluster &&
    existing.cluster_id !== null &&
    existing.cluster_id === incoming.cluster_id
  );
}

export interface FeedFilterCriteria {
  query?: string;
  sourceTypes?: SourceType[];
  sourceIds?: number[];
}

export function matchesFeedFilters(
  card: FeedItemListItem,
  filters: FeedFilterCriteria,
): boolean {
  const { query = '', sourceTypes = [], sourceIds = [] } = filters;
  const allSources = [card.source, ...(card.related_sources ?? [])];

  if (sourceTypes.length > 0) {
    const typeSet = new Set<SourceType>(sourceTypes);
    if (!allSources.some((src) => typeSet.has(src.type))) {
      return false;
    }
  }

  if (sourceIds.length > 0) {
    const idSet = new Set<number>(sourceIds);
    if (!allSources.some((src) => idSet.has(src.id))) {
      return false;
    }
  }

  const trimmedQuery = query.trim().toLowerCase();
  if (trimmedQuery.length > 0) {
    const haystack = [
      card.title,
      card.summary,
      card.author ?? '',
      ...allSources.map((src) => src.name),
    ]
      .join(' ')
      .toLowerCase();
    if (!haystack.includes(trimmedQuery)) {
      return false;
    }
  }

  return true;
}

function mergeUniqueIntoPool(
  pool: FeedItemListItem[],
  incoming: FeedItemListItem[],
): void {
  for (const item of incoming) {
    const existingIndex = pool.findIndex((existing) =>
      matchesSameFeedUnit(existing, item),
    );
    if (existingIndex !== -1) {
      pool[existingIndex] = item;
    } else {
      pool.push(item);
    }
  }
}

function applyClientFilterFromPool(state: FeedState): void {
  state.filterRequestId += 1;
  state.pendingNewItems = [];
  if (state.unfilteredPool.length === 0) {
    return;
  }
  const filtered = state.unfilteredPool.filter((card) =>
    matchesFeedFilters(card, {
      query: state.query,
      sourceTypes: state.sourceTypes,
      sourceIds: state.sourceIds,
    }),
  );
  state.items = filtered;
  state.total = filtered.length;
  state.offset = filtered.length;
  state.error = null;
}

const activeSignals = new Map<string, AbortSignal>();

function isRequestInFlight(requestId: string | null | undefined): boolean {
  if (!requestId) {
    return false;
  }
  const signal = activeSignals.get(requestId);
  if (signal?.aborted) {
    return false;
  }
  return true;
}

export const loadFeedPage = createAsyncThunk<
  {
    items: FeedItemListItem[];
    total: number;
    offset: number;
    reset: boolean;
    backgroundFilterSync: boolean;
    filterRequestId: number;
    bookmarkedKeys?: Record<string, boolean>;
    reactionsByKey: Record<string, FeedbackType>;
    offlineCached?: boolean;
  },
  { reset?: boolean; backgroundFilterSync?: boolean } | undefined,
  { state: RootState; rejectValue: string }
>(
  'feed/loadPage',
  async (arg, { getState, rejectWithValue, signal, requestId }) => {
    activeSignals.set(requestId, signal);
    const reset = arg?.reset ?? false;
    const backgroundFilterSync = arg?.backgroundFilterSync ?? false;
    try {
      const state = getState();
      const userId = state.auth.session?.userId;
      if (!userId) {
        return rejectWithValue('Требуется авторизация');
      }

      const { limit, query, sourceTypes, sourceIds, filterRequestId } =
        state.feed;
      const offset = reset || backgroundFilterSync ? 0 : state.feed.offset;

      const response = await fetchFeed({
        userId,
        q: query || undefined,
        sourceTypes: sourceTypes.length > 0 ? sourceTypes : undefined,
        sourceIds: sourceIds.length > 0 ? sourceIds : undefined,
        limit,
        offset,
        signal,
      });

      const feedItemIds: number[] = [];
      const clusterIds: number[] = [];
      for (const item of response.items) {
        const ref = getTargetRef(item);
        if (ref.targetType === 'cluster') {
          clusterIds.push(ref.targetId);
        } else {
          feedItemIds.push(ref.targetId);
        }
      }

      const shouldHydrateFavorites = !state.feed.favoritesHydrated;

      const [favoritesRes, itemFeedbacks, clusterFeedbacks] = await Promise.all([
        shouldHydrateFavorites
          ? fetchFavorites({ limit: 100, offset: 0, signal }).catch(
              (err: unknown) => {
                if (isAbortError(err)) throw err;
                return null;
              },
            )
          : Promise.resolve(null),
        fetchFeedbackBatch(userId, 'feed_item', feedItemIds, signal).catch(
          (err: unknown) => {
            if (isAbortError(err)) throw err;
            return [];
          },
        ),
        fetchFeedbackBatch(userId, 'cluster', clusterIds, signal).catch(
          (err: unknown) => {
            if (isAbortError(err)) throw err;
            return [];
          },
        ),
      ]);

      let bookmarkedKeys: Record<string, boolean> | undefined;
      if (favoritesRes) {
        bookmarkedKeys = {};
        for (const fav of favoritesRes.items) {
          bookmarkedKeys[makeKey(fav.target_type, fav.target_id)] = true;
        }
      }

      const reactionsByKey: Record<string, FeedbackType> = {};
      for (const fb of [...itemFeedbacks, ...clusterFeedbacks]) {
        reactionsByKey[makeKey(fb.kind, fb.unit_id)] = fb.reaction;
      }

      if (
        (reset || backgroundFilterSync) &&
        !query &&
        sourceTypes.length === 0 &&
        sourceIds.length === 0
      ) {
        saveOfflineFeedCache(response.items);
      }

      return {
        items: response.items,
        total: response.total,
        offset: offset + response.items.length,
        reset,
        backgroundFilterSync,
        filterRequestId,
        bookmarkedKeys,
        reactionsByKey,
        offlineCached: false,
      };
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (
        err instanceof ApiError &&
        OFFLINE_CACHE_FALLBACK_STATUSES.has(err.status) &&
        reset &&
        !backgroundFilterSync
      ) {
        const cached = loadOfflineFeedCache();
        if (cached && cached.items.length > 0) {
          return {
            items: cached.items,
            total: cached.items.length,
            offset: cached.items.length,
            reset: true,
            backgroundFilterSync: false,
            filterRequestId: getState().feed.filterRequestId,
            reactionsByKey: {},
            offlineCached: true,
          };
        }
      }
      if (err instanceof ApiError) {
        return rejectWithValue(err.detail);
      }
      return rejectWithValue('Не удалось загрузить ленту');
    } finally {
      activeSignals.delete(requestId);
    }
  },
  {
    condition: (arg, { getState }) => {
      const { status, hasMore, activeFeedRequestId } = getState().feed;
      if (
        (status === 'loading' || status === 'loadingMore') &&
        isRequestInFlight(activeFeedRequestId)
      ) {
        return false;
      }
      const reset = arg?.reset ?? false;
      const backgroundFilterSync = arg?.backgroundFilterSync ?? false;
      if (!reset && !backgroundFilterSync && !hasMore) {
        return false;
      }
      return true;
    },
  },
);

export const loadItemDetail = createAsyncThunk<
  {
    detail: FeedItemDetail;
    bookmarkedKeys?: Record<string, boolean>;
    reactionsByKey: Record<string, FeedbackType>;
  },
  number,
  { state: RootState; rejectValue: string }
>(
  'feed/loadItemDetail',
  async (itemId, { getState, rejectWithValue, signal, requestId }) => {
    activeSignals.set(requestId, signal);
    try {
      const state = getState();
      const userId = state.auth.session?.userId;
      if (!userId) {
        return rejectWithValue('Требуется авторизация');
      }

      const detail = await fetchFeedItemDetail(itemId, userId, signal);
      const ref = getTargetRef(detail);
      const shouldHydrateFavorites = !state.feed.favoritesHydrated;

      const [favoritesRes, feedbacks] = await Promise.all([
        shouldHydrateFavorites
          ? fetchFavorites({ limit: 100, offset: 0, signal }).catch(
              (err: unknown) => {
                if (isAbortError(err)) throw err;
                return null;
              },
            )
          : Promise.resolve(null),
        fetchFeedbackBatch(userId, ref.targetType, [ref.targetId], signal).catch(
          (err: unknown) => {
            if (isAbortError(err)) throw err;
            return [];
          },
        ),
      ]);

      let bookmarkedKeys: Record<string, boolean> | undefined;
      if (favoritesRes) {
        bookmarkedKeys = {};
        for (const fav of favoritesRes.items) {
          bookmarkedKeys[makeKey(fav.target_type, fav.target_id)] = true;
        }
      }

      const reactionsByKey: Record<string, FeedbackType> = {};
      for (const fb of feedbacks) {
        reactionsByKey[makeKey(fb.kind, fb.unit_id)] = fb.reaction;
      }

      return { detail, bookmarkedKeys, reactionsByKey };
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError) {
        if (err.status === 404) {
          return rejectWithValue('Материал не найден');
        }
        return rejectWithValue(err.detail);
      }
      return rejectWithValue('Не удалось загрузить разбор');
    } finally {
      activeSignals.delete(requestId);
    }
  },
  {
    condition: (itemId, { getState }) => {
      const { detailStatus, activeDetailRequestIds } = getState().feed;
      if (
        detailStatus[itemId] === 'loading' &&
        isRequestInFlight(activeDetailRequestIds[itemId])
      ) {
        return false;
      }
      return true;
    },
  },
);

export const toggleBookmark = createAsyncThunk<
  { key: string; nextValue: boolean },
  { targetType: TargetType; targetId: number; folderId?: number | null },
  { state: RootState; rejectValue: { key: string; previousValue: boolean } }
>(
  'feed/toggleBookmark',
  async (
    { targetType, targetId, folderId },
    { getState, dispatch, rejectWithValue },
  ) => {
    const key = makeKey(targetType, targetId);
    const nextValue = Boolean(getState().feed.bookmarkedKeys[key]);
    const previousValue = !nextValue;

    try {
      if (nextValue) {
        await addFavorite({
          target_type: targetType,
          target_id: targetId,
          folder_id: folderId,
        });
      } else {
        await removeFavoriteByTarget(targetType, targetId);
      }
      return { key, nextValue };
    } catch {
      dispatch(showToast({ message: 'Не удалось обновить избранное', tone: 'error' }));
      return rejectWithValue({ key, previousValue });
    }
  },
);

export const loadReactionsForTargets = createAsyncThunk<
  Record<string, FeedbackType>,
  Array<{ targetType: TargetType; targetId: number }>,
  { state: RootState }
>('feed/loadReactionsForTargets', async (targets, { getState, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId || targets.length === 0) {
    return {};
  }
  const feedItemIds = Array.from(
    new Set(
      targets.filter((t) => t.targetType === 'feed_item').map((t) => t.targetId),
    ),
  );
  const clusterIds = Array.from(
    new Set(
      targets.filter((t) => t.targetType === 'cluster').map((t) => t.targetId),
    ),
  );

  const [itemFeedbacks, clusterFeedbacks] = await Promise.all([
    fetchFeedbackBatch(userId, 'feed_item', feedItemIds, signal).catch(
      (err: unknown) => {
        if (isAbortError(err)) throw err;
        return [];
      },
    ),
    fetchFeedbackBatch(userId, 'cluster', clusterIds, signal).catch(
      (err: unknown) => {
        if (isAbortError(err)) throw err;
        return [];
      },
    ),
  ]);

  const reactionsByKey: Record<string, FeedbackType> = {};
  for (const fb of [...itemFeedbacks, ...clusterFeedbacks]) {
    reactionsByKey[makeKey(fb.kind, fb.unit_id)] = fb.reaction;
  }
  return reactionsByKey;
});

export const toggleReaction = createAsyncThunk<
  { key: string; nextReaction: FeedbackType | undefined },
  { targetType: TargetType; targetId: number; reaction: FeedbackType },
  {
    state: RootState;
    rejectValue: { key: string; previousReaction: FeedbackType | undefined };
  }
>(
  'feed/toggleReaction',
  async (
    { targetType, targetId },
    { getState, dispatch, rejectWithValue, requestId },
  ) => {
    const state = getState();
    const userId = state.auth.session?.userId;
    const key = makeKey(targetType, targetId);
    const nextReaction = state.feed.reactionsByKey[key];
    const previousReaction = state.feed.pendingReactionPreviousById[requestId];

    if (!userId) {
      return rejectWithValue({ key, previousReaction });
    }

    try {
      if (nextReaction === undefined) {
        await deleteFeedback(userId, targetType, targetId);
      } else {
        await putFeedback(userId, targetType, targetId, nextReaction);
      }
      return { key, nextReaction };
    } catch {
      dispatch(showToast({ message: 'Не удалось сохранить реакцию', tone: 'error' }));
      return rejectWithValue({ key, previousReaction });
    }
  },
);

const feedSlice = createSlice({
  name: 'feed',
  initialState,
  reducers: {
    setScrollY(state, action: PayloadAction<number>) {
      state.scrollY = action.payload;
    },
    setFeedQuery(state, action: PayloadAction<string>) {
      state.query = action.payload;
      applyClientFilterFromPool(state);
    },
    setFeedFilters(
      state,
      action: PayloadAction<{
        sourceTypes?: SourceType[];
        sourceIds?: number[];
      }>,
    ) {
      if (action.payload.sourceTypes !== undefined) {
        state.sourceTypes = action.payload.sourceTypes;
      }
      if (action.payload.sourceIds !== undefined) {
        state.sourceIds = action.payload.sourceIds;
      }
      applyClientFilterFromPool(state);
    },
    resetFeedFilters(state) {
      state.query = '';
      state.sourceTypes = [];
      state.sourceIds = [];
      applyClientFilterFromPool(state);
    },
    mergeCardReady(state, action: PayloadAction<FeedItemListItem>) {
      const card = action.payload;
      const poolIndex = state.unfilteredPool.findIndex((item) =>
        matchesSameFeedUnit(item, card),
      );
      if (poolIndex !== -1) {
        state.unfilteredPool[poolIndex] = card;
      } else {
        state.unfilteredPool.unshift(card);
      }
      state.pendingNewItems = state.pendingNewItems.filter(
        (pending) => !matchesSameFeedUnit(pending, card),
      );
      const existingIndex = state.items.findIndex((item) =>
        matchesSameFeedUnit(item, card),
      );
      if (existingIndex !== -1) {
        state.items[existingIndex] = card;
        return;
      }
      state.items.unshift(card);
      state.total = Math.max(state.total + 1, state.items.length);
      state.offset += 1;
      if (state.status === 'idle') {
        state.status = 'succeeded';
      }
      state.error = null;
    },
    queuePendingCard(state, action: PayloadAction<FeedItemListItem>) {
      const card = action.payload;
      const existingIndex = state.items.findIndex((item) =>
        matchesSameFeedUnit(item, card),
      );
      if (existingIndex !== -1) {
        state.items[existingIndex] = card;
        return;
      }
      const pendingIndex = state.pendingNewItems.findIndex((pending) =>
        matchesSameFeedUnit(pending, card),
      );
      if (pendingIndex !== -1) {
        state.pendingNewItems[pendingIndex] = card;
        return;
      }
      state.pendingNewItems.unshift(card);
    },
    flushPendingNewItems(state) {
      if (state.pendingNewItems.length === 0) {
        return;
      }
      const uniqueNew: FeedItemListItem[] = [];
      for (const pending of state.pendingNewItems) {
        const existsInItems = state.items.some((item) =>
          matchesSameFeedUnit(item, pending),
        );
        const existsInBatch = uniqueNew.some((item) =>
          matchesSameFeedUnit(item, pending),
        );
        if (!existsInItems && !existsInBatch) {
          uniqueNew.push(pending);
        }
      }
      state.pendingNewItems = [];
      if (uniqueNew.length === 0) {
        return;
      }
      state.items.unshift(...uniqueNew);
      for (let i = uniqueNew.length - 1; i >= 0; i -= 1) {
        const card = uniqueNew[i];
        const poolIndex = state.unfilteredPool.findIndex((item) =>
          matchesSameFeedUnit(item, card),
        );
        if (poolIndex !== -1) {
          state.unfilteredPool[poolIndex] = card;
        } else {
          state.unfilteredPool.unshift(card);
        }
      }
      state.total = Math.max(state.total + uniqueNew.length, state.items.length);
      state.offset += uniqueNew.length;
      if (state.status === 'idle') {
        state.status = 'succeeded';
      }
      state.error = null;
    },
    setStreamStatus(state, action: PayloadAction<FeedStreamStatus>) {
      state.streamStatus = action.payload;
    },
    setItemEnrichmentStatus(
      state,
      action: PayloadAction<{
        itemId: number;
        enrichment: FeedItemEnrichmentStatus;
      }>,
    ) {
      const { itemId, enrichment } = action.payload;
      state.enrichmentByItemId[itemId] = enrichment;
      const existingDetail = state.detailsById[itemId];
      if (existingDetail) {
        existingDetail.enrichment = enrichment;
      }
    },
    hideItem(state, action: PayloadAction<string>) {
      state.hiddenIds[action.payload] = true;
    },
    restoreHiddenItem(state, action: PayloadAction<string>) {
      delete state.hiddenIds[action.payload];
    },
    setBookmarkedKey(
      state,
      action: PayloadAction<{ key: string; value: boolean }>,
    ) {
      state.bookmarkedKeys[action.payload.key] = action.payload.value;
    },
    setReactionKey(
      state,
      action: PayloadAction<{ key: string; reaction: FeedbackType | undefined }>,
    ) {
      state.reactionsByKey[action.payload.key] = action.payload.reaction;
    },
    hydrateGuestFeed(
      state,
      action: PayloadAction<{
        items: FeedItemListItem[];
        detailsById: Record<number, FeedItemDetail>;
        bookmarkedKeys: Record<string, boolean>;
        reactionsByKey: Record<string, FeedbackType>;
        hiddenIds: Record<string, boolean>;
      }>,
    ) {
      state.unfilteredPool = action.payload.items;
      state.items = action.payload.items;
      state.total = action.payload.items.length;
      state.offset = action.payload.items.length;
      state.hasMore = false;
      state.status = 'succeeded';
      state.error = null;
      state.offlineCached = false;
      state.detailsById = action.payload.detailsById;
      state.bookmarkedKeys = action.payload.bookmarkedKeys;
      state.favoritesHydrated = true;
      state.reactionsByKey = action.payload.reactionsByKey;
      state.hiddenIds = action.payload.hiddenIds;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(loadFeedPage.pending, (state, action) => {
        const reset = action.meta.arg?.reset ?? false;
        const backgroundFilterSync =
          action.meta.arg?.backgroundFilterSync ?? false;
        state.activeFeedRequestId = action.meta.requestId;
        if (backgroundFilterSync) {
          state.isBackgroundSyncing = true;
          state.status = state.items.length > 0 ? 'succeeded' : 'loading';
        } else {
          state.isBackgroundSyncing = false;
          state.status =
            reset || state.items.length === 0 ? 'loading' : 'loadingMore';
        }
        state.error = null;
      })
      .addCase(loadFeedPage.fulfilled, (state, action) => {
        if (state.activeFeedRequestId !== action.meta.requestId) {
          return;
        }
        state.activeFeedRequestId = null;

        const {
          items,
          total,
          offset,
          reset,
          backgroundFilterSync,
          filterRequestId,
          bookmarkedKeys,
          reactionsByKey,
          offlineCached,
        } = action.payload;

        if (backgroundFilterSync) {
          state.isBackgroundSyncing = false;
          if (filterRequestId !== state.filterRequestId) {
            state.status = state.items.length > 0 ? 'succeeded' : 'idle';
            return;
          }
          const uniqueTail: FeedItemListItem[] = [];
          for (const incoming of items) {
            const existsInItems = state.items.some((existing) =>
              matchesSameFeedUnit(existing, incoming),
            );
            const existsInTail = uniqueTail.some((existing) =>
              matchesSameFeedUnit(existing, incoming),
            );
            if (!existsInItems && !existsInTail) {
              uniqueTail.push(incoming);
            }
          }
          state.items.push(...uniqueTail);
          mergeUniqueIntoPool(state.unfilteredPool, items);
          state.total = Math.max(total, state.items.length);
          state.offset = offset;
        } else if (reset) {
          state.isBackgroundSyncing = false;
          state.items = items;
          state.pendingNewItems = [];
          const hasNoActiveFilters =
            state.query.trim().length === 0 &&
            state.sourceTypes.length === 0 &&
            state.sourceIds.length === 0;
          if (hasNoActiveFilters) {
            state.unfilteredPool = items;
          } else {
            mergeUniqueIntoPool(state.unfilteredPool, items);
          }
          state.total = total;
          state.offset = offset;
        } else {
          state.isBackgroundSyncing = false;
          const existingIds = new Set(state.items.map((item) => item.id));
          const uniqueNew = items.filter((item) => !existingIds.has(item.id));
          state.items.push(...uniqueNew);
          mergeUniqueIntoPool(state.unfilteredPool, items);
          state.total = total;
          state.offset = offset;
        }

        state.offlineCached = Boolean(offlineCached);
        state.hasMore =
          !offlineCached && state.items.length < total && items.length > 0;
        state.status = 'succeeded';
        state.error = null;

        if (bookmarkedKeys) {
          state.bookmarkedKeys = bookmarkedKeys;
          state.favoritesHydrated = true;
        }
        for (const [key, reaction] of Object.entries(reactionsByKey)) {
          state.reactionsByKey[key] = reaction;
        }
      })
      .addCase(loadFeedPage.rejected, (state, action) => {
        if (state.activeFeedRequestId !== action.meta.requestId) {
          return;
        }
        state.activeFeedRequestId = null;
        state.isBackgroundSyncing = false;

        if (action.meta.aborted) {
          state.status = state.items.length > 0 ? 'succeeded' : 'idle';
          return;
        }
        if (action.meta.arg?.backgroundFilterSync && state.items.length > 0) {
          state.status = 'succeeded';
          return;
        }
        state.status = 'failed';
        state.error = action.payload ?? 'Не удалось загрузить ленту';
      })
      .addCase(loadItemDetail.pending, (state, action) => {
        const id = action.meta.arg;
        state.activeDetailRequestIds[id] = action.meta.requestId;
        state.detailStatus[id] = 'loading';
        state.detailError[id] = null;
      })
      .addCase(loadItemDetail.fulfilled, (state, action) => {
        const id = action.meta.arg;
        if (state.activeDetailRequestIds[id] !== action.meta.requestId) {
          return;
        }
        delete state.activeDetailRequestIds[id];

        const { detail, bookmarkedKeys, reactionsByKey } = action.payload;
        state.detailsById[detail.id] = detail;
        if (detail.enrichment) {
          state.enrichmentByItemId[detail.id] = detail.enrichment;
        }
        state.detailStatus[detail.id] = 'succeeded';
        state.detailError[detail.id] = null;

        if (bookmarkedKeys) {
          state.bookmarkedKeys = bookmarkedKeys;
          state.favoritesHydrated = true;
        }
        for (const [key, reaction] of Object.entries(reactionsByKey)) {
          state.reactionsByKey[key] = reaction;
        }
      })
      .addCase(loadItemDetail.rejected, (state, action) => {
        const id = action.meta.arg;
        if (state.activeDetailRequestIds[id] !== action.meta.requestId) {
          return;
        }
        delete state.activeDetailRequestIds[id];

        if (action.meta.aborted) {
          state.detailStatus[id] = state.detailsById[id] ? 'succeeded' : 'idle';
          return;
        }
        state.detailStatus[id] = 'failed';
        state.detailError[id] = action.payload ?? 'Не удалось загрузить разбор';
      })
      .addCase(toggleBookmark.pending, (state, action) => {
        const key = makeKey(
          action.meta.arg.targetType,
          action.meta.arg.targetId,
        );
        state.bookmarkedKeys[key] = !state.bookmarkedKeys[key];
      })
      .addCase(toggleBookmark.rejected, (state, action) => {
        if (action.payload) {
          state.bookmarkedKeys[action.payload.key] =
            action.payload.previousValue;
        }
      })
      .addCase(loadReactionsForTargets.fulfilled, (state, action) => {
        for (const [key, reaction] of Object.entries(action.payload)) {
          state.reactionsByKey[key] = reaction;
        }
      })
      .addCase(toggleReaction.pending, (state, action) => {
        const { targetType, targetId, reaction } = action.meta.arg;
        const key = makeKey(targetType, targetId);
        const current = state.reactionsByKey[key];
        state.pendingPreviousReactions[key] = current;
        state.pendingReactionPreviousById[action.meta.requestId] = current;
        state.pendingReactionRequestIds[key] = action.meta.requestId;
        state.reactionsByKey[key] = current === reaction ? undefined : reaction;
      })
      .addCase(toggleReaction.fulfilled, (state, action) => {
        const { key } = action.payload;
        if (state.pendingReactionRequestIds[key] === action.meta.requestId) {
          delete state.pendingReactionRequestIds[key];
          delete state.pendingPreviousReactions[key];
        }
        delete state.pendingReactionPreviousById[action.meta.requestId];
      })
      .addCase(toggleReaction.rejected, (state, action) => {
        const { targetType, targetId } = action.meta.arg;
        const key = makeKey(targetType, targetId);
        if (
          action.payload &&
          state.pendingReactionRequestIds[key] === action.meta.requestId
        ) {
          state.reactionsByKey[key] = action.payload.previousReaction;
          delete state.pendingReactionRequestIds[key];
          delete state.pendingPreviousReactions[key];
        }
        delete state.pendingReactionPreviousById[action.meta.requestId];
      })
      .addCase(replaceInterestsThunk.fulfilled, (state) => {
        state.unfilteredPool = [];
        state.items = [];
        state.pendingNewItems = [];
        state.total = 0;
        state.offset = 0;
        state.hasMore = true;
        state.status = 'idle';
        state.error = null;
        state.activeFeedRequestId = null;
        state.isBackgroundSyncing = false;
        state.scrollY = 0;
      })
      .addCase(sessionExpired, () => initialState)
      .addCase(logout, () => initialState)
      .addCase(enterDemoMode, () => initialState)
      .addCase(exitDemoMode, () => initialState)
      .addCase(completeGuestOnboardingThunk.fulfilled, () => initialState)
      .addCase(completeDeferredRegistrationThunk.fulfilled, () => initialState)
      .addCase(deleteAccountThunk.fulfilled, () => initialState)
      .addCase(logoutThunk.fulfilled, () => initialState)
      .addCase(loginThunk.fulfilled, () => initialState)
      .addCase(registerThunk.fulfilled, () => initialState);
  },
});

export const {
  setScrollY,
  setFeedQuery,
  setFeedFilters,
  resetFeedFilters,
  mergeCardReady,
  queuePendingCard,
  flushPendingNewItems,
  setStreamStatus,
  setItemEnrichmentStatus,
  hideItem,
  restoreHiddenItem,
  setBookmarkedKey,
  setReactionKey,
  hydrateGuestFeed,
} = feedSlice.actions;

const IDLE_ENRICHMENT: FeedItemEnrichmentStatus = {
  media: 'idle',
  opinion: 'idle',
};

export const selectFeedPendingNewItems = (state: RootState) =>
  state.feed.pendingNewItems;
export const selectFeedPendingNewCount = createSelector(
  [selectFeedPendingNewItems],
  (items) => items.length,
);
export const selectFeedStreamStatus = (state: RootState) =>
  state.feed.streamStatus;
export const selectFeedEnrichmentByItemId = (state: RootState) =>
  state.feed.enrichmentByItemId;
export const selectFeedItemEnrichment = (
  state: RootState,
  itemId: number,
): FeedItemEnrichmentStatus =>
  state.feed.enrichmentByItemId[itemId] ?? IDLE_ENRICHMENT;

export default feedSlice.reducer;
