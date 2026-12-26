import { configureStore } from '@reduxjs/toolkit';
import {
  useDispatch,
  useSelector,
  type TypedUseSelectorHook,
} from 'react-redux';
import authReducer from './authSlice';
import digestsReducer from './digestsSlice';
import favoritesReducer from './favoritesSlice';
import feedReducer from './feedSlice';
import interestsReducer from './interestsSlice';
import manualRunReducer from './manualRunSlice';
import onboardingDraftReducer from './onboardingDraftSlice';
import onboardingReducer from './onboardingSlice';
import sourcesReducer from './sourcesSlice';
import uiReducer from './uiSlice';

export function createAppStore() {
  return configureStore({
    reducer: {
      auth: authReducer,
      feed: feedReducer,
      digests: digestsReducer,
      favorites: favoritesReducer,
      sources: sourcesReducer,
      interests: interestsReducer,
      manualRun: manualRunReducer,
      onboarding: onboardingReducer,
      onboardingDraft: onboardingDraftReducer,
      ui: uiReducer,
    },
  });
}

export const store = createAppStore();

export type AppStore = typeof store;
export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;

export const useAppDispatch: () => AppDispatch = useDispatch;
export const useAppSelector: TypedUseSelectorHook<RootState> = useSelector;
