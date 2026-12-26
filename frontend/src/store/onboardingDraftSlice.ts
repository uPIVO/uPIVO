import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import { SUPPORTED_PLATFORMS, type SupportedPlatform } from '../types/api';
import {
  completeDeferredRegistrationThunk,
  completeGuestOnboardingThunk,
  deleteAccountThunk,
  enterDemoMode,
  loginThunk,
  logout,
  logoutThunk,
  upgradeGuestThunk,
} from './authSlice';

export const REGISTER_DRAFT_STORAGE_KEY = 'upivo_register_draft_v1';

export interface DraftSourceItem {
  type: SupportedPlatform;
  url: string;
  name: string;
}

export interface DraftInterestItem {
  localId: number;
  text: string;
}

interface PersistedOnboardingDraft {
  acceptedTerms: boolean;
  acceptedPrivacy: boolean;
  sources: DraftSourceItem[];
  interests: DraftInterestItem[];
}

export interface OnboardingDraftState extends PersistedOnboardingDraft {
  // Чувствительные учётные данные хранятся строго в оперативной памяти Redux
  // и никогда не записываются в sessionStorage или localStorage.
  isRegistrationFlow: boolean;
  email: string;
  password: string;
  confirmPassword: string;
}

const SUPPORTED_PLATFORM_SET = new Set<string>(SUPPORTED_PLATFORMS);

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null;

const isSupportedPlatform = (value: unknown): value is SupportedPlatform =>
  typeof value === 'string' && SUPPORTED_PLATFORM_SET.has(value);

const normalizeUrlKey = (url: string): string => url.trim().toLowerCase();
const normalizeInterestKey = (text: string): string => text.trim().toLowerCase();

const parseDraftSource = (raw: unknown): DraftSourceItem | null => {
  if (!isRecord(raw)) {
    return null;
  }
  if (
    !isSupportedPlatform(raw.type) ||
    typeof raw.url !== 'string' ||
    typeof raw.name !== 'string'
  ) {
    return null;
  }
  const url = raw.url.trim();
  if (!url) {
    return null;
  }
  const name = raw.name.trim() || url;
  return { type: raw.type, url, name };
};

const parseDraftInterest = (raw: unknown): DraftInterestItem | null => {
  if (!isRecord(raw)) {
    return null;
  }
  if (
    typeof raw.localId !== 'number' ||
    !Number.isFinite(raw.localId) ||
    typeof raw.text !== 'string'
  ) {
    return null;
  }
  const text = raw.text.trim();
  if (!text) {
    return null;
  }
  return { localId: raw.localId, text };
};

export const readPersistedOnboardingDraft = (): PersistedOnboardingDraft => {
  const empty: PersistedOnboardingDraft = {
    acceptedTerms: false,
    acceptedPrivacy: false,
    sources: [],
    interests: [],
  };
  try {
    const raw = sessionStorage.getItem(REGISTER_DRAFT_STORAGE_KEY);
    if (!raw) {
      return empty;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed)) {
      return empty;
    }

    const sources: DraftSourceItem[] = [];
    const seenUrls = new Set<string>();
    if (Array.isArray(parsed.sources)) {
      for (const item of parsed.sources) {
        const parsedItem = parseDraftSource(item);
        if (!parsedItem) {
          continue;
        }
        const key = normalizeUrlKey(parsedItem.url);
        if (seenUrls.has(key)) {
          continue;
        }
        seenUrls.add(key);
        sources.push(parsedItem);
      }
    }

    const interests: DraftInterestItem[] = [];
    const seenInterests = new Set<string>();
    if (Array.isArray(parsed.interests)) {
      for (const item of parsed.interests) {
        const parsedItem = parseDraftInterest(item);
        if (!parsedItem) {
          continue;
        }
        const key = normalizeInterestKey(parsedItem.text);
        if (seenInterests.has(key)) {
          continue;
        }
        seenInterests.add(key);
        interests.push(parsedItem);
      }
    }

    return {
      acceptedTerms: parsed.acceptedTerms === true,
      acceptedPrivacy: parsed.acceptedPrivacy === true,
      sources,
      interests,
    };
  } catch {
    return empty;
  }
};

const writePersistedOnboardingDraft = (state: OnboardingDraftState): void => {
  const persisted: PersistedOnboardingDraft = {
    acceptedTerms: state.acceptedTerms,
    acceptedPrivacy: state.acceptedPrivacy,
    sources: state.sources,
    interests: state.interests,
  };
  try {
    sessionStorage.setItem(
      REGISTER_DRAFT_STORAGE_KEY,
      JSON.stringify(persisted),
    );
  } catch {
    // Игнорируем ошибки квоты или приватного режима sessionStorage.
  }
};

export const clearPersistedOnboardingDraft = (): void => {
  try {
    sessionStorage.removeItem(REGISTER_DRAFT_STORAGE_KEY);
  } catch {
    // Игнорируем ошибки доступа к sessionStorage.
  }
};

const nextInterestLocalId = (items: DraftInterestItem[]): number => {
  let maxId = 0;
  for (const item of items) {
    if (item.localId > maxId) {
      maxId = item.localId;
    }
  }
  return maxId + 1;
};

export const createInitialOnboardingDraftState = (): OnboardingDraftState => {
  const persisted = readPersistedOnboardingDraft();
  return {
    isRegistrationFlow: false,
    email: '',
    password: '',
    confirmPassword: '',
    acceptedTerms: persisted.acceptedTerms,
    acceptedPrivacy: persisted.acceptedPrivacy,
    sources: persisted.sources,
    interests: persisted.interests,
  };
};

const resetStateAndStorage = (state: OnboardingDraftState): void => {
  state.isRegistrationFlow = false;
  state.email = '';
  state.password = '';
  state.confirmPassword = '';
  state.acceptedTerms = false;
  state.acceptedPrivacy = false;
  state.sources = [];
  state.interests = [];
  clearPersistedOnboardingDraft();
};

const onboardingDraftSlice = createSlice({
  name: 'onboardingDraft',
  initialState: createInitialOnboardingDraftState,
  reducers: {
    setRegistrationFlow(state, action: PayloadAction<boolean>) {
      state.isRegistrationFlow = action.payload;
    },
    setDraftEmail(state, action: PayloadAction<string>) {
      state.email = action.payload;
    },
    setDraftPassword(state, action: PayloadAction<string>) {
      state.password = action.payload;
    },
    setDraftConfirmPassword(state, action: PayloadAction<string>) {
      state.confirmPassword = action.payload;
    },
    setDraftAcceptedTerms(state, action: PayloadAction<boolean>) {
      state.acceptedTerms = action.payload;
      writePersistedOnboardingDraft(state);
    },
    setDraftAcceptedPrivacy(state, action: PayloadAction<boolean>) {
      state.acceptedPrivacy = action.payload;
      writePersistedOnboardingDraft(state);
    },
    addDraftSource(state, action: PayloadAction<DraftSourceItem>) {
      const url = action.payload.url.trim();
      if (!url) {
        return;
      }
      const key = normalizeUrlKey(url);
      if (state.sources.some((item) => normalizeUrlKey(item.url) === key)) {
        return;
      }
      state.sources.push({
        type: action.payload.type,
        url,
        name: action.payload.name.trim() || url,
      });
      writePersistedOnboardingDraft(state);
    },
    removeDraftSource(state, action: PayloadAction<string>) {
      const key = normalizeUrlKey(action.payload);
      const nextSources = state.sources.filter(
        (item) => normalizeUrlKey(item.url) !== key,
      );
      if (nextSources.length === state.sources.length) {
        return;
      }
      state.sources = nextSources;
      writePersistedOnboardingDraft(state);
    },
    addDraftInterest(state, action: PayloadAction<string>) {
      const text = action.payload.trim();
      if (!text) {
        return;
      }
      const key = normalizeInterestKey(text);
      if (state.interests.some((item) => normalizeInterestKey(item.text) === key)) {
        return;
      }
      state.interests.push({
        localId: nextInterestLocalId(state.interests),
        text,
      });
      writePersistedOnboardingDraft(state);
    },
    removeDraftInterest(state, action: PayloadAction<number>) {
      const nextInterests = state.interests.filter(
        (item) => item.localId !== action.payload,
      );
      if (nextInterests.length === state.interests.length) {
        return;
      }
      state.interests = nextInterests;
      writePersistedOnboardingDraft(state);
    },
    resetOnboardingDraft(state) {
      resetStateAndStorage(state);
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(completeDeferredRegistrationThunk.fulfilled, (state) => {
        resetStateAndStorage(state);
      })
      .addCase(loginThunk.fulfilled, (state) => {
        resetStateAndStorage(state);
      })
      .addCase(upgradeGuestThunk.fulfilled, (state) => {
        resetStateAndStorage(state);
      })
      .addCase(completeGuestOnboardingThunk.fulfilled, (state) => {
        resetStateAndStorage(state);
      })
      .addCase(enterDemoMode, (state) => {
        resetStateAndStorage(state);
      })
      .addCase(logout, (state) => {
        resetStateAndStorage(state);
      })
      .addCase(logoutThunk.fulfilled, (state) => {
        resetStateAndStorage(state);
      })
      .addCase(deleteAccountThunk.fulfilled, (state) => {
        resetStateAndStorage(state);
      });
  },
});

export const {
  setRegistrationFlow,
  setDraftEmail,
  setDraftPassword,
  setDraftConfirmPassword,
  setDraftAcceptedTerms,
  setDraftAcceptedPrivacy,
  addDraftSource,
  removeDraftSource,
  addDraftInterest,
  removeDraftInterest,
  resetOnboardingDraft,
} = onboardingDraftSlice.actions;

export default onboardingDraftSlice.reducer;
