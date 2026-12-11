import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiRequest, configureApiClient } from '../../api/client';
import {
  SESSION_STORAGE_KEY,
  loginThunk,
  sessionExpired,
} from '../authSlice';
import { createAppStore } from '../index';

describe('authSlice and 401 handling', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('persists session on successful loginThunk', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          token: 'tok-123',
          token_type: 'bearer',
          user_id: 7,
          email: 'user@example.com',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    const store = createAppStore();
    await store.dispatch(
      loginThunk({ email: 'user@example.com', password: 'secret' }),
    );

    expect(store.getState().auth.session).toEqual({
      token: 'tok-123',
      userId: 7,
      email: 'user@example.com',
    });
    expect(localStorage.getItem(SESSION_STORAGE_KEY)).toContain('tok-123');
  });

  it('clears session and sets Russian notice on 401', async () => {
    const store = createAppStore();
    localStorage.setItem(
      SESSION_STORAGE_KEY,
      JSON.stringify({ token: 'old', userId: 7, email: 'user@example.com' }),
    );

    configureApiClient({
      getToken: () => 'old',
      onUnauthorized: () => {
        store.dispatch(sessionExpired());
      },
    });

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Unauthorized' }), { status: 401 }),
    );

    await expect(apiRequest('/api/feed?user_id=7')).rejects.toThrow(
      'Сессия истекла, войдите снова',
    );
    expect(store.getState().auth.session).toBeNull();
    expect(store.getState().auth.sessionNotice).toBe(
      'Сессия истекла, войдите снова',
    );
    expect(localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });
});
