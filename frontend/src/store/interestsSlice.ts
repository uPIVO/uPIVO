import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from '@reduxjs/toolkit';
import { ApiError, isAbortError } from '../api/client';
import {
  addInterest,
  deleteInterest,
  fetchInterests,
  updateInterest,
} from '../api/interestsApi';
import type { InterestResponse } from '../types/api';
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

export interface InterestsState {
  items: InterestResponse[];
  loading: boolean;
  error: string | null;
}

const initialState: InterestsState = {
  items: [],
  loading: false,
  error: null,
};

export const loadInterestsThunk = createAsyncThunk<
  InterestResponse[],
  void,
  { state: RootState; rejectValue: string }
>('interests/loadList', async (_, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue('Требуется авторизация');
  }
  try {
    return await fetchInterests(userId, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    return rejectWithValue(
      err instanceof ApiError ? err.detail : 'Не удалось загрузить интересы',
    );
  }
});

export const addInterestThunk = createAsyncThunk<
  InterestResponse,
  string,
  { state: RootState; rejectValue: { message: string; status?: number } }
>('interests/add', async (text, { getState, rejectWithValue, signal }) => {
  const userId = getState().auth.session?.userId;
  if (!userId) {
    return rejectWithValue({ message: 'Требуется авторизация' });
  }
  try {
    return await addInterest(userId, { text }, signal);
  } catch (err: unknown) {
    if (isAbortError(err)) throw err;
    if (err instanceof ApiError) {
      return rejectWithValue({ message: err.detail, status: err.status });
    }
    return rejectWithValue({ message: 'Не удалось добавить интерес' });
  }
});

export const updateInterestThunk = createAsyncThunk<
  InterestResponse,
  { interestId: number; text: string },
  { state: RootState; rejectValue: { message: string; status?: number } }
>(
  'interests/update',
  async ({ interestId, text }, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue({ message: 'Требуется авторизация' });
    }
    try {
      return await updateInterest(userId, interestId, { text }, signal);
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      if (err instanceof ApiError) {
        return rejectWithValue({ message: err.detail, status: err.status });
      }
      return rejectWithValue({ message: 'Не удалось обновить интерес' });
    }
  },
);

export const deleteInterestThunk = createAsyncThunk<
  number,
  number,
  { state: RootState; rejectValue: string }
>(
  'interests/delete',
  async (interestId, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue('Требуется авторизация');
    }
    try {
      await deleteInterest(userId, interestId, signal);
      return interestId;
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError ? err.detail : 'Не удалось удалить интерес',
      );
    }
  },
);

const interestsSlice = createSlice({
  name: 'interests',
  initialState,
  reducers: {
    setInterests(state, action: PayloadAction<InterestResponse[]>) {
      state.items = action.payload;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(loadInterestsThunk.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(loadInterestsThunk.fulfilled, (state, action) => {
        state.loading = false;
        state.items = action.payload;
      })
      .addCase(loadInterestsThunk.rejected, (state, action) => {
        state.loading = false;
        if (!action.meta.aborted) {
          state.error = action.payload ?? 'Не удалось загрузить интересы';
        }
      })
      .addCase(addInterestThunk.fulfilled, (state, action) => {
        state.items.push(action.payload);
      })
      .addCase(updateInterestThunk.fulfilled, (state, action) => {
        state.items = state.items.map((item) =>
          item.id === action.payload.id ? action.payload : item,
        );
      })
      .addCase(deleteInterestThunk.fulfilled, (state, action) => {
        state.items = state.items.filter((item) => item.id !== action.payload);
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

export const { setInterests } = interestsSlice.actions;
export default interestsSlice.reducer;
