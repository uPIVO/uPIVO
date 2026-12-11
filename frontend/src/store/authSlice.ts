import { createAsyncThunk, createSlice } from '@reduxjs/toolkit';
import { login as loginRequest } from '../api/authApi';
import type { LoginRequest, UserSession } from '../types/api';
import {
  mapLoginError,
  type LoginErrorPayload,
  type LoginField,
} from '../utils/authErrors';

export const SESSION_STORAGE_KEY = 'upivo_session';

export function loadStoredSession(): UserSession | null {
  try {
    const raw = localStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as Partial<UserSession>;
    if (
      typeof parsed.token === 'string' &&
      parsed.token.length > 0 &&
      typeof parsed.userId === 'number' &&
      typeof parsed.email === 'string'
    ) {
      return {
        token: parsed.token,
        userId: parsed.userId,
        email: parsed.email,
      };
    }
  } catch {
    // Ignore corrupted storage data
  }
  return null;
}

export function saveStoredSession(session: UserSession): void {
  try {
    localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
  } catch {
    // Ignore storage quota errors
  }
}

export function clearStoredSession(): void {
  try {
    localStorage.removeItem(SESSION_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export interface AuthState {
  session: UserSession | null;
  status: 'idle' | 'loading' | 'error';
  error: string | null;
  errorField: LoginField | null;
  sessionNotice: string | null;
}

const initialState: AuthState = {
  session: loadStoredSession(),
  status: 'idle',
  error: null,
  errorField: null,
  sessionNotice: null,
};

export const loginThunk = createAsyncThunk<
  UserSession,
  LoginRequest,
  { rejectValue: LoginErrorPayload }
>('auth/login', async (credentials, { rejectWithValue }) => {
  try {
    const response = await loginRequest(credentials);
    const session: UserSession = {
      token: response.token,
      userId: response.user_id,
      email: response.email,
    };
    saveStoredSession(session);
    return session;
  } catch (err) {
    return rejectWithValue(mapLoginError(err));
  }
});

const authSlice = createSlice({
  name: 'auth',
  initialState,
  reducers: {
    sessionExpired(state) {
      clearStoredSession();
      state.session = null;
      state.status = 'idle';
      state.error = null;
      state.errorField = null;
      state.sessionNotice = 'Сессия истекла, войдите снова';
    },
    logout(state) {
      clearStoredSession();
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
      .addCase(loginThunk.pending, (state) => {
        state.status = 'loading';
        state.error = null;
        state.errorField = null;
        state.sessionNotice = null;
      })
      .addCase(loginThunk.fulfilled, (state, action) => {
        state.status = 'idle';
        state.session = action.payload;
        state.error = null;
        state.errorField = null;
        state.sessionNotice = null;
      })
      .addCase(loginThunk.rejected, (state, action) => {
        state.status = 'error';
        state.error =
          action.payload?.message ?? 'Не удалось войти. Попробуйте ещё раз.';
        state.errorField = action.payload?.field ?? null;
      });
  },
});

export const { sessionExpired, logout, clearAuthError, clearSessionNotice } =
  authSlice.actions;
export default authSlice.reducer;
