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
  fetchInterestsRecalculationStatus,
  replaceInterests,
  updateInterest,
} from '../api/interestsApi';
import type {
  InterestReplaceResponse,
  InterestResponse,
  InterestsRecalculationStatusResponse,
} from '../types/api';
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
import type { RootState } from './index';

export interface InterestsState {
  items: InterestResponse[];
  loading: boolean;
  error: string | null;
  recalculation: InterestsRecalculationStatusResponse | null;
  recalculationFetchStatus: 'idle' | 'loading' | 'succeeded' | 'failed';
}

const initialState: InterestsState = {
  items: [],
  loading: false,
  error: null,
  recalculation: null,
  recalculationFetchStatus: 'idle',
};

const isValidRecalculationResponse = (
  value: unknown,
): value is InterestsRecalculationStatusResponse =>
  typeof value === 'object' &&
  value !== null &&
  !Array.isArray(value) &&
  typeof (value as { status?: unknown }).status === 'string';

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

export const replaceInterestsThunk = createAsyncThunk<
  InterestReplaceResponse,
  string[],
  { state: RootState; rejectValue: { message: string; status?: number } }
>(
  'interests/replace',
  async (texts, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue({ message: 'Требуется авторизация' });
    }
    try {
      return await replaceInterests(
        userId,
        { interests: texts.map((text) => ({ text })) },
        signal,
      );
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      if (err instanceof ApiError) {
        return rejectWithValue({ message: err.detail, status: err.status });
      }
      return rejectWithValue({ message: 'Не удалось сохранить интересы' });
    }
  },
);

export const fetchInterestsRecalculationStatusThunk = createAsyncThunk<
  InterestsRecalculationStatusResponse | null,
  void,
  { state: RootState; rejectValue: string }
>(
  'interests/fetchRecalculationStatus',
  async (_, { getState, rejectWithValue, signal }) => {
    const userId = getState().auth.session?.userId;
    if (!userId) {
      return rejectWithValue('Требуется авторизация');
    }
    try {
      const response = await fetchInterestsRecalculationStatus(userId, signal);
      return isValidRecalculationResponse(response) ? response : null;
    } catch (err: unknown) {
      if (isAbortError(err)) throw err;
      return rejectWithValue(
        err instanceof ApiError
          ? err.detail
          : 'Не удалось проверить статус пересчёта интересов',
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
    setInterestsRecalculation(
      state,
      action: PayloadAction<InterestsRecalculationStatusResponse | null>,
    ) {
      state.recalculation = action.payload;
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
      .addCase(replaceInterestsThunk.fulfilled, (state, action) => {
        state.items = action.payload.interests;
        state.recalculation = action.payload.recalculation;
        state.recalculationFetchStatus = 'succeeded';
        state.error = null;
      })
      .addCase(fetchInterestsRecalculationStatusThunk.pending, (state) => {
        state.recalculationFetchStatus = 'loading';
      })
      .addCase(
        fetchInterestsRecalculationStatusThunk.fulfilled,
        (state, action) => {
          state.recalculationFetchStatus = 'succeeded';
          const incoming = action.payload;
          if (!incoming) {
            return;
          }
          if (
            state.recalculation &&
            incoming.generation > 0 &&
            state.recalculation.generation > 0 &&
            incoming.generation < state.recalculation.generation
          ) {
            return;
          }
          state.recalculation = incoming;
        },
      )
      .addCase(
        fetchInterestsRecalculationStatusThunk.rejected,
        (state, action) => {
          state.recalculationFetchStatus = action.meta.aborted
            ? 'idle'
            : 'failed';
        },
      )
      .addCase(sessionExpired, () => initialState)
      .addCase(logout, () => initialState)
      .addCase(enterDemoMode, () => initialState)
      .addCase(exitDemoMode, () => initialState)
      .addCase(completeGuestOnboardingThunk.fulfilled, () => initialState)
      .addCase(completeDeferredRegistrationThunk.fulfilled, () => initialState)
      .addCase(deleteAccountThunk.fulfilled, () => initialState)
      .addCase(logoutThunk.fulfilled, () => initialState)
      .addCase(loginThunk.fulfilled, () => initialState)
      .addCase(registerThunk.fulfilled, () => initialState);
  },
});

export const { setInterests, setInterestsRecalculation } =
  interestsSlice.actions;
export default interestsSlice.reducer;
