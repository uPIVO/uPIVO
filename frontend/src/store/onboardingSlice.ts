import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from '@reduxjs/toolkit';
import { ApiError, isAbortError } from '../api/client';
import {
  completeOnboarding as completeOnboardingRequest,
  fetchInitialRunStatus as fetchInitialRunStatusRequest,
  retryInitialRun as retryInitialRunRequest,
} from '../api/onboardingApi';
import type { InitialRunStatus, InitialRunStatusResponse } from '../types/api';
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

export const INITIAL_RUN_DISMISSED_STORAGE_KEY =
  'upivo_initial_run_dismissed_v1';

export function buildInitialRunDismissKey(
  userId: number,
  run: Pick<InitialRunStatusResponse, 'generation' | 'status'>,
): string {
  return `${userId}:${run.generation}:${run.status}`;
}

export function readDismissedInitialRunKey(): string | null {
  try {
    return localStorage.getItem(INITIAL_RUN_DISMISSED_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function writeDismissedInitialRunKey(key: string): void {
  try {
    localStorage.setItem(INITIAL_RUN_DISMISSED_STORAGE_KEY, key);
  } catch {
    // Игнорируем ошибки доступа к localStorage (приватный режим, квота).
  }
}

export function clearDismissedInitialRunKey(): void {
  try {
    localStorage.removeItem(INITIAL_RUN_DISMISSED_STORAGE_KEY);
  } catch {
    // Игнорируем ошибки доступа к localStorage (приватный режим, квота).
  }
}

export interface InitialRunStreamProgressPayload {
  generation: number;
  status: InitialRunStatus;
  sources_total: number;
  sources_processed: number;
  sources_failed: number;
  items_collected: number;
  items_analyzed: number;
  items_reused: number;
}

export interface OnboardingState {
  run: InitialRunStatusResponse | null;
  fetchStatus: 'idle' | 'loading' | 'succeeded' | 'failed';
  activeFetchRequestId: string | null;
  completing: boolean;
  retrying: boolean;
  error: string | null;
  dismissedKey: string | null;
}

const initialState: OnboardingState = {
  run: null,
  fetchStatus: 'idle',
  activeFetchRequestId: null,
  completing: false,
  retrying: false,
  error: null,
  dismissedKey: readDismissedInitialRunKey(),
};

const activeFetchSignals = new Map<string, AbortSignal>();

function isFetchRequestInFlight(requestId: string | null | undefined): boolean {
  if (!requestId) {
    return false;
  }
  const signal = activeFetchSignals.get(requestId);
  if (signal?.aborted) {
    return false;
  }
  return true;
}

function isOlderGeneration(
  current: InitialRunStatusResponse | null,
  incoming: InitialRunStatusResponse,
): boolean {
  return current !== null && incoming.generation < current.generation;
}

function resetInMemoryState(state: OnboardingState): void {
  state.run = null;
  state.fetchStatus = 'idle';
  state.activeFetchRequestId = null;
  state.completing = false;
  state.retrying = false;
  state.error = null;
}

export const completeOnboardingThunk = createAsyncThunk<
  InitialRunStatusResponse,
  void,
  { state: { onboarding: OnboardingState }; rejectValue: string }
>(
  'onboarding/complete',
  async (_, { rejectWithValue, signal }) => {
    try {
      return await completeOnboardingRequest(signal);
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError) {
        return rejectWithValue(err.detail);
      }
      return rejectWithValue('Не удалось запустить первичную синхронизацию');
    }
  },
  {
    condition: (_, { getState }) => !getState().onboarding.completing,
  },
);

export const fetchInitialRunStatusThunk = createAsyncThunk<
  InitialRunStatusResponse,
  void,
  { state: { onboarding: OnboardingState }; rejectValue: string }
>(
  'onboarding/fetchInitialRunStatus',
  async (_, { rejectWithValue, signal, requestId }) => {
    activeFetchSignals.set(requestId, signal);
    try {
      return await fetchInitialRunStatusRequest(signal);
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError) {
        return rejectWithValue(err.detail);
      }
      return rejectWithValue(
        'Не удалось проверить статус первичной синхронизации',
      );
    } finally {
      activeFetchSignals.delete(requestId);
    }
  },
  {
    condition: (_, { getState }) => {
      const { fetchStatus, activeFetchRequestId } = getState().onboarding;
      if (
        fetchStatus === 'loading' &&
        isFetchRequestInFlight(activeFetchRequestId)
      ) {
        return false;
      }
      return true;
    },
  },
);

export const retryInitialRunThunk = createAsyncThunk<
  InitialRunStatusResponse,
  void,
  { state: { onboarding: OnboardingState }; rejectValue: string }
>(
  'onboarding/retryInitialRun',
  async (_, { rejectWithValue, signal }) => {
    try {
      return await retryInitialRunRequest(signal);
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError) {
        return rejectWithValue(err.detail);
      }
      return rejectWithValue('Не удалось повторить первичную синхронизацию');
    }
  },
  {
    condition: (_, { getState }) => !getState().onboarding.retrying,
  },
);

const onboardingSlice = createSlice({
  name: 'onboarding',
  initialState,
  reducers: {
    applyInitialRunStreamProgress(
      state,
      action: PayloadAction<InitialRunStreamProgressPayload>,
    ) {
      const current = state.run;
      const incoming = action.payload;
      if (!current || !current.is_active) {
        return;
      }
      if (incoming.generation !== current.generation) {
        return;
      }
      if (incoming.status !== 'queued' && incoming.status !== 'running') {
        return;
      }
      const nextStatus =
        current.status === 'running' && incoming.status === 'queued'
          ? current.status
          : incoming.status;
      state.run = {
        ...current,
        status: nextStatus,
        sources_total: Math.max(current.sources_total, incoming.sources_total),
        sources_processed: Math.max(
          current.sources_processed,
          incoming.sources_processed,
        ),
        sources_failed: Math.max(
          current.sources_failed,
          incoming.sources_failed,
        ),
        items_collected: Math.max(
          current.items_collected,
          incoming.items_collected,
        ),
        items_analyzed: Math.max(
          current.items_analyzed,
          incoming.items_analyzed,
        ),
        items_reused: Math.max(current.items_reused, incoming.items_reused),
      };
    },
    dismissInitialRunBanner(state, action: PayloadAction<string>) {
      state.dismissedKey = action.payload;
      writeDismissedInitialRunKey(action.payload);
    },
    clearOnboardingError(state) {
      state.error = null;
    },
    resetOnboardingState(state) {
      resetInMemoryState(state);
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(completeOnboardingThunk.pending, (state) => {
        state.completing = true;
        state.activeFetchRequestId = null;
        if (state.fetchStatus === 'loading') {
          state.fetchStatus = 'idle';
        }
        state.error = null;
      })
      .addCase(completeOnboardingThunk.fulfilled, (state, action) => {
        state.completing = false;
        state.activeFetchRequestId = null;
        if (!isOlderGeneration(state.run, action.payload)) {
          state.run = action.payload;
        }
        state.fetchStatus = 'succeeded';
        state.error = null;
      })
      .addCase(completeOnboardingThunk.rejected, (state, action) => {
        state.completing = false;
        if (action.meta.aborted) {
          return;
        }
        state.error =
          action.payload ?? 'Не удалось запустить первичную синхронизацию';
      })
      .addCase(fetchInitialRunStatusThunk.pending, (state, action) => {
        state.activeFetchRequestId = action.meta.requestId;
        state.fetchStatus = 'loading';
        state.error = null;
      })
      .addCase(fetchInitialRunStatusThunk.fulfilled, (state, action) => {
        if (state.activeFetchRequestId !== action.meta.requestId) {
          return;
        }
        state.activeFetchRequestId = null;
        state.fetchStatus = 'succeeded';
        if (isOlderGeneration(state.run, action.payload)) {
          return;
        }
        state.run = action.payload;
        state.error = null;
      })
      .addCase(fetchInitialRunStatusThunk.rejected, (state, action) => {
        if (state.activeFetchRequestId !== action.meta.requestId) {
          return;
        }
        state.activeFetchRequestId = null;
        if (action.meta.aborted) {
          state.fetchStatus = 'idle';
          return;
        }
        state.fetchStatus = 'failed';
        state.error =
          action.payload ??
          'Не удалось проверить статус первичной синхронизации';
      })
      .addCase(retryInitialRunThunk.pending, (state) => {
        state.retrying = true;
        state.activeFetchRequestId = null;
        if (state.fetchStatus === 'loading') {
          state.fetchStatus = 'idle';
        }
        state.error = null;
      })
      .addCase(retryInitialRunThunk.fulfilled, (state, action) => {
        state.retrying = false;
        state.activeFetchRequestId = null;
        if (!isOlderGeneration(state.run, action.payload)) {
          state.run = action.payload;
        }
        state.fetchStatus = 'succeeded';
        state.error = null;
      })
      .addCase(retryInitialRunThunk.rejected, (state, action) => {
        state.retrying = false;
        if (action.meta.aborted) {
          return;
        }
        state.error =
          action.payload ?? 'Не удалось повторить первичную синхронизацию';
      })
      .addCase(logout, (state) => {
        resetInMemoryState(state);
      })
      .addCase(logoutThunk.fulfilled, (state) => {
        resetInMemoryState(state);
      })
      .addCase(sessionExpired, (state) => {
        resetInMemoryState(state);
      })
      .addCase(enterDemoMode, (state) => {
        resetInMemoryState(state);
      })
      .addCase(exitDemoMode, (state) => {
        resetInMemoryState(state);
      })
      .addCase(completeDeferredRegistrationThunk.fulfilled, (state, action) => {
        state.completing = false;
        state.activeFetchRequestId = null;
        state.run = action.payload.initialRun;
        state.fetchStatus = action.payload.initialRun ? 'succeeded' : 'idle';
        state.error = null;
      })
      .addCase(completeGuestOnboardingThunk.fulfilled, (state, action) => {
        state.completing = false;
        state.activeFetchRequestId = null;
        state.run = action.payload.initialRun;
        state.fetchStatus = 'succeeded';
        state.error = null;
      })
      .addCase(loginThunk.fulfilled, (state) => {
        resetInMemoryState(state);
      })
      .addCase(registerThunk.fulfilled, (state) => {
        resetInMemoryState(state);
      })
      .addCase(deleteAccountThunk.fulfilled, (state) => {
        resetInMemoryState(state);
        state.dismissedKey = null;
        clearDismissedInitialRunKey();
      });
  },
});

export const {
  applyInitialRunStreamProgress,
  dismissInitialRunBanner,
  clearOnboardingError,
  resetOnboardingState,
} = onboardingSlice.actions;

export default onboardingSlice.reducer;
