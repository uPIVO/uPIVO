import { createAsyncThunk, createSlice } from '@reduxjs/toolkit';
import {
  fetchCurrentUser,
  login as loginRequest,
  logout as logoutRequest,
} from '../api/authApi';
import { ApiError, isAbortError } from '../api/client';
import type { LoginRequest, UserSession } from '../types/api';
import {
  mapLoginError,
  type LoginErrorPayload,
  type LoginField,
} from '../utils/authErrors';

export const LEGACY_SESSION_STORAGE_KEY = 'upivo_session';

export function clearLegacySessionStorage(): void {
  try {
    localStorage.removeItem(LEGACY_SESSION_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export type AuthInitStatus = 'idle' | 'loading' | 'ready' | 'error';

export interface AuthState {
  session: UserSession | null;
  initStatus: AuthInitStatus;
  initError: string | null;
  activeInitRequestId: string | null;
  status: 'idle' | 'loading' | 'error';
  error: string | null;
  errorField: LoginField | null;
  sessionNotice: string | null;
}

const initialState: AuthState = {
  session: null,
  initStatus: 'idle',
  initError: null,
  activeInitRequestId: null,
  status: 'idle',
  error: null,
  errorField: null,
  sessionNotice: null,
};

const activeInitSignals = new Map<string, AbortSignal>();

function isInitRequestInFlight(requestId: string | null | undefined): boolean {
  if (!requestId) {
    return false;
  }
  const signal = activeInitSignals.get(requestId);
  if (signal?.aborted) {
    return false;
  }
  return true;
}

export const checkSessionThunk = createAsyncThunk<
  UserSession | null,
  void,
  { state: { auth: AuthState }; rejectValue: string }
>(
  'auth/checkSession',
  async (_, { rejectWithValue, signal, requestId }) => {
    activeInitSignals.set(requestId, signal);
    clearLegacySessionStorage();
    try {
      const user = await fetchCurrentUser(signal);
      return {
        userId: user.user_id,
        email: user.email,
      };
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError && err.status === 401) {
        return null;
      }
      if (err instanceof ApiError) {
        return rejectWithValue(err.detail);
      }
      return rejectWithValue(
        'Не удалось проверить сессию. Проверьте подключение.',
      );
    } finally {
      activeInitSignals.delete(requestId);
    }
  },
  {
    condition: (_, { getState }) => {
      const { initStatus, activeInitRequestId } = getState().auth;
      if (
        initStatus === 'loading' &&
        isInitRequestInFlight(activeInitRequestId)
      ) {
        return false;
      }
      return true;
    },
  },
);

export const loginThunk = createAsyncThunk<
  UserSession,
  LoginRequest,
  { rejectValue: LoginErrorPayload }
>('auth/login', async (credentials, { rejectWithValue }) => {
  clearLegacySessionStorage();
  try {
    const response = await loginRequest(credentials);
    return {
      userId: response.user_id,
      email: response.email,
    };
  } catch (err: unknown) {
    return rejectWithValue(mapLoginError(err));
  }
});

export const logoutThunk = createAsyncThunk<
  void,
  void,
  { rejectValue: string }
>('auth/logout', async (_, { rejectWithValue }) => {
  clearLegacySessionStorage();
  try {
    await logoutRequest();
  } catch (err: unknown) {
    if (err instanceof ApiError) {
      return rejectWithValue(err.detail);
    }
    return rejectWithValue('Не удалось завершить сессию');
  }
});

const authSlice = createSlice({
  name: 'auth',
  initialState,
  reducers: {
    sessionExpired(state) {
      clearLegacySessionStorage();
      state.session = null;
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.sessionNotice = 'Сессия истекла, войдите снова';
    },
    logout(state) {
      clearLegacySessionStorage();
      state.session = null;
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.sessionNotice = null;
    },
    clearAuthError(state) {
      state.error = null;
      state.errorField = null;
    },
    clearSessionNotice(state) {
      state.sessionNotice = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(checkSessionThunk.pending, (state, action) => {
        state.activeInitRequestId = action.meta.requestId;
        state.initStatus = 'loading';
        state.initError = null;
      })
      .addCase(checkSessionThunk.fulfilled, (state, action) => {
        if (state.activeInitRequestId !== action.meta.requestId) {
          return;
        }
        state.activeInitRequestId = null;
        state.session = action.payload;
        state.initStatus = 'ready';
        state.initError = null;
      })
      .addCase(checkSessionThunk.rejected, (state, action) => {
        if (state.activeInitRequestId !== action.meta.requestId) {
          return;
        }
        state.activeInitRequestId = null;
        if (action.meta.aborted) {
          state.initStatus = 'idle';
          return;
        }
        state.initStatus = 'error';
        state.initError =
          action.payload ??
          'Не удалось проверить сессию. Проверьте подключение.';
      })
      .addCase(loginThunk.pending, (state) => {
        state.status = 'loading';
        state.error = null;
        state.errorField = null;
        state.sessionNotice = null;
      })
      .addCase(loginThunk.fulfilled, (state, action) => {
        state.status = 'idle';
        state.session = action.payload;
        state.initStatus = 'ready';
        state.initError = null;
        state.error = null;
        state.errorField = null;
        state.sessionNotice = null;
      })
      .addCase(loginThunk.rejected, (state, action) => {
        state.status = 'error';
        state.error =
          action.payload?.message ?? 'Не удалось войти. Попробуйте ещё раз.';
        state.errorField = action.payload?.field ?? null;
      })
      .addCase(logoutThunk.fulfilled, (state) => {
        state.session = null;
        state.status = 'idle';
        state.error = null;
        state.errorField = null;
        state.sessionNotice = null;
      });
  },
});

export const { sessionExpired, logout, clearAuthError, clearSessionNotice } =
  authSlice.actions;
export default authSlice.reducer;
