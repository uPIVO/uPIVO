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

  it('enables withCredentials and never attaches an Authorization header', async () => {
    expect(httpClient.defaults.withCredentials).toBe(true);

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockResolvedValueOnce(axiosResponse({ ok: true }))
      .mockResolvedValueOnce(axiosResponse({ ok: true }));

    await apiRequest('/api/feed');
    const firstCallConfig = requestSpy.mock.calls[0]?.[0];
    expect(firstCallConfig?.headers).not.toHaveProperty('Authorization');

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

  it('extracts code and message from nested detail object (e.g. 403 GUEST_NOT_ALLOWED) and preserves flat code/detail compatibility', async () => {
    const guestMsg = 'Для импорта подписок нужен аккаунт Upivo.';
    const nestedDetail = {
      code: 'GUEST_NOT_ALLOWED',
      message: guestMsg,
    };

    vi.spyOn(httpClient, 'request')
      .mockRejectedValueOnce(axiosHttpError({ detail: nestedDetail }, 403))
      .mockRejectedValueOnce(
        axiosHttpError(
          {
            code: 'ALREADY_SUBSCRIBED',
            detail: 'Вы уже подписаны на этот источник',
          },
          409,
        ),
      );

    const caughtNested = await apiRequest('/api/source-import/capabilities').catch(
      (err: unknown) => err,
    );
    expect(caughtNested).toBeInstanceOf(ApiError);
    expect((caughtNested as ApiError).status).toBe(403);
    expect((caughtNested as ApiError).code).toBe('GUEST_NOT_ALLOWED');
    expect((caughtNested as ApiError).detail).toBe(guestMsg);
    expect((caughtNested as ApiError).rawDetail).toEqual(nestedDetail);

    const caughtFlat = await apiRequest('/api/users/3/sources', {
      method: 'POST',
    }).catch((err: unknown) => err);
    expect(caughtFlat).toBeInstanceOf(ApiError);
    expect((caughtFlat as ApiError).status).toBe(409);
    expect((caughtFlat as ApiError).code).toBe('ALREADY_SUBSCRIBED');
    expect((caughtFlat as ApiError).detail).toBe(
      'Вы уже подписаны на этот источник',
    );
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
