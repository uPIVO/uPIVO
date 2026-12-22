import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from '@reduxjs/toolkit';
import { ApiError, isAbortError } from '../api/client';
import {
  addSource,
  checkSource,
  deleteSource,
  fetchSources,
  updateSource,
} from '../api/sourcesApi';
import type {
  SourceAttachRequest,
  SourceLinkResponse,
  SourceUpdateRequest,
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

export interface SourceActionError {
  message: string;
  status?: number;
  code?: string;
  existingSourceId?: number;
  existingEnabled?: boolean;
  retryAfterSeconds?: number;
}

function toSourceActionError(
  err: unknown,
  fallbackMessage: string,
): SourceActionError {
  if (err instanceof ApiError) {
    return {
      message: err.detail,
      status: err.status,
      code: err.code,
      existingSourceId: err.existingSourceId,
      existingEnabled: err.existingEnabled,
      retryAfterSeconds: err.retryAfterSeconds,
    };
  }
  return { message: fallbackMessage };
}

export interface SourcesState {
  items: SourceLinkResponse[];
  loading: boolean;
  error: string | null;
  checkCooldownUntil: Record<number, number>;
}

const initialState: SourcesState = {
  items: [],
  loading: false,
  error: null,
  checkCooldownUntil: {},
};

export const loadSourcesThunk = createAsyncThunk<
  SourceLinkResponse[],
  void,
  { state: RootState; rejectValue: string }
>('sources/loadList', async (_, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue('Требуется авторизация');
  }
  try {
    return await fetchSources(userId, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось загрузить источники',
    );
  }
});

export const addSourceThunk = createAsyncThunk<
  SourceLinkResponse,
  SourceAttachRequest,
  { state: RootState; rejectValue: SourceActionError }
>('sources/add', async (payload, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue({ message: 'Требуется авторизация', status: 401 });
  }
  try {
    return await addSource(userId, payload, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      toSourceActionError(err, 'Не удалось добавить источник'),
    );
  }
});

export const updateSourceThunk = createAsyncThunk<
  SourceLinkResponse,
  { sourceId: number; payload: SourceUpdateRequest },
  { state: RootState; rejectValue: SourceActionError }
>(
  'sources/update',
  async ({ sourceId, payload }, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue({ message: 'Требуется авторизация', status: 401 });
    }
    try {
      return await updateSource(userId, sourceId, payload, signal);
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        toSourceActionError(err, 'Не удалось обновить источник'),
      );
    }
  },
);

export const deleteSourceThunk = createAsyncThunk<
  number,
  number,
  { state: RootState; rejectValue: string }
>('sources/delete', async (sourceId, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue('Требуется авторизация');
  }
  try {
    await deleteSource(userId, sourceId, signal);
    return sourceId;
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось удалить источник',
    );
  }
});

export const checkSourceThunk = createAsyncThunk<
  { source: SourceLinkResponse; cooldownUntil: number },
  number,
  {
    state: RootState;
    rejectValue: { message: string; retryAfterSeconds?: number; sourceId: number };
  }
>('sources/check', async (sourceId, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue({ message: 'Требуется авторизация', sourceId });
  }
  try {
    const source = await checkSource(userId, sourceId, signal);
    return {
      source,
      cooldownUntil: Date.now() + 60 * 1000,
    };
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    if (err instanceof ApiError) {
      return rejectWithValue({
        message: err.detail,
        retryAfterSeconds: err.retryAfterSeconds,
        sourceId,
      });
    }
    return rejectWithValue({
      message: 'Не удалось проверить источник',
      sourceId,
    });
  }
});

const sourcesSlice = createSlice({
  name: 'sources',
  initialState,
  reducers: {
    setSources(state, action: PayloadAction<SourceLinkResponse[]>) {
      state.items = action.payload;
    },
    setSourceCooldown(
      state,
      action: PayloadAction<{ sourceId: number; untilMs: number }>,
    ) {
      state.checkCooldownUntil[action.payload.sourceId] = action.payload.untilMs;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(loadSourcesThunk.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(loadSourcesThunk.fulfilled, (state, action) => {
        state.loading = false;
        state.items = action.payload;
      })
      .addCase(loadSourcesThunk.rejected, (state, action) => {
        state.loading = false;
        if (!action.meta.aborted) {
          state.error = action.payload ?? 'Не удалось загрузить источники';
        }
      })
      .addCase(addSourceThunk.fulfilled, (state, action) => {
        state.error = null;
        state.items = [
          action.payload,
          ...state.items.filter(
            (item) => item.source_id !== action.payload.source_id,
          ),
        ];
      })
      .addCase(addSourceThunk.rejected, (state, action) => {
        if (!action.meta.aborted) {
          state.error = action.payload?.message ?? 'Не удалось добавить источник';
        }
      })
      .addCase(updateSourceThunk.fulfilled, (state, action) => {
        state.error = null;
        const prevSourceId = action.meta.arg.sourceId;
        const nextSource = action.payload;
        let replaced = false;
        const nextItems: SourceLinkResponse[] = [];
        for (const item of state.items) {
          const isMatch =
            item.source_id === prevSourceId ||
            item.source_id === nextSource.source_id ||
            item.id === nextSource.id;
          if (isMatch) {
            if (!replaced) {
              nextItems.push(nextSource);
              replaced = true;
            }
          } else {
            nextItems.push(item);
          }
        }
        if (!replaced) {
          nextItems.unshift(nextSource);
        }
        state.items = nextItems;
        if (prevSourceId !== nextSource.source_id) {
          delete state.checkCooldownUntil[prevSourceId];
        }
      })
      .addCase(updateSourceThunk.rejected, (state, action) => {
        if (!action.meta.aborted) {
          state.error = action.payload?.message ?? 'Не удалось обновить источник';
        }
      })
      .addCase(deleteSourceThunk.fulfilled, (state, action) => {
        state.items = state.items.filter(
          (item) => item.source_id !== action.payload,
        );
        delete state.checkCooldownUntil[action.payload];
      })
      .addCase(checkSourceThunk.fulfilled, (state, action) => {
        const { source, cooldownUntil } = action.payload;
        state.items = state.items.map((item) =>
          item.source_id === source.source_id ? source : item,
        );
        state.checkCooldownUntil[source.source_id] = cooldownUntil;
      })
      .addCase(checkSourceThunk.rejected, (state, action) => {
        if (action.payload?.retryAfterSeconds) {
          state.checkCooldownUntil[action.payload.sourceId] =
            Date.now() + action.payload.retryAfterSeconds * 1000;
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

export const { setSources, setSourceCooldown } = sourcesSlice.actions;
export default sourcesSlice.reducer;
