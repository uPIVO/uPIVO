import { beforeEach, describe, expect, it, vi } from 'vitest';
import { changePassword, deleteAccount, register } from '../authApi';
import { ApiError, configureApiClient, httpClient } from '../client';
import {
  deleteDigest,
  fetchDigestSettings,
  toggleDigestFavorite,
  updateDigestSettings,
} from '../digestsApi';
import {
  fetchFavorites,
  removeFavoriteById,
  updateFavorite,
} from '../favoritesApi';
import { fetchFeed } from '../feedApi';
import { createFolder, deleteFolder, fetchFolders } from '../foldersApi';
import {
  addInterest,
  deleteInterest,
  fetchInterests,
  updateInterest,
} from '../interestsApi';
import { checkSource, previewSource, updateSource } from '../sourcesApi';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';

describe('Batch 0 API clients', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('authApi calls register, change-password, and DELETE /api/auth/me', async () => {
    const spy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({ id: 1, email: 'a@b.ru', created_at: '2026-12-20T00:00:00Z' }, 201),
      )
      .mockResolvedValueOnce(axiosResponse(undefined, 204))
      .mockResolvedValueOnce(axiosResponse(undefined, 204));

    await register({ email: 'a@b.ru', password: 'password123' });
    await changePassword({
      current_password: 'password123',
      new_password: 'newpassword123',
    });
    await deleteAccount();

    expect(spy).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ url: '/api/auth/register', method: 'POST' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ url: '/api/auth/change-password', method: 'POST' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      3,
      expect.objectContaining({ url: '/api/auth/me', method: 'DELETE' }),
    );
  });

  it('feedApi serializes q and repeatable source_type/source_id filters', async () => {
    const spy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({ items: [], total: 0, limit: 20, offset: 0 }),
      );

    await fetchFeed({
      userId: 7,
      q: 'fastapi',
      sourceTypes: ['habr', 'telegram'],
      sourceIds: [1, 4],
    });

    expect(spy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/feed?user_id=7&limit=20&offset=0&q=fastapi&source_type=habr&source_type=telegram&source_id=1&source_id=4',
      }),
    );
  });

  it('digestsApi covers delete, settings, and favorite folder update', async () => {
    const spy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse(undefined, 204))
      .mockResolvedValueOnce(axiosResponse({ user_id: 7, period_hours: 24 }))
      .mockResolvedValueOnce(axiosResponse({ user_id: 7, period_hours: 12 }))
      .mockResolvedValueOnce(
        axiosResponse({ id: 9, is_favorite: true, folder_id: 3, message: 'ok' }),
      );

    await deleteDigest(9, 7);
    await fetchDigestSettings(7);
    await updateDigestSettings(7, {
      period_hours: 12,
      default_type: 'topic',
      schedule_time: '09:30',
      source_ids: [1, 2],
    });
    await toggleDigestFavorite(9, 7, { is_favorite: true, folder_id: 3 });

    expect(spy).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ url: '/api/digests/9?user_id=7', method: 'DELETE' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ url: '/api/digests/settings?user_id=7', method: 'GET' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      3,
      expect.objectContaining({ url: '/api/digests/settings?user_id=7', method: 'PUT' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      4,
      expect.objectContaining({
        url: '/api/digests/9/favorite?user_id=7',
        method: 'PATCH',
        data: { is_favorite: true, folder_id: 3 },
      }),
    );
  });

  it('favoritesApi, foldersApi, and interestsApi call expected paths', async () => {
    const spy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValue(axiosResponse([]));

    await fetchFavorites({ folderId: 5, withoutFolder: false });
    await updateFavorite(12, { folder_id: null });
    await removeFavoriteById(12);
    await fetchFolders(7);
    await createFolder(7, { name: 'Читать позже' });
    await deleteFolder(7, 5);
    await fetchInterests(7);
    await addInterest(7, { text: 'AI' });
    await updateInterest(7, 3, { text: 'LLM' });
    await deleteInterest(7, 3);

    expect(spy).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ url: '/api/favorites?limit=100&offset=0&folder_id=5' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ url: '/api/favorites/12', method: 'PATCH' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      3,
      expect.objectContaining({ url: '/api/favorites/12', method: 'DELETE' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      6,
      expect.objectContaining({ url: '/api/users/7/topics/5', method: 'DELETE' }),
    );
    expect(spy).toHaveBeenNthCalledWith(
      10,
      expect.objectContaining({ url: '/api/users/7/interests/3', method: 'DELETE' }),
    );
  });

  it('sourcesApi supports preview, update, and parses 429 retry_after_seconds', async () => {
    const spy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(
        axiosResponse({
          platform: 'telegram',
          canonical_url: 'https://t.me/habr_com',
          external_id: 'habr_com',
          name: 'habr_com',
          existing_source_id: null,
        }),
      )
      .mockResolvedValueOnce(axiosResponse({ source_id: 2 }))
      .mockRejectedValueOnce(
        axiosHttpError({ detail: 'Подождите', retry_after_seconds: 42 }, 429),
      );

    const preview = await previewSource({ url: 'https://t.me/habr_com' });
    expect(preview.platform).toBe('telegram');

    await updateSource(7, 2, { url: 'https://t.me/new_channel' });
    expect(spy).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        url: '/api/users/7/sources/2',
        method: 'PATCH',
        data: { url: 'https://t.me/new_channel' },
      }),
    );

    const err = await checkSource(7, 2).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(429);
    expect((err as ApiError).retryAfterSeconds).toBe(42);
  });

  it('previewSource passes skipAuth: true so a 401 does not trigger onUnauthorized', async () => {
    const onUnauthorized = vi.fn();
    configureApiClient({ onUnauthorized });

    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      axiosHttpError({ detail: 'Unauthorized' }, 401),
    );

    await expect(
      previewSource({ url: 'https://t.me/habr_com' }),
    ).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});
