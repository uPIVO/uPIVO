import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from '@reduxjs/toolkit';
import { ApiError, isAbortError } from '../api/client';
import {
  addFavorite,
  fetchFavorites,
  removeFavoriteById,
  updateFavorite,
} from '../api/favoritesApi';
import {
  createFolder,
  deleteFolder,
  fetchFolders,
  updateFolder,
} from '../api/foldersApi';
import type {
  FavoriteCreateRequest,
  FavoriteItemResponse,
  FolderCreateRequest,
  FolderResponse,
  FolderUpdateRequest,
} from '../types/api';
import {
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
import type { RootState } from './index';

export interface FavoritesState {
  items: FavoriteItemResponse[];
  folders: FolderResponse[];
  loading: boolean;
  error: string | null;
  loaded: boolean;
  foldersLoading: boolean;
  foldersError: string | null;
  foldersLoaded: boolean;
}

const initialState: FavoritesState = {
  items: [],
  folders: [],
  loading: false,
  error: null,
  loaded: false,
  foldersLoading: false,
  foldersError: null,
  foldersLoaded: false,
};

export const loadFavoritesThunk = createAsyncThunk<
  FavoriteItemResponse[],
  { folderId?: number; withoutFolder?: boolean } | undefined,
  { rejectValue: string }
>('favorites/loadList', async (arg, { rejectWithValue, signal }) => {
  try {
    const res = await fetchFavorites({
      limit: 100,
      offset: 0,
      folderId: arg?.folderId,
      withoutFolder: arg?.withoutFolder,
      signal,
    });
    return res.items;
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось загрузить избранное',
    );
  }
});

export const loadFoldersThunk = createAsyncThunk<
  FolderResponse[],
  void,
  { state: RootState; rejectValue: string }
>('favorites/loadFolders', async (_, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue('Требуется авторизация');
  }
  try {
    return await fetchFolders(userId, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось загрузить папки',
    );
  }
});

export const createFavoriteThunk = createAsyncThunk<
  FavoriteItemResponse,
  FavoriteCreateRequest,
  { rejectValue: string }
>('favorites/create', async (payload, { rejectWithValue, signal }) => {
  try {
    return await addFavorite(payload, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось сохранить материал',
    );
  }
});

export const moveFavoriteToFolderThunk = createAsyncThunk<
  FavoriteItemResponse,
  { favoriteId: number; folderId: number | null },
  { rejectValue: string }
>(
  'favorites/moveToFolder',
  async ({ favoriteId, folderId }, { rejectWithValue, signal }) => {
    try {
      return await updateFavorite(favoriteId, { folder_id: folderId }, signal);
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError ? err.detail : 'Не удалось переместить материал',
      );
    }
  },
);

export const deleteFavoriteThunk = createAsyncThunk<
  number,
  number,
  { rejectValue: string }
>('favorites/delete', async (favoriteId, { rejectWithValue, signal }) => {
  try {
    await removeFavoriteById(favoriteId, signal);
    return favoriteId;
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось удалить из избранного',
    );
  }
});

export const createFolderThunk = createAsyncThunk<
  FolderResponse,
  FolderCreateRequest,
  { state: RootState; rejectValue: string }
>(
  'favorites/createFolder',
  async (payload, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue('Требуется авторизация');
    }
    try {
      return await createFolder(userId, payload, signal);
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError ? err.detail : 'Не удалось создать папку',
      );
    }
  },
);

export const renameFolderThunk = createAsyncThunk<
  FolderResponse,
  { folderId: number; payload: FolderUpdateRequest },
  { state: RootState; rejectValue: string }
>(
  'favorites/renameFolder',
  async ({ folderId, payload }, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue('Требуется авторизация');
    }
    try {
      return await updateFolder(userId, folderId, payload, signal);
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError ? err.detail : 'Не удалось обновить папку',
      );
    }
  },
);

export const deleteFolderThunk = createAsyncThunk<
  number,
  number,
  { state: RootState; rejectValue: string }
>(
  'favorites/deleteFolder',
  async (folderId, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue('Требуется авторизация');
    }
    try {
      await deleteFolder(userId, folderId, signal);
      return folderId;
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError ? err.detail : 'Не удалось удалить папку',
      );
    }
  },
);

function syncFolderFeedItemIds(
  folders: FolderResponse[],
  item: FavoriteItemResponse,
  mode: 'upsert' | 'remove',
) {
  if (item.target_type !== 'feed_item' || item.feed_item_id === null) {
    return;
  }
  const feedItemId = item.feed_item_id;
  for (const folder of folders) {
    const hasItem = folder.feed_item_ids.includes(feedItemId);
    const shouldHaveItem = mode === 'upsert' && folder.id === item.folder_id;
    if (hasItem && !shouldHaveItem) {
      folder.feed_item_ids = folder.feed_item_ids.filter(
        (id) => id !== feedItemId,
      );
    } else if (!hasItem && shouldHaveItem) {
      folder.feed_item_ids.push(feedItemId);
    }
  }
}

const favoritesSlice = createSlice({
  name: 'favorites',
  initialState,
  reducers: {
    setFavorites(state, action: PayloadAction<FavoriteItemResponse[]>) {
      state.items = action.payload;
      state.loaded = true;
    },
    setFolders(state, action: PayloadAction<FolderResponse[]>) {
      state.folders = action.payload;
      state.foldersLoaded = true;
    },
    removeFavoriteLocal(state, action: PayloadAction<number>) {
      const removed = state.items.find((item) => item.id === action.payload);
      if (removed) {
        syncFolderFeedItemIds(state.folders, removed, 'remove');
      }
      state.items = state.items.filter((item) => item.id !== action.payload);
    },
    restoreFavoriteLocal(state, action: PayloadAction<FavoriteItemResponse>) {
      if (!state.items.some((item) => item.id === action.payload.id)) {
        state.items.unshift(action.payload);
      }
      syncFolderFeedItemIds(state.folders, action.payload, 'upsert');
    },
    removeFolderLocal(state, action: PayloadAction<number>) {
      state.folders = state.folders.filter((f) => f.id !== action.payload);
      state.items = state.items.map((item) =>
        item.folder_id === action.payload
          ? { ...item, folder_id: null, folder_name: null }
          : item,
      );
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(loadFavoritesThunk.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(loadFavoritesThunk.fulfilled, (state, action) => {
        state.loading = false;
        state.items = action.payload;
        state.loaded = true;
      })
      .addCase(loadFavoritesThunk.rejected, (state, action) => {
        state.loading = false;
        if (!action.meta.aborted) {
          state.error = action.payload ?? 'Не удалось загрузить избранное';
        }
      })
      .addCase(loadFoldersThunk.pending, (state) => {
        state.foldersLoading = true;
        state.foldersError = null;
      })
      .addCase(loadFoldersThunk.fulfilled, (state, action) => {
        state.foldersLoading = false;
        state.folders = action.payload;
        state.foldersLoaded = true;
      })
      .addCase(loadFoldersThunk.rejected, (state, action) => {
        state.foldersLoading = false;
        if (!action.meta.aborted) {
          state.foldersError = action.payload ?? 'Не удалось загрузить папки';
        }
      })
      .addCase(createFavoriteThunk.fulfilled, (state, action) => {
        state.items = [
          action.payload,
          ...state.items.filter((item) => item.id !== action.payload.id),
        ];
        syncFolderFeedItemIds(state.folders, action.payload, 'upsert');
      })
      .addCase(moveFavoriteToFolderThunk.fulfilled, (state, action) => {
        const exists = state.items.some((item) => item.id === action.payload.id);
        if (exists) {
          state.items = state.items.map((item) =>
            item.id === action.payload.id ? action.payload : item,
          );
        } else {
          state.items.unshift(action.payload);
        }
        syncFolderFeedItemIds(state.folders, action.payload, 'upsert');
      })
      .addCase(deleteFavoriteThunk.fulfilled, (state, action) => {
        const removed = state.items.find((item) => item.id === action.payload);
        if (removed) {
          syncFolderFeedItemIds(state.folders, removed, 'remove');
        }
        state.items = state.items.filter((item) => item.id !== action.payload);
      })
      .addCase(createFolderThunk.fulfilled, (state, action) => {
        state.folders.push(action.payload);
      })
      .addCase(renameFolderThunk.fulfilled, (state, action) => {
        state.folders = state.folders.map((folder) =>
          folder.id === action.payload.id ? action.payload : folder,
        );
      })
      .addCase(deleteFolderThunk.fulfilled, (state, action) => {
        state.folders = state.folders.filter(
          (folder) => folder.id !== action.payload,
        );
        state.items = state.items.map((item) =>
          item.folder_id === action.payload
            ? { ...item, folder_id: null, folder_name: null }
            : item,
        );
      })
      .addCase(sessionExpired, () => initialState)
      .addCase(logout, () => initialState)
      .addCase(enterDemoMode, () => initialState)
      .addCase(exitDemoMode, () => initialState)
      .addCase(completeGuestOnboardingThunk.fulfilled, () => initialState)
      .addCase(deleteAccountThunk.fulfilled, () => initialState)
      .addCase(logoutThunk.fulfilled, () => initialState)
      .addCase(loginThunk.fulfilled, () => initialState)
      .addCase(registerThunk.fulfilled, () => initialState);
  },
});

export const {
  setFavorites,
  setFolders,
  removeFavoriteLocal,
  restoreFavoriteLocal,
  removeFolderLocal,
} = favoritesSlice.actions;
export default favoritesSlice.reducer;
