import { createAsyncThunk, createSlice } from '@reduxjs/toolkit';
import {
  changePassword as changePasswordRequest,
  deleteAccount as deleteAccountRequest,
  fetchCurrentUser,
  login as loginRequest,
  logout as logoutRequest,
  register as registerRequest,
} from '../api/authApi';
import { ApiError, isAbortError } from '../api/client';
import {
  discardGuestDraft,
  migrateGuestDataToAccount,
  type GuestMigrationResult,
} from '../guest/guestMigration';
import {
  clearOfflineFeedCache,
  isGuestOnboarded,
} from '../guest/guestStorage';
import type {
  ChangePasswordRequest,
  LoginRequest,
  RegisterRequest,
  UserSession,
} from '../types/api';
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
export type AuthMode =
  | 'idle'
  | 'loading'
  | 'authenticated'
  | 'guest'
  | 'unauthenticated';

export interface AuthState {
  session: UserSession | null;
  mode: AuthMode;
  initStatus: AuthInitStatus;
  initError: string | null;
  activeInitRequestId: string | null;
  status: 'idle' | 'loading' | 'error';
  error: string | null;
  errorField: LoginField | null;
  partialSignup: boolean;
  sessionNotice: string | null;
  sessionExpiredFlag: boolean;
}

const initialState: AuthState = {
  session: null,
  mode: 'idle',
  initStatus: 'idle',
  initError: null,
  activeInitRequestId: null,
  status: 'idle',
  error: null,
  errorField: null,
  partialSignup: false,
  sessionNotice: null,
  sessionExpiredFlag: false,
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
  clearOfflineFeedCache();
  try {
    const response = await loginRequest(credentials);
    discardGuestDraft();
    return {
      userId: response.user_id,
      email: response.email,
    };
  } catch (err: unknown) {
    return rejectWithValue(mapLoginError(err));
  }
});

export const registerThunk = createAsyncThunk<
  {
    session: UserSession;
    migratedFromGuest: boolean;
    migrationResult: GuestMigrationResult | null;
  },
  RegisterRequest & { migrateGuest?: boolean },
  {
    rejectValue: {
      field?: LoginField;
      message: string;
      status?: number;
      partialSignup?: boolean;
    };
  }
>(
  'auth/register',
  async ({ email, password, migrateGuest = false }, { rejectWithValue, signal }) => {
    clearLegacySessionStorage();
    try {
      await registerRequest({ email, password }, signal);
      let loginRes;
      try {
        loginRes = await loginRequest({ email, password });
      } catch (loginErr: unknown) {
        if (isAbortError(loginErr)) {
          throw loginErr;
        }
        return rejectWithValue({
          partialSignup: true,
          message:
            'Аккаунт создан, но не удалось войти автоматически. Перейдите на страницу входа.',
        });
      }
      const session: UserSession = {
        userId: loginRes.user_id,
        email: loginRes.email,
      };
      let migrationResult: GuestMigrationResult | null = null;
      if (migrateGuest) {
        migrationResult = await migrateGuestDataToAccount(session.userId, signal);
      } else {
        discardGuestDraft();
      }
      return { session, migratedFromGuest: migrateGuest, migrationResult };
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError) {
        if (err.status === 409) {
          return rejectWithValue({
            field: 'email',
            status: 409,
            message: 'Аккаунт с такой почтой уже зарегистрирован',
          });
        }
        return rejectWithValue({
          status: err.status,
          message: err.detail,
        });
      }
      return rejectWithValue({
        message: 'Не удалось создать аккаунт. Попробуйте ещё раз.',
      });
    }
  },
);

export const changePasswordThunk = createAsyncThunk<
  void,
  ChangePasswordRequest,
  { rejectValue: string }
>('auth/changePassword', async (payload, { rejectWithValue, signal }) => {
  try {
    await changePasswordRequest(payload, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) {
      throw err;
    }
    if (err instanceof ApiError) {
      return rejectWithValue(err.detail);
    }
    return rejectWithValue('Не удалось изменить пароль');
  }
});

export const deleteAccountThunk = createAsyncThunk<
  void,
  void,
  { rejectValue: string }
>('auth/deleteAccount', async (_, { rejectWithValue, signal }) => {
  try {
    await deleteAccountRequest(signal);
    clearLegacySessionStorage();
    clearOfflineFeedCache();
    discardGuestDraft();
  } catch (err: unknown) {
    if (isAbortError(err)) {
      throw err;
    }
    if (err instanceof ApiError) {
      return rejectWithValue(err.detail);
    }
    return rejectWithValue('Не удалось удалить аккаунт');
  }
});

export const logoutThunk = createAsyncThunk<
  void,
  void,
  { rejectValue: string }
>('auth/logout', async (_, { rejectWithValue }) => {
  clearLegacySessionStorage();
  clearOfflineFeedCache();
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
    enterGuestMode(state) {
      state.session = null;
      state.mode = 'guest';
      state.initStatus = 'ready';
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.sessionNotice = null;
      state.sessionExpiredFlag = false;
    },
    sessionExpired(state) {
      clearLegacySessionStorage();
      clearOfflineFeedCache();
      state.session = null;
      state.mode = 'unauthenticated';
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.partialSignup = false;
      state.sessionNotice = 'Сессия истекла, войдите снова';
      state.sessionExpiredFlag = true;
    },
    logout(state) {
      clearLegacySessionStorage();
      clearOfflineFeedCache();
      state.session = null;
      state.mode = 'unauthenticated';
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.partialSignup = false;
      state.sessionNotice = null;
      state.sessionExpiredFlag = false;
    },
    clearAuthError(state) {
      state.error = null;
      state.errorField = null;
      state.partialSignup = false;
    },
    clearSessionNotice(state) {
      state.sessionNotice = null;
      state.sessionExpiredFlag = false;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(checkSessionThunk.pending, (state, action) => {
        state.activeInitRequestId = action.meta.requestId;
        state.initStatus = 'loading';
        state.mode = 'loading';
        state.initError = null;
      })
      .addCase(checkSessionThunk.fulfilled, (state, action) => {
        if (state.activeInitRequestId !== action.meta.requestId) {
          return;
        }
        state.activeInitRequestId = null;
        state.session = action.payload;
        state.mode = action.payload
          ? 'authenticated'
          : isGuestOnboarded()
            ? 'guest'
            : 'unauthenticated';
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
          state.mode = 'idle';
          return;
        }
        state.initStatus = 'error';
        state.mode = isGuestOnboarded() ? 'guest' : 'unauthenticated';
        state.initError =
          action.payload ??
          'Не удалось проверить сессию. Проверьте подключение.';
      })
      .addCase(loginThunk.pending, (state) => {
        state.status = 'loading';
        state.error = null;
        state.errorField = null;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
      })
      .addCase(loginThunk.fulfilled, (state, action) => {
        state.status = 'idle';
        state.session = action.payload;
        state.mode = 'authenticated';
        state.initStatus = 'ready';
        state.initError = null;
        state.error = null;
        state.errorField = null;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
      })
      .addCase(loginThunk.rejected, (state, action) => {
        state.status = 'error';
        state.error =
          action.payload?.message ?? 'Не удалось войти. Попробуйте ещё раз.';
        state.errorField = action.payload?.field ?? null;
      })
      .addCase(registerThunk.pending, (state) => {
        state.status = 'loading';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
      })
      .addCase(registerThunk.fulfilled, (state, action) => {
        state.status = 'idle';
        state.session = action.payload.session;
        state.mode = 'authenticated';
        state.initStatus = 'ready';
        state.initError = null;
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
      })
      .addCase(registerThunk.rejected, (state, action) => {
        if (action.meta.aborted) {
          state.status = 'idle';
          return;
        }
        state.status = 'error';
        state.error =
          action.payload?.message ??
          'Не удалось создать аккаунт. Попробуйте ещё раз.';
        state.errorField = action.payload?.field ?? null;
        state.partialSignup = Boolean(action.payload?.partialSignup);
      })
      .addCase(deleteAccountThunk.fulfilled, (state) => {
        clearOfflineFeedCache();
        state.session = null;
        state.mode = 'unauthenticated';
        state.status = 'idle';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
      })
      .addCase(logoutThunk.fulfilled, (state) => {
        clearOfflineFeedCache();
        state.session = null;
        state.mode = 'unauthenticated';
        state.status = 'idle';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
      });
  },
});

export const {
  enterGuestMode,
  sessionExpired,
  logout,
  clearAuthError,
  clearSessionNotice,
} = authSlice.actions;
export default authSlice.reducer;
