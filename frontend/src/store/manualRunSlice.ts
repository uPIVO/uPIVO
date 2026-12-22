import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from '@reduxjs/toolkit';
import { ApiError, isAbortError } from '../api/client';
import {
  fetchManualRunStatus as fetchManualRunStatusRequest,
  triggerManualRun as triggerManualRunRequest,
  type ManualRunActiveSource,
  type ManualRunBlockReason,
  type ManualRunStatus,
  type ManualRunStatusResponse,
} from '../api/manualRunApi';
import {
  checkSessionThunk,
  completeGuestOnboardingThunk,
  deleteAccountThunk,
  enterDemoMode,
  exitDemoMode,
  loginThunk,
  logout,
  logoutThunk,
  registerThunk,
  sessionExpired,
  upgradeGuestThunk,
} from './authSlice';

export const MANUAL_RUN_LAST_SEEN_STORAGE_KEY = 'upivo_manual_run_last_seen_v1';

const BLOCK_REASONS: readonly ManualRunBlockReason[] = [
  'active_run',
  'no_active_sources',
  'daily_limit',
  'cooldown',
];

function isManualRunBlockReason(
  value: string | undefined,
): value is ManualRunBlockReason {
  return (
    value !== undefined &&
    (BLOCK_REASONS as readonly string[]).includes(value)
  );
}

export function readManualRunLastSeenMap(): Record<string, number> {
  try {
    const raw = localStorage.getItem(MANUAL_RUN_LAST_SEEN_STORAGE_KEY);
    if (!raw) {
      return {};
    }
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
      return {};
    }
    const result: Record<string, number> = {};
    for (const [key, value] of Object.entries(parsed)) {
      if (
        typeof value === 'number' &&
        Number.isInteger(value) &&
        value > 0
      ) {
        result[key] = value;
      }
    }
    return result;
  } catch {
    return {};
  }
}

function writeManualRunLastSeenMap(map: Record<string, number>): void {
  try {
    localStorage.setItem(MANUAL_RUN_LAST_SEEN_STORAGE_KEY, JSON.stringify(map));
  } catch {
    // Игнорируем ошибки доступа к localStorage (приватный режим, квота).
  }
}

export function readManualRunLastSeenRunId(userId: number): number | null {
  const map = readManualRunLastSeenMap();
  return map[String(userId)] ?? null;
}

export function writeManualRunLastSeenRunId(
  userId: number,
  runId: number,
): void {
  if (!Number.isInteger(runId) || runId <= 0) {
    return;
  }
  const map = readManualRunLastSeenMap();
  const key = String(userId);
  const current = map[key] ?? 0;
  if (runId <= current) {
    return;
  }
  map[key] = runId;
  writeManualRunLastSeenMap(map);
}

export function removeManualRunLastSeenRunId(userId: number): void {
  const map = readManualRunLastSeenMap();
  const key = String(userId);
  if (!(key in map)) {
    return;
  }
  delete map[key];
  writeManualRunLastSeenMap(map);
}

export interface ManualRunTriggerError {
  detail: string;
  status?: number;
  blockReason?: ManualRunBlockReason;
  activeRunSource?: ManualRunActiveSource | null;
  cooldownUntil?: string | null;
  dailyRunsUsed?: number;
  dailyRunsLimit?: number;
  dailyRunsRemaining?: number;
  dailyQuotaResetsAt?: string | null;
  retryAfterSeconds?: number;
}

export interface ManualRunStreamProgressPayload {
  run_id: number;
  status: ManualRunStatus;
  sources_total: number;
  sources_processed: number;
  sources_failed: number;
  items_collected: number;
  items_analyzed: number;
  items_reused: number;
}

export interface ManualRunState {
  status: ManualRunStatusResponse | null;
  fetchStatus: 'idle' | 'loading' | 'succeeded' | 'failed';
  activeFetchRequestId: string | null;
  triggering: boolean;
  error: string | null;
  activeUserId: number | null;
  lastSeenRunIdByUser: Record<string, number>;
}

const initialState: ManualRunState = {
  status: null,
  fetchStatus: 'idle',
  activeFetchRequestId: null,
  triggering: false,
  error: null,
  activeUserId: null,
  lastSeenRunIdByUser: readManualRunLastSeenMap(),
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

function resetInMemoryState(state: ManualRunState): void {
  state.status = null;
  state.fetchStatus = 'idle';
  state.activeFetchRequestId = null;
  state.triggering = false;
  state.error = null;
  state.activeUserId = null;
}

function syncStatusFromTriggerError(
  state: ManualRunState,
  payload: ManualRunTriggerError,
): void {
  if (!payload.blockReason) {
    return;
  }
  if (state.status) {
    state.status = {
      ...state.status,
      can_run: false,
      block_reason: payload.blockReason,
      active_run_source:
        payload.activeRunSource !== undefined
          ? payload.activeRunSource
          : payload.blockReason === 'active_run'
            ? state.status.active_run_source
            : null,
      cooldown_until:
        payload.cooldownUntil !== undefined
          ? payload.cooldownUntil
          : state.status.cooldown_until,
      cooldown_remaining_seconds:
        payload.blockReason === 'cooldown' &&
        payload.retryAfterSeconds !== undefined
          ? payload.retryAfterSeconds
          : state.status.cooldown_remaining_seconds,
      daily_runs_used: payload.dailyRunsUsed ?? state.status.daily_runs_used,
      daily_runs_limit: payload.dailyRunsLimit ?? state.status.daily_runs_limit,
      daily_runs_remaining:
        payload.dailyRunsRemaining ?? state.status.daily_runs_remaining,
      daily_quota_resets_at:
        payload.dailyQuotaResetsAt !== undefined
          ? payload.dailyQuotaResetsAt
          : state.status.daily_quota_resets_at,
    };
    return;
  }

  if (
    payload.dailyRunsUsed !== undefined &&
    payload.dailyRunsLimit !== undefined &&
    payload.dailyRunsRemaining !== undefined &&
    payload.dailyQuotaResetsAt !== undefined
  ) {
    state.status = {
      can_run: false,
      block_reason: payload.blockReason,
      active_run_source: payload.activeRunSource ?? null,
      cooldown_seconds: 900,
      cooldown_until: payload.cooldownUntil ?? null,
      cooldown_remaining_seconds:
        payload.blockReason === 'cooldown'
          ? (payload.retryAfterSeconds ?? 0)
          : 0,
      daily_runs_used: payload.dailyRunsUsed,
      daily_runs_limit: payload.dailyRunsLimit,
      daily_runs_remaining: payload.dailyRunsRemaining,
      daily_quota_resets_at: payload.dailyQuotaResetsAt,
      last_run: null,
    };
  }
}

export const fetchManualRunStatusThunk = createAsyncThunk<
  ManualRunStatusResponse,
  void,
  { state: { manualRun: ManualRunState }; rejectValue: string }
>(
  'manualRun/fetchStatus',
  async (_, { rejectWithValue, signal, requestId }) => {
    activeFetchSignals.set(requestId, signal);
    try {
      return await fetchManualRunStatusRequest(signal);
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError) {
        return rejectWithValue(err.detail);
      }
      return rejectWithValue('Не удалось проверить статус обновления ленты');
    } finally {
      activeFetchSignals.delete(requestId);
    }
  },
  {
    condition: (_, { getState }) => {
      const { fetchStatus, activeFetchRequestId } = getState().manualRun;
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

export const triggerManualRunThunk = createAsyncThunk<
  ManualRunStatusResponse,
  void,
  { state: { manualRun: ManualRunState }; rejectValue: ManualRunTriggerError }
>(
  'manualRun/trigger',
  async (_, { rejectWithValue, signal }) => {
    try {
      return await triggerManualRunRequest(signal);
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError) {
        const rawBlockReason = err.blockReason ?? err.code;
        return rejectWithValue({
          detail: err.detail,
          status: err.status,
          blockReason: isManualRunBlockReason(rawBlockReason)
            ? rawBlockReason
            : undefined,
          activeRunSource: err.activeRunSource,
          cooldownUntil: err.cooldownUntil,
          dailyRunsUsed: err.dailyRunsUsed,
          dailyRunsLimit: err.dailyRunsLimit,
          dailyRunsRemaining: err.dailyRunsRemaining,
          dailyQuotaResetsAt: err.dailyQuotaResetsAt,
          retryAfterSeconds: err.retryAfterSeconds,
        });
      }
      return rejectWithValue({
        detail: 'Не удалось запустить обновление ленты',
      });
    }
  },
  {
    condition: (_, { getState }) => !getState().manualRun.triggering,
  },
);

const manualRunSlice = createSlice({
  name: 'manualRun',
  initialState,
  reducers: {
    applyManualRunStreamProgress(
      state,
      action: PayloadAction<ManualRunStreamProgressPayload>,
    ) {
      const lastRun = state.status?.last_run;
      const incoming = action.payload;
      if (!state.status || !lastRun || !lastRun.is_active) {
        return;
      }
      if (incoming.run_id !== lastRun.id) {
        return;
      }
      if (incoming.status !== 'queued' && incoming.status !== 'running') {
        return;
      }
      const nextStatus =
        lastRun.status === 'running' && incoming.status === 'queued'
          ? lastRun.status
          : incoming.status;
      state.status = {
        ...state.status,
        last_run: {
          ...lastRun,
          status: nextStatus,
          sources_total: Math.max(
            lastRun.sources_total,
            incoming.sources_total,
          ),
          sources_processed: Math.max(
            lastRun.sources_processed,
            incoming.sources_processed,
          ),
          sources_failed: Math.max(
            lastRun.sources_failed,
            incoming.sources_failed,
          ),
          items_collected: Math.max(
            lastRun.items_collected,
            incoming.items_collected,
          ),
          items_analyzed: Math.max(
            lastRun.items_analyzed,
            incoming.items_analyzed,
          ),
          items_reused: Math.max(lastRun.items_reused, incoming.items_reused),
        },
      };
    },
    markManualRunSeen(
      state,
      action: PayloadAction<{ userId: number; runId: number }>,
    ) {
      const { userId, runId } = action.payload;
      if (!Number.isInteger(runId) || runId <= 0) {
        return;
      }
      const key = String(userId);
      const current = state.lastSeenRunIdByUser[key] ?? 0;
      if (runId <= current) {
        return;
      }
      state.activeUserId = userId;
      state.lastSeenRunIdByUser[key] = runId;
      writeManualRunLastSeenRunId(userId, runId);
    },
    clearManualRunError(state) {
      state.error = null;
    },
    resetManualRunState(state) {
      resetInMemoryState(state);
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchManualRunStatusThunk.pending, (state, action) => {
        state.activeFetchRequestId = action.meta.requestId;
        state.fetchStatus = 'loading';
        state.error = null;
      })
      .addCase(fetchManualRunStatusThunk.fulfilled, (state, action) => {
        if (state.activeFetchRequestId !== action.meta.requestId) {
          return;
        }
        state.activeFetchRequestId = null;
        state.fetchStatus = 'succeeded';
        state.status = action.payload;
        state.error = null;
      })
      .addCase(fetchManualRunStatusThunk.rejected, (state, action) => {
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
          action.payload ?? 'Не удалось проверить статус обновления ленты';
      })
      .addCase(triggerManualRunThunk.pending, (state) => {
        state.triggering = true;
        state.activeFetchRequestId = null;
        if (state.fetchStatus === 'loading') {
          state.fetchStatus = 'idle';
        }
        state.error = null;
      })
      .addCase(triggerManualRunThunk.fulfilled, (state, action) => {
        state.triggering = false;
        state.activeFetchRequestId = null;
        state.fetchStatus = 'succeeded';
        state.status = action.payload;
        state.error = null;
      })
      .addCase(triggerManualRunThunk.rejected, (state, action) => {
        state.triggering = false;
        if (action.meta.aborted) {
          return;
        }
        const payload = action.payload;
        if (payload) {
          syncStatusFromTriggerError(state, payload);
          state.error = payload.detail;
        } else {
          state.error = 'Не удалось запустить обновление ленты';
        }
      })
      .addCase(checkSessionThunk.fulfilled, (state, action) => {
        const session = action.payload;
        const canUseManualRun =
          session !== null &&
          (!session.isGuest || session.guestUnrestrictedMode === true);
        if (canUseManualRun) {
          if (
            state.activeUserId !== null &&
            state.activeUserId !== session.userId
          ) {
            resetInMemoryState(state);
          }
          state.activeUserId = session.userId;
          state.lastSeenRunIdByUser = readManualRunLastSeenMap();
        } else {
          resetInMemoryState(state);
        }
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
      .addCase(completeGuestOnboardingThunk.fulfilled, (state, action) => {
        resetInMemoryState(state);
        if (action.payload.session.guestUnrestrictedMode === true) {
          state.activeUserId = action.payload.session.userId;
          state.lastSeenRunIdByUser = readManualRunLastSeenMap();
        }
      })
      .addCase(upgradeGuestThunk.fulfilled, (state, action) => {
        resetInMemoryState(state);
        state.activeUserId = action.payload.userId;
        state.lastSeenRunIdByUser = readManualRunLastSeenMap();
      })
      .addCase(loginThunk.fulfilled, (state, action) => {
        resetInMemoryState(state);
        state.activeUserId = action.payload.userId;
        state.lastSeenRunIdByUser = readManualRunLastSeenMap();
      })
      .addCase(registerThunk.fulfilled, (state, action) => {
        resetInMemoryState(state);
        state.activeUserId = action.payload.session.userId;
        state.lastSeenRunIdByUser = readManualRunLastSeenMap();
      })
      .addCase(deleteAccountThunk.fulfilled, (state) => {
        const deletedUserId = state.activeUserId;
        resetInMemoryState(state);
        if (deletedUserId !== null) {
          const key = String(deletedUserId);
          delete state.lastSeenRunIdByUser[key];
          removeManualRunLastSeenRunId(deletedUserId);
        }
      });
  },
});

export const {
  applyManualRunStreamProgress,
  markManualRunSeen,
  clearManualRunError,
  resetManualRunState,
} = manualRunSlice.actions;

interface WithManualRunState {
  manualRun: ManualRunState;
}

export const selectManualRunStatus = (state: WithManualRunState) =>
  state.manualRun.status;
export const selectManualRunFetchStatus = (state: WithManualRunState) =>
  state.manualRun.fetchStatus;
export const selectManualRunTriggering = (state: WithManualRunState) =>
  state.manualRun.triggering;
export const selectManualRunError = (state: WithManualRunState) =>
  state.manualRun.error;
export const selectManualRunLastSeenMap = (state: WithManualRunState) =>
  state.manualRun.lastSeenRunIdByUser;
export const selectIsManualRunActive = (state: WithManualRunState): boolean =>
  Boolean(state.manualRun.status?.last_run?.is_active);

export default manualRunSlice.reducer;
