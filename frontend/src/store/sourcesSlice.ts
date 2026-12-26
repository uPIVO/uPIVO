import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from '@reduxjs/toolkit';
import { ApiError, isAbortError } from '../api/client';
import {
  addSource,
  batchSyncSources,
  checkSource,
  deleteSource,
  fetchSourceQuota,
  fetchSources,
  updateSource,
} from '../api/sourcesApi';
import type {
  SourceAttachRequest,
  SourceBatchSyncResponse,
  SourceLinkResponse,
  SourceQuotaResponse,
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

export interface SourceQuotaState {
  activeCount: number;
  maxActive: number;
  remaining: number;
}

export const DEFAULT_SOURCE_QUOTA: SourceQuotaState = {
  activeCount: 0,
  maxActive: 20,
  remaining: 20,
};

function recalcQuota(items: SourceLinkResponse[], maxActive: number): SourceQuotaState {
  const activeCount = items.filter((item) => item.enabled).length;
  return {
    activeCount,
    maxActive,
    remaining: Math.max(0, maxActive - activeCount),
  };
}

export interface SourcesState {
  items: SourceLinkResponse[];
  quota: SourceQuotaState;
  loading: boolean;
  error: string | null;
  checkCooldownUntil: Record<number, number>;
}

const initialState: SourcesState = {
  items: [],
  quota: DEFAULT_SOURCE_QUOTA,
  loading: false,
  error: null,
  checkCooldownUntil: {},
};

export const loadSourceQuotaThunk = createAsyncThunk<
  SourceQuotaResponse,
  number,
  { rejectValue: string }
>('sources/loadQuota', async (userId, { rejectWithValue, signal }) => {
  try {
    return await fetchSourceQuota(userId, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось загрузить лимит источников',
    );
  }
});

export interface BatchSyncSourcesThunkArg {
  userId: number;
  attachTokens: string[];
  detachSourceIds: number[];
}

export const batchSyncSourcesThunk = createAsyncThunk<
  SourceBatchSyncResponse,
  BatchSyncSourcesThunkArg,
  { rejectValue: SourceActionError }
>(
  'sources/batchSync',
  async (
    { userId, attachTokens, detachSourceIds },
    { rejectWithValue, signal },
  ) => {
    try {
      return await batchSyncSources(
        userId,
        {
          attach_tokens: attachTokens,
          detach_source_ids: detachSourceIds,
        },
        signal,
      );
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        toSourceActionError(err, 'Не удалось сохранить выбор источников'),
      );
    }
  },
);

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
      state.quota = recalcQuota(state.items, state.quota.maxActive);
    },
    setSourceQuota(state, action: PayloadAction<SourceQuotaState>) {
      state.quota = action.payload;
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
        state.quota = recalcQuota(state.items, state.quota.maxActive);
      })
      .addCase(loadSourcesThunk.rejected, (state, action) => {
        state.loading = false;
        if (!action.meta.aborted) {
          state.error = action.payload ?? 'Не удалось загрузить источники';
        }
      })
      .addCase(loadSourceQuotaThunk.fulfilled, (state, action) => {
        const raw = action.payload;
        if (
          raw &&
          typeof raw.active_count === 'number' &&
          Number.isFinite(raw.active_count) &&
          typeof raw.max_active === 'number' &&
          Number.isFinite(raw.max_active) &&
          raw.max_active > 0
        ) {
          state.quota = {
            activeCount: raw.active_count,
            maxActive: raw.max_active,
            remaining:
              typeof raw.remaining === 'number' && Number.isFinite(raw.remaining)
                ? raw.remaining
                : Math.max(0, raw.max_active - raw.active_count),
          };
        }
      })
      .addCase(batchSyncSourcesThunk.fulfilled, (state, action) => {
        state.error = null;
        const detachedSet = new Set(action.payload.detached_ids);
        const attachedMap = new Map(
          action.payload.attached.map((src) => [src.source_id, src]),
        );
        const nextItems: SourceLinkResponse[] = [];
        for (const item of state.items) {
          if (detachedSet.has(item.source_id)) {
            delete state.checkCooldownUntil[item.source_id];
            continue;
          }
          const updated = attachedMap.get(item.source_id);
          if (updated) {
            nextItems.push(updated);
            attachedMap.delete(item.source_id);
          } else {
            nextItems.push(item);
          }
        }
        for (const added of attachedMap.values()) {
          nextItems.unshift(added);
        }
        state.items = nextItems;
        state.quota = {
          activeCount: action.payload.active_count,
          maxActive: action.payload.max_active,
          remaining: Math.max(
            0,
            action.payload.max_active - action.payload.active_count,
          ),
        };
      })
      .addCase(batchSyncSourcesThunk.rejected, (state, action) => {
        if (!action.meta.aborted) {
          state.error =
            action.payload?.message ?? 'Не удалось сохранить выбор источников';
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
        state.quota = recalcQuota(state.items, state.quota.maxActive);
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
        state.quota = recalcQuota(state.items, state.quota.maxActive);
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
        state.quota = recalcQuota(state.items, state.quota.maxActive);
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

export const { setSources, setSourceQuota, setSourceCooldown } =
  sourcesSlice.actions;
export default sourcesSlice.reducer;
