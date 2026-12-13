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
  if (typeof DOMException !== 'undefined' && err instanceof DOMException) {
    return err.name === 'AbortError';
  }
  return err instanceof Error && err.name === 'AbortError';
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

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  skipAuth?: boolean;
  signal?: AbortSignal;
}

async function extractErrorDetail(
  response: Response,
): Promise<{ detail: string; rawDetail?: unknown }> {
  try {
    const data = (await response.json()) as { detail?: unknown };
    if (typeof data.detail === 'string' && data.detail.trim()) {
      return { detail: data.detail, rawDetail: data.detail };
    }
    if (Array.isArray(data.detail) && data.detail.length > 0) {
      const first = data.detail[0] as { msg?: string };
      if (first?.msg) {
        return { detail: first.msg, rawDetail: data.detail };
      }
      return { detail: `Ошибка запроса (${response.status})`, rawDetail: data.detail };
    }
  } catch {
    // Ignore JSON parse errors on non-JSON error responses
  }
  return { detail: `Ошибка запроса (${response.status})` };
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

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (err: unknown) {
    if (isAbortError(err)) {
      throw err;
    }
    throw new ApiError(0, 'Нет связи с сервером. Проверьте подключение.');
  }

  if (response.status === 401 && !skipAuth) {
    onUnauthorized?.();
    throw new ApiError(401, 'Сессия истекла, войдите снова');
  }

  if (!response.ok) {
    const { detail, rawDetail } = await extractErrorDetail(response);
    throw new ApiError(response.status, detail, rawDetail);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}
