import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from '@reduxjs/toolkit';
import { ApiError, isAbortError } from '../api/client';
import {
  deleteDigest,
  fetchDigestDetail,
  fetchDigests,
  fetchDigestSettings,
  generateDigest,
  toggleDigestFavorite,
  updateDigestSettings,
} from '../api/digestsApi';
import type {
  DigestCreateRequest,
  DigestDetailResponse,
  DigestListItem,
  DigestSettingsResponse,
  DigestSettingsUpdateRequest,
  DigestToggleFavoriteRequest,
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
import { deleteFolderThunk, removeFolderLocal } from './favoritesSlice';
import type { RootState } from './index';

export interface DigestsState {
  items: DigestListItem[];
  favoriteItems: DigestListItem[];
  favoritesLoading: boolean;
  favoritesError: string | null;
  favoritesLoaded: boolean;
  detailsById: Record<number, DigestDetailResponse>;
  activeDigest: DigestDetailResponse | null;
  settings: DigestSettingsResponse | null;
  loading: boolean;
  error: string | null;
  generating: boolean;
  generateError: string | null;
}

const initialState: DigestsState = {
  items: [],
  favoriteItems: [],
  favoritesLoading: false,
  favoritesError: null,
  favoritesLoaded: false,
  detailsById: {},
  activeDigest: null,
  settings: null,
  loading: false,
  error: null,
  generating: false,
  generateError: null,
};

export const loadDigestsThunk = createAsyncThunk<
  DigestListItem[],
  { onlyFavorites?: boolean } | undefined,
  { state: RootState; rejectValue: string }
>('digests/loadList', async (arg, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue('Требуется авторизация');
  }
  try {
    return await fetchDigests({
      userId,
      onlyFavorites: arg?.onlyFavorites,
      signal,
    });
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось загрузить дайджесты',
    );
  }
});

export const loadDigestDetailThunk = createAsyncThunk<
  DigestDetailResponse,
  number,
  { state: RootState; rejectValue: string }
>(
  'digests/loadDetail',
  async (digestId, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue('Требуется авторизация');
    }
    try {
      return await fetchDigestDetail(digestId, userId, signal);
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError ? err.detail : 'Не удалось загрузить дайджест',
      );
    }
  },
);

export const generateDigestThunk = createAsyncThunk<
  DigestDetailResponse,
  Omit<DigestCreateRequest, 'user_id'>,
  { state: RootState; rejectValue: string }
>('digests/generate', async (payload, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue('Требуется авторизация');
  }
  try {
    return await generateDigest({ ...payload, user_id: userId }, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось собрать дайджест',
    );
  }
});

export const deleteDigestThunk = createAsyncThunk<
  number,
  number,
  { state: RootState; rejectValue: string }
>('digests/delete', async (digestId, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue('Требуется авторизация');
  }
  try {
    await deleteDigest(digestId, userId, signal);
    return digestId;
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось удалить дайджест',
    );
  }
});

export const loadDigestSettingsThunk = createAsyncThunk<
  DigestSettingsResponse,
  void,
  { state: RootState; rejectValue: string }
>('digests/loadSettings', async (_, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue('Требуется авторизация');
  }
  try {
    return await fetchDigestSettings(userId, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось загрузить настройки',
    );
  }
});

export const saveDigestSettingsThunk = createAsyncThunk<
  DigestSettingsResponse,
  DigestSettingsUpdateRequest,
  { state: RootState; rejectValue: string }
>(
  'digests/saveSettings',
  async (payload, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue('Требуется авторизация');
    }
    try {
      return await updateDigestSettings(userId, payload, signal);
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError ? err.detail : 'Не удалось сохранить настройки',
      );
    }
  },
);

export const toggleDigestFavoriteThunk = createAsyncThunk<
  { id: number; is_favorite: boolean; folder_id?: number | null },
  { digestId: number; body?: DigestToggleFavoriteRequest },
  { state: RootState; rejectValue: string }
>(
  'digests/toggleFavorite',
  async ({ digestId, body }, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue('Требуется авторизация');
    }
    try {
      const res = await toggleDigestFavorite(digestId, userId, body, signal);
      return {
        id: res.id,
        is_favorite: res.is_favorite,
        folder_id: res.folder_id ?? null,
      };
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError ? err.detail : 'Не удалось обновить избранное',
      );
    }
  },
);

function digestDetailToListItem(detail: DigestDetailResponse): DigestListItem {
  return {
    id: detail.id,
    user_id: detail.user_id,
    type: detail.type,
    title: detail.title,
    display_title: detail.display_title,
    topic: detail.topic,
    preview: detail.summary_text,
    teaser: detail.summary_text,
    reading_time_minutes: detail.reading_time_minutes,
    period_start: detail.period_start,
    period_end: detail.period_end,
    items_count: detail.items_count,
    is_favorite: detail.is_favorite,
    folder_id: detail.folder_id ?? null,
    created_at: detail.created_at,
  };
}

const digestsSlice = createSlice({
  name: 'digests',
  initialState,
  reducers: {
    setDigests(state, action: PayloadAction<DigestListItem[]>) {
      state.items = action.payload;
    },
    setFavoriteDigests(state, action: PayloadAction<DigestListItem[]>) {
      state.favoriteItems = action.payload;
      state.favoritesLoaded = true;
    },
    restoreFavoriteDigestLocal(state, action: PayloadAction<DigestListItem>) {
      const incoming = action.payload;
      const exists = state.favoriteItems.some((item) => item.id === incoming.id);
      if (exists) {
        state.favoriteItems = state.favoriteItems.map((item) =>
          item.id === incoming.id ? incoming : item,
        );
      } else {
        state.favoriteItems.unshift(incoming);
      }
      state.items = state.items.map((item) =>
        item.id === incoming.id
          ? {
              ...item,
              is_favorite: incoming.is_favorite,
              folder_id: incoming.folder_id,
            }
          : item,
      );
      const detail = state.detailsById[incoming.id];
      if (detail) {
        detail.is_favorite = incoming.is_favorite;
        detail.folder_id = incoming.folder_id;
      }
      if (state.activeDigest?.id === incoming.id) {
        state.activeDigest.is_favorite = incoming.is_favorite;
        state.activeDigest.folder_id = incoming.folder_id;
      }
    },
    setActiveDigest(
      state,
      action: PayloadAction<DigestDetailResponse | null>,
    ) {
      state.activeDigest = action.payload;
      if (action.payload) {
        state.detailsById[action.payload.id] = action.payload;
      }
    },
    setDigestSettings(state, action: PayloadAction<DigestSettingsResponse>) {
      state.settings = action.payload;
    },
    removeDigestLocal(state, action: PayloadAction<number>) {
      state.items = state.items.filter((item) => item.id !== action.payload);
      state.favoriteItems = state.favoriteItems.filter(
        (item) => item.id !== action.payload,
      );
      delete state.detailsById[action.payload];
      if (state.activeDigest?.id === action.payload) {
        state.activeDigest = null;
      }
    },
    updateDigestFavoriteLocal(
      state,
      action: PayloadAction<{
        id: number;
        isFavorite: boolean;
        folderId?: number | null;
      }>,
    ) {
      const { id, isFavorite, folderId } = action.payload;
      state.items = state.items.map((item) =>
        item.id === id
          ? {
              ...item,
              is_favorite: isFavorite,
              folder_id:
                folderId !== undefined ? folderId : isFavorite ? item.folder_id : null,
            }
          : item,
      );
      if (isFavorite) {
        const existingFav = state.favoriteItems.find((item) => item.id === id);
        if (existingFav) {
          state.favoriteItems = state.favoriteItems.map((item) =>
            item.id === id
              ? {
                  ...item,
                  is_favorite: true,
                  folder_id: folderId !== undefined ? folderId : item.folder_id,
                }
              : item,
          );
        } else {
          const fromList = state.items.find((item) => item.id === id);
          const detailFallback =
            state.detailsById[id] ??
            (state.activeDigest?.id === id ? state.activeDigest : undefined);
          const base =
            fromList ??
            (detailFallback ? digestDetailToListItem(detailFallback) : null);
          if (base) {
            state.favoriteItems.unshift({
              ...base,
              is_favorite: true,
              folder_id: folderId !== undefined ? folderId : base.folder_id,
            });
          }
        }
      } else {
        state.favoriteItems = state.favoriteItems.filter(
          (item) => item.id !== id,
        );
      }
      const detail = state.detailsById[id];
      if (detail) {
        detail.is_favorite = isFavorite;
        if (folderId !== undefined) {
          detail.folder_id = folderId;
        } else if (!isFavorite) {
          detail.folder_id = null;
        }
      }
      if (state.activeDigest?.id === id) {
        state.activeDigest.is_favorite = isFavorite;
        if (folderId !== undefined) {
          state.activeDigest.folder_id = folderId;
        } else if (!isFavorite) {
          state.activeDigest.folder_id = null;
        }
      }
    },
    clearGenerateError(state) {
      state.generateError = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(loadDigestsThunk.pending, (state, action) => {
        if (action.meta.arg?.onlyFavorites) {
          state.favoritesLoading = true;
          state.favoritesError = null;
        } else {
          state.loading = true;
          state.error = null;
        }
      })
      .addCase(loadDigestsThunk.fulfilled, (state, action) => {
        if (action.meta.arg?.onlyFavorites) {
          state.favoritesLoading = false;
          state.favoriteItems = action.payload;
          state.favoritesLoaded = true;
        } else {
          state.loading = false;
          state.items = action.payload;
        }
      })
      .addCase(loadDigestsThunk.rejected, (state, action) => {
        if (action.meta.arg?.onlyFavorites) {
          state.favoritesLoading = false;
          if (!action.meta.aborted) {
            state.favoritesError =
              action.payload ?? 'Не удалось загрузить дайджесты';
          }
        } else {
          state.loading = false;
          if (!action.meta.aborted) {
            state.error = action.payload ?? 'Не удалось загрузить дайджесты';
          }
        }
      })
      .addCase(loadDigestDetailThunk.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(loadDigestDetailThunk.fulfilled, (state, action) => {
        state.loading = false;
        state.activeDigest = action.payload;
        state.detailsById[action.payload.id] = action.payload;
      })
      .addCase(loadDigestDetailThunk.rejected, (state, action) => {
        state.loading = false;
        if (!action.meta.aborted) {
          state.error = action.payload ?? 'Не удалось загрузить дайджест';
        }
      })
      .addCase(generateDigestThunk.pending, (state) => {
        state.generating = true;
        state.generateError = null;
      })
      .addCase(generateDigestThunk.fulfilled, (state, action) => {
        state.generating = false;
        state.activeDigest = action.payload;
        state.detailsById[action.payload.id] = action.payload;
        const listItem = digestDetailToListItem(action.payload);
        state.items = [
          listItem,
          ...state.items.filter((item) => item.id !== listItem.id),
        ];
      })
      .addCase(generateDigestThunk.rejected, (state, action) => {
        state.generating = false;
        if (!action.meta.aborted) {
          state.generateError =
            action.payload ?? 'Не удалось собрать дайджест';
        }
      })
      .addCase(deleteDigestThunk.fulfilled, (state, action) => {
        state.items = state.items.filter((item) => item.id !== action.payload);
        state.favoriteItems = state.favoriteItems.filter(
          (item) => item.id !== action.payload,
        );
        delete state.detailsById[action.payload];
        if (state.activeDigest?.id === action.payload) {
          state.activeDigest = null;
        }
      })
      .addCase(loadDigestSettingsThunk.fulfilled, (state, action) => {
        state.settings = action.payload;
      })
      .addCase(saveDigestSettingsThunk.fulfilled, (state, action) => {
        state.settings = action.payload;
      })
      .addCase(toggleDigestFavoriteThunk.fulfilled, (state, action) => {
        const { id, is_favorite, folder_id } = action.payload;
        state.items = state.items.map((item) =>
          item.id === id ? { ...item, is_favorite, folder_id } : item,
        );
        if (is_favorite) {
          const existingFav = state.favoriteItems.find((item) => item.id === id);
          if (existingFav) {
            state.favoriteItems = state.favoriteItems.map((item) =>
              item.id === id ? { ...item, is_favorite, folder_id } : item,
            );
          } else {
            const fromList = state.items.find((item) => item.id === id);
            const detailFallback =
              state.detailsById[id] ??
              (state.activeDigest?.id === id ? state.activeDigest : undefined);
            const base =
              fromList ??
              (detailFallback ? digestDetailToListItem(detailFallback) : null);
            if (base) {
              state.favoriteItems.unshift({
                ...base,
                is_favorite,
                folder_id,
              });
            }
          }
        } else {
          state.favoriteItems = state.favoriteItems.filter(
            (item) => item.id !== id,
          );
        }
        const detail = state.detailsById[id];
        if (detail) {
          detail.is_favorite = is_favorite;
          detail.folder_id = folder_id;
        }
        if (state.activeDigest?.id === id) {
          state.activeDigest.is_favorite = is_favorite;
          state.activeDigest.folder_id = folder_id;
        }
      })
      .addCase(deleteFolderThunk.fulfilled, (state, action) => {
        const folderId = action.payload;
        state.items = state.items.map((item) =>
          item.folder_id === folderId ? { ...item, folder_id: null } : item,
        );
        state.favoriteItems = state.favoriteItems.map((item) =>
          item.folder_id === folderId ? { ...item, folder_id: null } : item,
        );
        for (const detail of Object.values(state.detailsById)) {
          if (detail.folder_id === folderId) {
            detail.folder_id = null;
          }
        }
        if (state.activeDigest?.folder_id === folderId) {
          state.activeDigest.folder_id = null;
        }
      })
      .addCase(removeFolderLocal, (state, action) => {
        const folderId = action.payload;
        state.items = state.items.map((item) =>
          item.folder_id === folderId ? { ...item, folder_id: null } : item,
        );
        state.favoriteItems = state.favoriteItems.map((item) =>
          item.folder_id === folderId ? { ...item, folder_id: null } : item,
        );
        for (const detail of Object.values(state.detailsById)) {
          if (detail.folder_id === folderId) {
            detail.folder_id = null;
          }
        }
        if (state.activeDigest?.folder_id === folderId) {
          state.activeDigest.folder_id = null;
        }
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
  setDigests,
  setFavoriteDigests,
  restoreFavoriteDigestLocal,
  setActiveDigest,
  setDigestSettings,
  removeDigestLocal,
  updateDigestFavoriteLocal,
  clearGenerateError,
} = digestsSlice.actions;
export default digestsSlice.reducer;
