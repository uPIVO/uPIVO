import axios from 'axios';

export class ApiError extends Error {
  status: number;
  detail: string;
  rawDetail?: unknown;

  constructor(status: number, detail: string, rawDetail?: unknown) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.rawDetail = rawDetail;
  }
}

export function isAbortError(err: unknown): boolean {
  if (axios.isCancel(err)) {
    return true;
  }
  if (axios.isAxiosError(err) && err.code === 'ERR_CANCELED') {
    return true;
  }
  if (typeof DOMException !== 'undefined' && err instanceof DOMException) {
    return err.name === 'AbortError';
  }
  return (
    err instanceof Error &&
    (err.name === 'AbortError' || err.name === 'CanceledError')
  );
}

type TokenGetter = () => string | null;
type UnauthorizedHandler = () => void;

let getToken: TokenGetter = () => null;
let onUnauthorized: UnauthorizedHandler | null = null;

export function configureApiClient(options: {
  getToken: TokenGetter;
  onUnauthorized: UnauthorizedHandler;
}): void {
  getToken = options.getToken;
  onUnauthorized = options.onUnauthorized;
}

export const httpClient = axios.create({
  headers: {
    Accept: 'application/json',
  },
});

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  skipAuth?: boolean;
  signal?: AbortSignal;
}

function extractErrorDetail(
  status: number,
  data: unknown,
): { detail: string; rawDetail?: unknown } {
  if (typeof data === 'object' && data !== null && 'detail' in data) {
    const detail = (data as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) {
      return { detail, rawDetail: detail };
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first: unknown = detail[0];
      if (
        typeof first === 'object' &&
        first !== null &&
        'msg' in first &&
        typeof (first as { msg?: unknown }).msg === 'string' &&
        (first as { msg: string }).msg.trim()
      ) {
        return { detail: (first as { msg: string }).msg, rawDetail: detail };
      }
      return { detail: `Ошибка запроса (${status})`, rawDetail: detail };
    }
  }
  return { detail: `Ошибка запроса (${status})` };
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { method = 'GET', body, skipAuth = false, signal } = options;
  const headers: Record<string, string> = {
    Accept: 'application/json',
  };

  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  if (!skipAuth) {
    const token = getToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  try {
    const response = await httpClient.request<T>({
      url: path,
      method,
      headers,
      data: body,
      signal,
    });

    if (response.status === 204) {
      return undefined as T;
    }

    return response.data;
  } catch (err: unknown) {
    if (isAbortError(err)) {
      throw err;
    }

    if (axios.isAxiosError(err) && err.response) {
      const { status, data } = err.response;
      if (status === 401 && !skipAuth) {
        onUnauthorized?.();
        throw new ApiError(401, 'Сессия истекла, войдите снова');
      }
      const { detail, rawDetail } = extractErrorDetail(status, data);
      throw new ApiError(status, detail, rawDetail);
    }

    throw new ApiError(0, 'Нет связи с сервером. Проверьте подключение.');
  }
}
