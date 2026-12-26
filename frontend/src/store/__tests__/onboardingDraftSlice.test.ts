import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { axiosResponse } from '@/test/httpMock';
import {
  completeDeferredRegistrationThunk,
  enterDemoMode,
  loginThunk,
  upgradeGuestThunk,
} from '../authSlice';
import { createAppStore } from '../index';
import {
  REGISTER_DRAFT_STORAGE_KEY,
  addDraftInterest,
  addDraftSource,
  removeDraftInterest,
  removeDraftSource,
  resetOnboardingDraft,
  setDraftAcceptedPrivacy,
  setDraftAcceptedTerms,
  setDraftConfirmPassword,
  setDraftEmail,
  setDraftPassword,
  setRegistrationFlow,
} from '../onboardingDraftSlice';

describe('onboardingDraftSlice', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('never writes email, password, or confirmPassword to sessionStorage or localStorage', () => {
    const store = createAppStore();

    store.dispatch(setRegistrationFlow(true));
    store.dispatch(setDraftEmail('secret-user@example.com'));
    store.dispatch(setDraftPassword('UltraSecretPass123!'));
    store.dispatch(setDraftConfirmPassword('UltraSecretPass123!'));
    store.dispatch(setDraftAcceptedTerms(true));
    store.dispatch(setDraftAcceptedPrivacy(true));
    store.dispatch(
      addDraftSource({
        type: 'telegram',
        url: 'https://t.me/dev_news',
        name: '@dev_news',
      }),
    );
    store.dispatch(addDraftInterest('Искусственный интеллект'));

    expect(localStorage.length).toBe(0);

    const raw = sessionStorage.getItem(REGISTER_DRAFT_STORAGE_KEY);
    expect(raw).not.toBeNull();
    expect(raw).not.toContain('secret-user@example.com');
    expect(raw).not.toContain('UltraSecretPass123!');
    expect(raw).not.toContain('email');
    expect(raw).not.toContain('password');
    expect(raw).not.toContain('confirmPassword');
    expect(raw).not.toContain('isRegistrationFlow');

    const parsed = JSON.parse(raw ?? '{}') as Record<string, unknown>;
    expect(Object.keys(parsed).sort()).toEqual([
      'acceptedPrivacy',
      'acceptedTerms',
      'interests',
      'sources',
    ]);
  });

  it('restores consents, sources, and interests after F5 while clearing credentials from memory', () => {
    const firstStore = createAppStore();
    firstStore.dispatch(setRegistrationFlow(true));
    firstStore.dispatch(setDraftEmail('user@example.com'));
    firstStore.dispatch(setDraftPassword('StrongPass123'));
    firstStore.dispatch(setDraftConfirmPassword('StrongPass123'));
    firstStore.dispatch(setDraftAcceptedTerms(true));
    firstStore.dispatch(setDraftAcceptedPrivacy(true));
    firstStore.dispatch(
      addDraftSource({
        type: 'habr',
        url: 'https://habr.com/ru/rss/hubs/python/articles/',
        name: 'Habr · Python',
      }),
    );
    firstStore.dispatch(addDraftInterest('Rust'));

    // Имитация F5: создаём новый Redux store поверх того же sessionStorage
    const reloadedStore = createAppStore();
    const draft = reloadedStore.getState().onboardingDraft;

    expect(draft.isRegistrationFlow).toBe(false);
    expect(draft.email).toBe('');
    expect(draft.password).toBe('');
    expect(draft.confirmPassword).toBe('');
    expect(draft.acceptedTerms).toBe(true);
    expect(draft.acceptedPrivacy).toBe(true);
    expect(draft.sources).toEqual([
      {
        type: 'habr',
        url: 'https://habr.com/ru/rss/hubs/python/articles/',
        name: 'Habr · Python',
      },
    ]);
    expect(draft.interests).toEqual([{ localId: 1, text: 'Rust' }]);
  });

  it('deduplicates draft sources by canonical URL and interests case-insensitively', () => {
    const store = createAppStore();
    store.dispatch(
      addDraftSource({
        type: 'telegram',
        url: 'https://t.me/Dev_News',
        name: '@Dev_News',
      }),
    );
    store.dispatch(
      addDraftSource({
        type: 'telegram',
        url: 'https://t.me/dev_news',
        name: 'Duplicate',
      }),
    );
    store.dispatch(addDraftInterest('PostgreSQL'));
    store.dispatch(addDraftInterest('  postgresql  '));
    store.dispatch(addDraftInterest('   '));

    expect(store.getState().onboardingDraft.sources).toHaveLength(1);
    expect(store.getState().onboardingDraft.interests).toHaveLength(1);

    store.dispatch(removeDraftSource('https://t.me/dev_news'));
    store.dispatch(removeDraftInterest(1));
    expect(store.getState().onboardingDraft.sources).toHaveLength(0);
    expect(store.getState().onboardingDraft.interests).toHaveLength(0);
  });

  it('clears memory and sessionStorage on deferred registration, login, guest upgrade, demo mode, and reset', async () => {
    const populateDraft = (store: ReturnType<typeof createAppStore>) => {
      store.dispatch(setRegistrationFlow(true));
      store.dispatch(setDraftEmail('user@example.com'));
      store.dispatch(setDraftPassword('StrongPass123'));
      store.dispatch(setDraftConfirmPassword('StrongPass123'));
      store.dispatch(setDraftAcceptedTerms(true));
      store.dispatch(setDraftAcceptedPrivacy(true));
      store.dispatch(
        addDraftSource({
          type: 'telegram',
          url: 'https://t.me/dev_news',
          name: '@dev_news',
        }),
      );
      store.dispatch(addDraftInterest('AI'));
    };

    const assertCleared = (store: ReturnType<typeof createAppStore>) => {
      const draft = store.getState().onboardingDraft;
      expect(draft.isRegistrationFlow).toBe(false);
      expect(draft.email).toBe('');
      expect(draft.password).toBe('');
      expect(draft.confirmPassword).toBe('');
      expect(draft.acceptedTerms).toBe(false);
      expect(draft.acceptedPrivacy).toBe(false);
      expect(draft.sources).toEqual([]);
      expect(draft.interests).toEqual([]);
      expect(sessionStorage.getItem(REGISTER_DRAFT_STORAGE_KEY)).toBeNull();
    };

    // 1. resetOnboardingDraft
    const store1 = createAppStore();
    populateDraft(store1);
    store1.dispatch(resetOnboardingDraft());
    assertCleared(store1);

    // 2. enterDemoMode
    const store2 = createAppStore();
    populateDraft(store2);
    store2.dispatch(enterDemoMode());
    assertCleared(store2);

    // 3. loginThunk.fulfilled
    const store3 = createAppStore();
    populateDraft(store3);
    store3.dispatch(
      loginThunk.fulfilled(
        { userId: 7, email: 'user@example.com', isGuest: false },
        'req-1',
        { email: 'user@example.com', password: 'StrongPass123' },
      ),
    );
    assertCleared(store3);

    // 4. upgradeGuestThunk.fulfilled
    const store4 = createAppStore();
    populateDraft(store4);
    store4.dispatch(
      upgradeGuestThunk.fulfilled(
        { userId: 8, email: 'user@example.com', isGuest: false },
        'req-2',
        { email: 'user@example.com', password: 'StrongPass123' },
      ),
    );
    assertCleared(store4);

    // 5. completeDeferredRegistrationThunk.fulfilled
    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse(
        {
          id: 42,
          email: 'user@example.com',
          created_at: '2026-12-26T12:00:00Z',
          token: 'jwt',
          token_type: 'bearer',
          is_guest: false,
          initial_run: null,
        },
        201,
      ),
    );
    const store5 = createAppStore();
    populateDraft(store5);
    await store5.dispatch(
      completeDeferredRegistrationThunk({
        email: 'user@example.com',
        password: 'StrongPass123',
        sources: [
          {
            type: 'telegram',
            url: 'https://t.me/dev_news',
            name: '@dev_news',
          },
        ],
        interests: [{ text: 'AI' }],
      }),
    );
    assertCleared(store5);
  });
});
