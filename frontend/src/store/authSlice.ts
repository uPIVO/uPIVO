import { createAsyncThunk, createSlice } from '@reduxjs/toolkit';
import {
  changePassword as changePasswordRequest,
  deleteAccount as deleteAccountRequest,
  fetchCurrentUser,
  login as loginRequest,
  logout as logoutRequest,
  register as registerRequest,
  upgradeGuest as upgradeGuestRequest,
} from '../api/authApi';
import { ApiError, isAbortError } from '../api/client';
import { completeGuestOnboarding as completeGuestOnboardingRequest } from '../api/onboardingApi';
import {
  discardGuestDraft,
  migrateGuestDataToAccount,
  type GuestMigrationResult,
} from '../guest/guestMigration';
import {
  clearGuestState,
  clearLiveGuestHint,
  clearOfflineFeedCache,
  hasLiveGuestHint,
  isDemoModeActive,
  setLiveGuestHint,
  updateGuestState,
} from '../guest/guestStorage';
import type {
  ChangePasswordRequest,
  GuestOnboardingCompleteRequest,
  InitialRunStatusResponse,
  InterestCreateRequest,
  LoginRequest,
  RegisterRequest,
  SourceAttachRequest,
  UserSession,
} from '../types/api';
import {
  mapLoginError,
  type LoginErrorPayload,
  type LoginField,
} from '../utils/authErrors';

export const LEGACY_SESSION_STORAGE_KEY = 'upivo_session';
export const GUEST_EXPIRED_NOTICE =
  'Гостевая сессия истекла — настройте источники заново или войдите в аккаунт';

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
  | 'guest_live'
  | 'demo'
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
  guestExpiredNotice: string | null;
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
  guestExpiredNotice: null,
};

const activeInitSignals = new Map<string, AbortSignal>();
const TRANSIENT_SESSION_STATUSES = new Set([502, 503, 504]);
const CHECK_SESSION_MAX_RETRIES = 2;
const CHECK_SESSION_RETRY_DELAY_MS = 700;

function waitWithAbort(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) {
    return Promise.reject(new DOMException('Aborted', 'AbortError'));
  }
  return new Promise<void>((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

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
      for (let attempt = 0; ; attempt += 1) {
        try {
          const user = await fetchCurrentUser(signal);
          return {
            userId: user.user_id,
            email: user.email,
            isGuest: Boolean(user.is_guest),
            guestUnrestrictedMode: Boolean(user.guest_unrestricted_mode),
          };
        } catch (err: unknown) {
          if (isAbortError(err)) {
            throw err;
          }
          if (
            err instanceof ApiError &&
            TRANSIENT_SESSION_STATUSES.has(err.status) &&
            attempt < CHECK_SESSION_MAX_RETRIES
          ) {
            await waitWithAbort(CHECK_SESSION_RETRY_DELAY_MS, signal);
            continue;
          }
          throw err;
        }
      }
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
    clearLiveGuestHint();
    return {
      userId: response.user_id,
      email: response.email,
      isGuest: Boolean(response.is_guest),
      guestUnrestrictedMode: false,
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
        isGuest: Boolean(loginRes.is_guest),
        guestUnrestrictedMode: false,
      };
      clearLiveGuestHint();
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

export interface CompleteDeferredRegistrationArgs {
  email: string;
  password: string;
  sources: SourceAttachRequest[];
  interests: InterestCreateRequest[];
}

export interface CompleteDeferredRegistrationResult {
  session: UserSession;
  initialRun: InitialRunStatusResponse | null;
}

export interface CompleteDeferredRegistrationReject {
  field?: LoginField;
  message: string;
  status?: number;
  retryAfterSeconds?: number;
}

export const completeDeferredRegistrationThunk = createAsyncThunk<
  CompleteDeferredRegistrationResult,
  CompleteDeferredRegistrationArgs,
  { rejectValue: CompleteDeferredRegistrationReject }
>(
  'auth/completeDeferredRegistration',
  async (payload, { rejectWithValue, signal }) => {
    clearLegacySessionStorage();
    clearOfflineFeedCache();
    try {
      const response = await registerRequest(
        {
          email: payload.email.trim(),
          password: payload.password,
          sources: payload.sources,
          interests: payload.interests,
          complete_onboarding: true,
        },
        signal,
      );
      clearLiveGuestHint();
      discardGuestDraft();
      return {
        session: {
          userId: response.id,
          email: response.email,
          isGuest: Boolean(response.is_guest ?? false),
          guestUnrestrictedMode: false,
        },
        initialRun: response.initial_run ?? null,
      };
    } catch (err: unknown) {
      if (isAbortError(err)) {
        throw err;
      }
      if (err instanceof ApiError) {
        if (err.status === 409) {
          const localizedMessage =
            err.detail === 'Email already registered' || !err.detail
              ? 'Аккаунт с такой почтой уже зарегистрирован'
              : err.detail;
          return rejectWithValue({
            field: 'email',
            status: 409,
            message: localizedMessage,
          });
        }
        return rejectWithValue({
          status: err.status,
          message: err.detail,
          retryAfterSeconds: err.retryAfterSeconds,
        });
      }
      return rejectWithValue({
        message: 'Не удалось создать аккаунт. Попробуйте ещё раз.',
      });
    }
  },
);

export interface CompleteGuestOnboardingReject {
  message: string;
  status?: number;
  code?: string;
  retryAfterSeconds?: number;
}

export const completeGuestOnboardingThunk = createAsyncThunk<
  {
    session: UserSession;
    initialRun: InitialRunStatusResponse;
  },
  GuestOnboardingCompleteRequest,
  { rejectValue: CompleteGuestOnboardingReject }
>('auth/completeGuestOnboarding', async (payload, { rejectWithValue, signal }) => {
  try {
    const response = await completeGuestOnboardingRequest(payload, signal);
    clearGuestState();
    setLiveGuestHint();
    return {
      session: {
        userId: response.user_id,
        email: null,
        isGuest: true,
        guestUnrestrictedMode: Boolean(response.guest_unrestricted_mode),
      },
      initialRun: response.initial_run,
    };
  } catch (err: unknown) {
    if (isAbortError(err)) {
      throw err;
    }
    if (err instanceof ApiError) {
      return rejectWithValue({
        message: err.detail,
        status: err.status,
        code: err.code,
        retryAfterSeconds: err.retryAfterSeconds,
      });
    }
    return rejectWithValue({
      message: 'Не удалось запустить гостевой режим. Попробуйте ещё раз.',
    });
  }
});

export interface UpgradeGuestReject {
  field?: LoginField;
  message: string;
  status?: number;
}

export const upgradeGuestThunk = createAsyncThunk<
  UserSession,
  RegisterRequest,
  { rejectValue: UpgradeGuestReject }
>('auth/upgradeGuest', async (payload, { rejectWithValue, signal }) => {
  try {
    const response = await upgradeGuestRequest(payload, signal);
    clearLiveGuestHint();
    return {
      userId: response.user_id,
      email: response.email,
      isGuest: Boolean(response.is_guest),
      guestUnrestrictedMode: false,
    };
  } catch (err: unknown) {
    if (isAbortError(err)) {
      throw err;
    }
    if (err instanceof ApiError) {
      if (err.status === 409) {
        const localizedMessage =
          err.detail === 'Email already registered' || !err.detail
            ? 'Аккаунт с такой почтой уже зарегистрирован'
            : err.detail;
        return rejectWithValue({
          field: 'email',
          status: 409,
          message: localizedMessage,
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
});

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
    clearLiveGuestHint();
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
  clearLiveGuestHint();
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
    enterDemoMode(state) {
      updateGuestState((current) => ({ ...current, demoMode: true }));
      state.session = null;
      state.mode = 'demo';
      state.initStatus = 'ready';
      state.initError = null;
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.partialSignup = false;
      state.sessionNotice = null;
      state.sessionExpiredFlag = false;
      state.guestExpiredNotice = null;
    },
    exitDemoMode(state) {
      clearGuestState();
      clearOfflineFeedCache();
      state.session = null;
      state.mode = 'unauthenticated';
      state.initStatus = 'ready';
      state.initError = null;
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.partialSignup = false;
      state.sessionNotice = null;
      state.sessionExpiredFlag = false;
      state.guestExpiredNotice = null;
    },
    sessionExpired(state) {
      const wasGuest = state.session?.isGuest === true;
      clearLegacySessionStorage();
      clearOfflineFeedCache();
      if (wasGuest) {
        clearLiveGuestHint();
        clearGuestState();
        state.session = null;
        state.mode = 'unauthenticated';
        state.status = 'idle';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
        state.guestExpiredNotice = GUEST_EXPIRED_NOTICE;
        return;
      }
      state.session = null;
      state.mode = 'unauthenticated';
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.partialSignup = false;
      state.sessionNotice = 'Сессия истекла, войдите снова';
      state.sessionExpiredFlag = true;
      state.guestExpiredNotice = null;
    },
    logout(state) {
      clearLegacySessionStorage();
      clearOfflineFeedCache();
      clearLiveGuestHint();
      state.session = null;
      state.mode = 'unauthenticated';
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.partialSignup = false;
      state.sessionNotice = null;
      state.sessionExpiredFlag = false;
      state.guestExpiredNotice = null;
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
    clearGuestExpiredNotice(state) {
      state.guestExpiredNotice = null;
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
        if (action.payload) {
          if (action.payload.isGuest) {
            state.mode = 'guest_live';
            setLiveGuestHint();
          } else {
            state.mode = 'authenticated';
            clearLiveGuestHint();
          }
          state.guestExpiredNotice = null;
        } else if (hasLiveGuestHint()) {
          clearLiveGuestHint();
          clearOfflineFeedCache();
          clearGuestState();
          state.mode = 'unauthenticated';
          state.guestExpiredNotice = GUEST_EXPIRED_NOTICE;
        } else if (isDemoModeActive()) {
          state.mode = 'demo';
        } else {
          state.mode = 'unauthenticated';
        }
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
        state.mode = isDemoModeActive() ? 'demo' : 'unauthenticated';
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
        state.guestExpiredNotice = null;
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
        state.guestExpiredNotice = null;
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
        state.guestExpiredNotice = null;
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
        state.guestExpiredNotice = null;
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
      .addCase(completeDeferredRegistrationThunk.pending, (state) => {
        state.status = 'loading';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
        state.guestExpiredNotice = null;
      })
      .addCase(completeDeferredRegistrationThunk.fulfilled, (state, action) => {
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
        state.guestExpiredNotice = null;
      })
      .addCase(completeDeferredRegistrationThunk.rejected, (state, action) => {
        if (action.meta.aborted) {
          state.status = 'idle';
          return;
        }
        state.status = 'error';
        state.error =
          action.payload?.message ??
          'Не удалось создать аккаунт. Попробуйте ещё раз.';
        state.errorField = action.payload?.field ?? null;
      })
      .addCase(completeGuestOnboardingThunk.pending, (state) => {
        state.status = 'loading';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
        state.guestExpiredNotice = null;
      })
      .addCase(completeGuestOnboardingThunk.fulfilled, (state, action) => {
        state.status = 'idle';
        state.session = action.payload.session;
        state.mode = 'guest_live';
        state.initStatus = 'ready';
        state.initError = null;
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
        state.guestExpiredNotice = null;
      })
      .addCase(completeGuestOnboardingThunk.rejected, (state, action) => {
        if (action.meta.aborted) {
          state.status = 'idle';
          return;
        }
        state.status = 'error';
        state.error =
          action.payload?.message ??
          'Не удалось запустить гостевой режим. Попробуйте ещё раз.';
      })
      .addCase(upgradeGuestThunk.pending, (state) => {
        state.status = 'loading';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
        state.guestExpiredNotice = null;
      })
      .addCase(upgradeGuestThunk.fulfilled, (state, action) => {
        state.status = 'idle';
        state.session = action.payload;
        state.mode = 'authenticated';
        state.initStatus = 'ready';
        state.initError = null;
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
        state.guestExpiredNotice = null;
      })
      .addCase(upgradeGuestThunk.rejected, (state, action) => {
        if (action.meta.aborted) {
          state.status = 'idle';
          return;
        }
        state.status = 'error';
        state.error =
          action.payload?.message ??
          'Не удалось создать аккаунт. Попробуйте ещё раз.';
        state.errorField = action.payload?.field ?? null;
      })
      .addCase(deleteAccountThunk.fulfilled, (state) => {
        clearOfflineFeedCache();
        clearLiveGuestHint();
        state.session = null;
        state.mode = 'unauthenticated';
        state.status = 'idle';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
        state.guestExpiredNotice = null;
      })
      .addCase(logoutThunk.fulfilled, (state) => {
        clearOfflineFeedCache();
        clearLiveGuestHint();
        state.session = null;
        state.mode = 'unauthenticated';
        state.status = 'idle';
        state.error = null;
        state.errorField = null;
        state.partialSignup = false;
        state.sessionNotice = null;
        state.sessionExpiredFlag = false;
        state.guestExpiredNotice = null;
      });
  },
});

export const {
  enterDemoMode,
  exitDemoMode,
  sessionExpired,
  logout,
  clearAuthError,
  clearSessionNotice,
  clearGuestExpiredNotice,
} = authSlice.actions;
export default authSlice.reducer;
