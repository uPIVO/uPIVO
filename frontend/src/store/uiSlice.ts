import { createSlice, type PayloadAction } from '@reduxjs/toolkit';

export interface ToastState {
  id: number;
  message: string;
}

export interface UiState {
  toast: ToastState | null;
}

const initialState: UiState = {
  toast: null,
};

let nextToastId = 1;

const uiSlice = createSlice({
  name: 'ui',
  initialState,
  reducers: {
    showToast: {
      reducer(state, action: PayloadAction<ToastState>) {
        state.toast = action.payload;
      },
      prepare(message: string) {
        return {
          payload: {
            id: nextToastId++,
            message,
          },
        };
      },
    },
    clearToast(state) {
      state.toast = null;
    },
  },
});

export const { showToast, clearToast } = uiSlice.actions;
export default uiSlice.reducer;
