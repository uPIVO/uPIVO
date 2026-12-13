import { beforeEach, describe, expect, it, vi } from 'vitest';
import { axiosHttpError, axiosResponse } from '../../test/httpMock';
import { ApiError, configureApiClient, httpClient } from '../client';
import {
  fetchDigestDetail,
  fetchDigests,
  generateDigest,
  toggleDigestFavorite,
} from '../digestsApi';

describe('digestsApi', () => {
  const onUnauthorized = vi.fn();

  beforeEach(() => {
    vi.restoreAllMocks();
    onUnauthorized.mockReset();
    configureApiClient({
      getToken: () => 'jwt-token-123',
      onUnauthorized,
    });
  });

  it('fetchDigests builds query params, sends auth header and signal, and returns list items', async () => {
    const sampleList = [
      {
        id: 10,
        user_id: 7,
        type: 'general',
        title: 'Общий дайджест за 12.12.2026 09:00',
        display_title: 'Утренний дайджест',
        topic: null,
        preview: 'Главное: FastAPI 0.115, uv + duckdb',
        teaser: 'Главное: FastAPI 0.115, uv + duckdb',
        reading_time_minutes: 2,
        period_start: '2026-12-11T09:00:00Z',
        period_end: '2026-12-12T09:00:00Z',
        items_count: 4,
        is_favorite: false,
        created_at: '2026-12-12T09:00:00Z',
      },
    ];

    const requestMock = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse(sampleList))
      .mockResolvedValueOnce(axiosResponse(sampleList));

    const controller = new AbortController();
    const resMinimal = await fetchDigests({
      userId: 7,
      signal: controller.signal,
    });
    expect(resMinimal).toEqual(sampleList);
    expect(requestMock).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        url: '/api/digests?user_id=7',
        method: 'GET',
        signal: controller.signal,
        headers: {
          Accept: 'application/json',
          Authorization: 'Bearer jwt-token-123',
        },
      }),
    );

    const resFiltered = await fetchDigests({
      userId: 7,
      type: 'topic',
      onlyFavorites: true,
    });
    expect(resFiltered).toEqual(sampleList);
    expect(requestMock).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        url: '/api/digests?user_id=7&type=topic&only_favorites=true',
        method: 'GET',
        headers: {
          Accept: 'application/json',
          Authorization: 'Bearer jwt-token-123',
        },
      }),
    );
  });

  it('fetchDigestDetail calls GET /api/digests/:id with user_id and returns detail', async () => {
    const sampleDetail = {
      id: 42,
      user_id: 7,
      type: 'general',
      title: 'Общий дайджест за 12.12.2026 09:00',
      display_title: 'Утренний дайджест',
      topic: null,
      summary_text: '#### Главное в подборке\n\n**FastAPI 0.115**',
      reading_time_minutes: 3,
      main_story: {
        order: 0,
        title: 'FastAPI 0.115',
        body: 'Сериализация ускорилась до 25%.',
        sources: [{ name: 'Habr', url: 'https://habr.com/1' }],
        item_id: 1,
      },
      other_stories: [
        {
          order: 1,
          title: 'uv + duckdb',
          body: 'Быстрый локальный ETL.',
          sources: [{ name: 'TG', url: 'https://t.me/2' }],
          item_id: 2,
        },
      ],
      period_start: '2026-12-11T09:00:00Z',
      period_end: '2026-12-12T09:00:00Z',
      items_count: 2,
      is_favorite: true,
      created_at: '2026-12-12T09:00:00Z',
      items: [],
    };

    const requestMock = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse(sampleDetail));

    const result = await fetchDigestDetail(42, 7);
    expect(result).toEqual(sampleDetail);
    expect(requestMock).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/digests/42?user_id=7',
        method: 'GET',
        headers: {
          Accept: 'application/json',
          Authorization: 'Bearer jwt-token-123',
        },
      }),
    );
  });

  it('generateDigest sends POST /api/digests/generate with JSON body and Content-Type header', async () => {
    const payload = {
      user_id: 7,
      type: 'topic' as const,
      topic: 'Python',
      period_hours: 12,
      max_items: 5,
    };
    const createdDetail = {
      id: 99,
      user_id: 7,
      type: 'topic',
      title: 'Дайджест: Python (12.12.2026 14:00)',
      display_title: 'Дайджест: Python',
      topic: 'Python',
      summary_text: '#### Главное в подборке\n\n**Python 3.13**',
      reading_time_minutes: 1,
      main_story: null,
      other_stories: [],
      period_start: '2026-12-12T02:00:00Z',
      period_end: '2026-12-12T14:00:00Z',
      items_count: 1,
      is_favorite: false,
      created_at: '2026-12-12T14:00:00Z',
      items: [],
    };

    const requestMock = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse(createdDetail, 201));

    const result = await generateDigest(payload);
    expect(result).toEqual(createdDetail);
    expect(requestMock).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/digests/generate',
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          Authorization: 'Bearer jwt-token-123',
        },
        data: payload,
      }),
    );
  });

  it('toggleDigestFavorite sends PATCH /api/digests/:id/favorite?user_id=... and handles 401', async () => {
    const toggleResp = {
      id: 42,
      is_favorite: true,
      message: 'Дайджест сохранён в избранное и не будет удален через 3 дня',
    };

    const requestMock = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse(toggleResp))
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Unauthorized' }, 401));

    const res = await toggleDigestFavorite(42, 7);
    expect(res).toEqual(toggleResp);
    expect(requestMock).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        url: '/api/digests/42/favorite?user_id=7',
        method: 'PATCH',
        headers: {
          Accept: 'application/json',
          Authorization: 'Bearer jwt-token-123',
        },
      }),
    );

    await expect(toggleDigestFavorite(42, 7)).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });
});
