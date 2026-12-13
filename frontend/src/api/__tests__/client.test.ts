import { AxiosError } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  axiosCanceledError,
  axiosHttpError,
  axiosResponse,
} from '../../test/httpMock';
import {
  ApiError,
  apiRequest,
  configureApiClient,
  httpClient,
  isAbortError,
} from '../client';

describe('apiRequest (axios client)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    configureApiClient({
      getToken: () => null,
      onUnauthorized: () => {},
    });
  });

  it('forwards signal and rethrows DOMException AbortError without wrapping it in ApiError', async () => {
    const abortError = new DOMException('The operation was aborted.', 'AbortError');
    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockRejectedValueOnce(abortError);

    const controller = new AbortController();
    controller.abort();

    const caught = await apiRequest('/api/feed', {
      signal: controller.signal,
    }).catch((err: unknown) => err);

    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/api/feed',
        method: 'GET',
        signal: controller.signal,
      }),
    );
    expect(caught).toBe(abortError);
    expect(caught).not.toBeInstanceOf(ApiError);
    expect(isAbortError(caught)).toBe(true);
  });

  it('rethrows axios CanceledError (ERR_CANCELED) without wrapping it in ApiError', async () => {
    const canceledError = axiosCanceledError();
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(canceledError);

    const controller = new AbortController();
    controller.abort();

    const caught = await apiRequest('/api/feed', {
      signal: controller.signal,
    }).catch((err: unknown) => err);

    expect(caught).toBe(canceledError);
    expect(caught).not.toBeInstanceOf(ApiError);
    expect(isAbortError(caught)).toBe(true);
  });

  it('attaches Bearer token by default and omits it when skipAuth is true', async () => {
    configureApiClient({
      getToken: () => 'secret-token',
      onUnauthorized: () => {},
    });

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse({ ok: true }))
      .mockResolvedValueOnce(axiosResponse({ ok: true }));

    await apiRequest('/api/feed');
    expect(requestSpy).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        headers: expect.objectContaining({
          Authorization: 'Bearer secret-token',
        }),
      }),
    );

    await apiRequest('/api/auth/login', {
      method: 'POST',
      body: { email: 'a@b.ru', password: '123' },
      skipAuth: true,
    });
    const secondCallConfig = requestSpy.mock.calls[1]?.[0];
    expect(secondCallConfig?.headers).not.toHaveProperty('Authorization');
    expect(secondCallConfig?.headers).toHaveProperty(
      'Content-Type',
      'application/json',
    );
  });

  it('calls onUnauthorized on 401 when skipAuth is false, and skips it when skipAuth is true', async () => {
    const onUnauthorized = vi.fn();
    configureApiClient({
      getToken: () => 'expired-token',
      onUnauthorized,
    });

    vi.spyOn(httpClient, 'request')
      .mockRejectedValueOnce(axiosHttpError({ detail: 'Unauthorized' }, 401))
      .mockRejectedValueOnce(
        axiosHttpError({ detail: 'Invalid credentials' }, 401),
      );

    await expect(apiRequest('/api/feed')).rejects.toMatchObject({
      status: 401,
      detail: 'Сессия истекла, войдите снова',
    });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);

    await expect(
      apiRequest('/api/auth/login', { method: 'POST', skipAuth: true }),
    ).rejects.toMatchObject({
      status: 401,
      detail: 'Invalid credentials',
    });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it('extracts string and Pydantic array error details from 4xx/5xx responses into ApiError', async () => {
    vi.spyOn(httpClient, 'request')
      .mockRejectedValueOnce(
        axiosHttpError(
          {
            detail: [{ loc: ['body', 'email'], msg: 'Invalid email format' }],
          },
          422,
        ),
      )
      .mockRejectedValueOnce(axiosHttpError('Internal Server Error', 500));

    const caught422 = await apiRequest('/api/auth/login', {
      method: 'POST',
      skipAuth: true,
    }).catch((err: unknown) => err);
    expect(caught422).toBeInstanceOf(ApiError);
    expect((caught422 as ApiError).status).toBe(422);
    expect((caught422 as ApiError).detail).toBe('Invalid email format');
    expect(Array.isArray((caught422 as ApiError).rawDetail)).toBe(true);

    const caught500 = await apiRequest('/api/feed').catch((err: unknown) => err);
    expect(caught500).toBeInstanceOf(ApiError);
    expect((caught500 as ApiError).status).toBe(500);
    expect((caught500 as ApiError).detail).toBe('Ошибка запроса (500)');
  });

  it('wraps non-abort network errors into ApiError(0)', async () => {
    vi.spyOn(httpClient, 'request').mockRejectedValueOnce(
      new AxiosError('Network Error', AxiosError.ERR_NETWORK),
    );

    const caught = await apiRequest('/api/feed').catch((err: unknown) => err);

    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).status).toBe(0);
    expect((caught as ApiError).detail).toBe(
      'Нет связи с сервером. Проверьте подключение.',
    );
    expect(isAbortError(caught)).toBe(false);
  });

  it('returns undefined for 204 No Content', async () => {
    vi.spyOn(httpClient, 'request').mockResolvedValueOnce(
      axiosResponse(undefined, 204),
    );

    const result = await apiRequest<void>('/api/favorites?target_id=1', {
      method: 'DELETE',
    });
    expect(result).toBeUndefined();
  });
});
