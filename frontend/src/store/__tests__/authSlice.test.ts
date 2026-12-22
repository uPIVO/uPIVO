import { AxiosError } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiRequest, configureApiClient, httpClient } from '../../api/client';
import { axiosHttpError, axiosResponse } from '../../test/httpMock';
import {
  FEED_CACHE_STORAGE_KEY,
} from '../../guest/guestStorage';
import {
  LEGACY_SESSION_STORAGE_KEY,
  checkSessionThunk,
  deleteAccountThunk,
  loginThunk,
  logout,
  logoutThunk,
  registerThunk,
  sessionExpired,
} from '../authSlice';
import { createAppStore } from '../index';

describe('authSlice, cookie session hydration, logout, and 401 handling', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
    configureApiClient({
      onUnauthorized: () => {},
    });
  });

  it('stores only userId and email in memory on loginThunk and never writes tokens to storage', async () => {
    localStorage.setItem(
      LEGACY_SESSION_STORAGE_KEY,
      JSON.stringify({ token: 'legacy-tok', userId: 1, email: 'old@e.ru' }),
    );
    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse({
        token: 'tok-123',
        token_type: 'bearer',
        user_id: 7,
        email: 'user@example.com',
      }),
    );

    const store = createAppStore();
    await store.dispatch(
      loginThunk({ email: 'user@example.com', password: 'secret' }),
    );

    expect(store.getState().auth.session).toEqual({
      userId: 7,
      email: 'user@example.com',
      isGuest: false,
      guestUnrestrictedMode: false,
    });
    expect(store.getState().auth.initStatus).toBe('ready');
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(localStorage.getItem(LEGACY_SESSION_STORAGE_KEY)).toBeNull();
  });

  it('hydrates session on checkSessionThunk 200 and clears legacy localStorage key', async () => {
    localStorage.setItem(
      LEGACY_SESSION_STORAGE_KEY,
      JSON.stringify({ token: 'legacy', userId: 99, email: 'legacy@e.ru' }),
    );
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({ user_id: 7, email: 'user@example.com' }),
      );

    const store = createAppStore();
    await store.dispatch(checkSessionThunk());

    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/auth/me',
        method: 'GET',
      }),
    );
    expect(store.getState().auth.session).toEqual({
      userId: 7,
      email: 'user@example.com',
      isGuest: false,
      guestUnrestrictedMode: false,
    });
    expect(store.getState().auth.initStatus).toBe('ready');
    expect(store.getState().auth.initError).toBeNull();
    expect(store.getState().auth.sessionNotice).toBeNull();
    expect(localStorage.getItem(LEGACY_SESSION_STORAGE_KEY)).toBeNull();
  });

  it('treats 401 on checkSessionThunk as silent guest without sessionExpired notice', async () => {
    const onUnauthorized = vi.fn();
    configureApiClient({ onUnauthorized });

    localStorage.setItem(
      LEGACY_SESSION_STORAGE_KEY,
      JSON.stringify({ token: 'legacy', userId: 7, email: 'user@example.com' }),
    );
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError({ detail: 'Not authenticated' }, 401),
    );

    const store = createAppStore();
    await store.dispatch(checkSessionThunk());

    expect(onUnauthorized).not.toHaveBeenCalled();
    expect(store.getState().auth.session).toBeNull();
    expect(store.getState().auth.initStatus).toBe('ready');
    expect(store.getState().auth.initError).toBeNull();
    expect(store.getState().auth.sessionNotice).toBeNull();
    expect(localStorage.getItem(LEGACY_SESSION_STORAGE_KEY)).toBeNull();
  });

  it('sets initStatus to error on checkSessionThunk network or 5xx failure', async () => {
    vi.spyOn(httpClient, 'request')
      .mockRejectedValueOnce(
        new AxiosError('Network Error', AxiosError.ERR_NETWORK),
      )
      .mockRejectedValueOnce(
        axiosHttpError({ detail: 'Internal Server Error' }, 500),
      );

    const store = createAppStore();
    await store.dispatch(checkSessionThunk());

    expect(store.getState().auth.initStatus).toBe('error');
    expect(store.getState().auth.initError).toBe(
      'Нет связи с сервером. Проверьте подключение.',
    );

    await store.dispatch(checkSessionThunk());
    expect(store.getState().auth.initStatus).toBe('error');
    expect(store.getState().auth.initError).toBe('Internal Server Error');
  });

  it('calls POST /api/auth/logout and clears session on logoutThunk', async () => {
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          token: 'tok-123',
          token_type: 'bearer',
          user_id: 7,
          email: 'user@example.com',
        }),
      )
      .mockResolvedValueOnce(axiosResponse(undefined, 204));

    const store = createAppStore();
    await store.dispatch(
      loginThunk({ email: 'user@example.com', password: 'secret' }),
    );
    expect(store.getState().auth.session).not.toBeNull();

    localStorage.setItem(LEGACY_SESSION_STORAGE_KEY, 'stale');
    await store.dispatch(logoutThunk());

    expect(requestSpy).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        url: '/api/auth/logout',
        method: 'POST',
      }),
    );
    expect(store.getState().auth.session).toBeNull();
    expect(store.getState().auth.sessionNotice).toBeNull();
    expect(localStorage.getItem(LEGACY_SESSION_STORAGE_KEY)).toBeNull();
  });

  it('clears session and sets Russian notice on 401 from protected endpoint', async () => {
    const store = createAppStore();
    localStorage.setItem(
      LEGACY_SESSION_STORAGE_KEY,
      JSON.stringify({ token: 'old', userId: 7, email: 'user@example.com' }),
    );

    configureApiClient({
      onUnauthorized: () => {
        store.dispatch(sessionExpired());
      },
    });

    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError({ detail: 'Unauthorized' }, 401),
    );

    await expect(apiRequest('/api/feed?user_id=7')).rejects.toThrow(
      'Сессия истекла, войдите снова',
    );
    expect(store.getState().auth.session).toBeNull();
    expect(store.getState().auth.sessionNotice).toBe(
      'Сессия истекла, войдите снова',
    );
    expect(localStorage.getItem(LEGACY_SESSION_STORAGE_KEY)).toBeNull();
  });

  it('clears offline feed cache on logout, logoutThunk, deleteAccountThunk, and sessionExpired', async () => {
    const store = createAppStore();

    localStorage.setItem(FEED_CACHE_STORAGE_KEY, '{"updatedAt":"x","items":[]}');
    store.dispatch(logout());
    expect(localStorage.getItem(FEED_CACHE_STORAGE_KEY)).toBeNull();

    localStorage.setItem(FEED_CACHE_STORAGE_KEY, '{"updatedAt":"x","items":[]}');
    store.dispatch(sessionExpired());
    expect(localStorage.getItem(FEED_CACHE_STORAGE_KEY)).toBeNull();

    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse(undefined, 204))
      .mockResolvedValueOnce(axiosResponse(undefined, 204));

    localStorage.setItem(FEED_CACHE_STORAGE_KEY, '{"updatedAt":"x","items":[]}');
    await store.dispatch(logoutThunk());
    expect(localStorage.getItem(FEED_CACHE_STORAGE_KEY)).toBeNull();

    localStorage.setItem(FEED_CACHE_STORAGE_KEY, '{"updatedAt":"x","items":[]}');
    await store.dispatch(deleteAccountThunk());
    expect(localStorage.getItem(FEED_CACHE_STORAGE_KEY)).toBeNull();
  });

  it('reports partial signup clearly when register succeeds but auto-login fails', async () => {
    vi.spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({ id: 12, email: 'p@example.com', created_at: '' }, 201),
      )
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Server Error' }, 500));

    const store = createAppStore();
    const action = await store.dispatch(
      registerThunk({ email: 'p@example.com', password: 'strongpassword1' }),
    );

    expect(registerThunk.rejected.match(action)).toBe(true);
    expect(store.getState().auth.partialSignup).toBe(true);
    expect(store.getState().auth.error).toContain('Аккаунт создан');
    expect(store.getState().auth.error).toContain('входа');
  });
});
