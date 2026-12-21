import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import { loadFontSizePx, saveFontSizePx } from '@/guest/guestStorage';

export type ToastTone = 'default' | 'success' | 'error' | 'info' | 'undo';

export interface ToastPayload {
  message: string;
  tone?: ToastTone;
  undoLabel?: string;
  undoKey?: string;
}

export interface ToastState {
  id: number;
  message: string;
  tone: ToastTone;
  undoLabel?: string;
  undoKey?: string;
}

export interface UiState {
  toast: ToastState | null;
  fontSizePx: number;
}

const initialState: UiState = {
  toast: null,
  fontSizePx: loadFontSizePx(),
};

let nextToastId = 1;

const undoCallbacks = new Map<string, () => void>();

export function registerUndoCallback(callback: () => void): string {
  const key = `undo_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
  undoCallbacks.set(key, callback);
  return key;
}

export function runUndoCallback(key: string): boolean {
  const fn = undoCallbacks.get(key);
  if (!fn) {
    return false;
  }
  undoCallbacks.delete(key);
  fn();
  return true;
}

export function clearUndoCallback(key: string | undefined): void {
  if (key) {
    undoCallbacks.delete(key);
  }
}

const uiSlice = createSlice({
  name: 'ui',
  initialState,
  reducers: {
    showToast: {
      reducer(state, action: PayloadAction<ToastState>) {
        if (state.toast?.undoKey && state.toast.undoKey !== action.payload.undoKey) {
          clearUndoCallback(state.toast.undoKey);
        }
        state.toast = action.payload;
      },
      prepare(input: string | ToastPayload) {
        if (typeof input === 'string') {
          return {
            payload: {
              id: nextToastId++,
              message: input,
              tone: 'default' as ToastTone,
            },
          };
        }
        return {
          payload: {
            id: nextToastId++,
            message: input.message,
            tone: input.tone ?? 'default',
            undoLabel: input.undoLabel,
            undoKey: input.undoKey,
          },
        };
      },
    },
    clearToast(state) {
      clearUndoCallback(state.toast?.undoKey);
      state.toast = null;
    },
    setFontSizePx(state, action: PayloadAction<number>) {
      state.fontSizePx = saveFontSizePx(action.payload);
    },
  },
});

export const { showToast, clearToast, setFontSizePx } = uiSlice.actions;
export default uiSlice.reducer;
