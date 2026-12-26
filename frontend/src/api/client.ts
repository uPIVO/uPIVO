import axios from 'axios';

export interface ApiErrorExtra {
  code?: string;
  existingSourceId?: number;
  existingEnabled?: boolean;
  blockReason?: string;
  activeRunSource?: 'manual' | 'onboarding' | null;
  cooldownUntil?: string | null;
  dailyRunsUsed?: number;
  dailyRunsLimit?: number;
  dailyRunsRemaining?: number;
  dailyQuotaResetsAt?: string | null;
}

export class ApiError extends Error {
  status: number;
  detail: string;
  rawDetail?: unknown;
  retryAfterSeconds?: number;
  code?: string;
  existingSourceId?: number;
  existingEnabled?: boolean;
  blockReason?: string;
  activeRunSource?: 'manual' | 'onboarding' | null;
  cooldownUntil?: string | null;
  dailyRunsUsed?: number;
  dailyRunsLimit?: number;
  dailyRunsRemaining?: number;
  dailyQuotaResetsAt?: string | null;

  constructor(
    status: number,
    detail: string,
    rawDetail?: unknown,
    retryAfterSeconds?: number,
    extra?: ApiErrorExtra,
  ) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.rawDetail = rawDetail;
    this.retryAfterSeconds = retryAfterSeconds;
    this.code = extra?.code;
    this.existingSourceId = extra?.existingSourceId;
    this.existingEnabled = extra?.existingEnabled;
    this.blockReason = extra?.blockReason;
    this.activeRunSource = extra?.activeRunSource;
    this.cooldownUntil = extra?.cooldownUntil;
    this.dailyRunsUsed = extra?.dailyRunsUsed;
    this.dailyRunsLimit = extra?.dailyRunsLimit;
    this.dailyRunsRemaining = extra?.dailyRunsRemaining;
    this.dailyQuotaResetsAt = extra?.dailyQuotaResetsAt;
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

type UnauthorizedHandler = () => void;

let onUnauthorized: UnauthorizedHandler | null = null;

export function configureApiClient(options: {
  onUnauthorized: UnauthorizedHandler;
}): void {
  onUnauthorized = options.onUnauthorized;
}

export const httpClient = axios.create({
  withCredentials: true,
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

function extractRetryAfterSeconds(
  data: unknown,
  headers: unknown,
): number | undefined {
  if (
    typeof data === 'object' &&
    data !== null &&
    'retry_after_seconds' in data
  ) {
    const raw = (data as { retry_after_seconds?: unknown }).retry_after_seconds;
    if (typeof raw === 'number' && Number.isFinite(raw) && raw > 0) {
      return Math.ceil(raw);
    }
  }
  if (typeof headers === 'object' && headers !== null) {
    const record = headers as Record<string, unknown>;
    let headerVal: unknown = record['retry-after'] ?? record['Retry-After'];
    if (
      headerVal === undefined &&
      typeof (record as { get?: unknown }).get === 'function'
    ) {
      headerVal = (record as { get: (name: string) => unknown }).get(
        'retry-after',
      );
    }
    if (typeof headerVal === 'string') {
      const parsed = Number(headerVal.trim());
      if (Number.isFinite(parsed) && parsed > 0) {
        return Math.ceil(parsed);
      }
    } else if (
      typeof headerVal === 'number' &&
      Number.isFinite(headerVal) &&
      headerVal > 0
    ) {
      return Math.ceil(headerVal);
    }
  }
  return undefined;
}

function extractErrorDetail(
  status: number,
  data: unknown,
): { detail: string; rawDetail?: unknown } {
  if (typeof data === 'object' && data !== null) {
    const record = data as Record<string, unknown>;
    if ('detail' in record) {
      const detail = record.detail;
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
      if (typeof detail === 'object' && detail !== null) {
        const nested = detail as Record<string, unknown>;
        const nestedMessage =
          parseNonEmptyString(nested.message) ??
          parseNonEmptyString(nested.detail);
        if (nestedMessage) {
          return { detail: nestedMessage, rawDetail: detail };
        }
        return { detail: `Ошибка запроса (${status})`, rawDetail: detail };
      }
    }
    const topLevelMessage = parseNonEmptyString(record.message);
    if (topLevelMessage) {
      return { detail: topLevelMessage, rawDetail: data };
    }
  }
  return { detail: `Ошибка запроса (${status})` };
}

function parseNonNegativeInt(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
    ? value
    : undefined;
}

function parseNonEmptyString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

function extractStructuredErrorFields(data: unknown): ApiErrorExtra {
  if (typeof data !== 'object' || data === null) {
    return {};
  }
  const record = data as Record<string, unknown>;
  const nestedDetail =
    typeof record.detail === 'object' &&
    record.detail !== null &&
    !Array.isArray(record.detail)
      ? (record.detail as Record<string, unknown>)
      : null;
  const code =
    parseNonEmptyString(record.code) ??
    (nestedDetail ? parseNonEmptyString(nestedDetail.code) : undefined);
  const existingSourceId =
    typeof record.existing_source_id === 'number' &&
    Number.isInteger(record.existing_source_id) &&
    record.existing_source_id > 0
      ? record.existing_source_id
      : undefined;
  const existingEnabled =
    typeof record.existing_enabled === 'boolean'
      ? record.existing_enabled
      : undefined;
  const blockReason = parseNonEmptyString(record.block_reason);
  const activeRunSource =
    record.active_run_source === 'manual' ||
    record.active_run_source === 'onboarding'
      ? record.active_run_source
      : record.active_run_source === null
        ? null
        : undefined;
  const cooldownUntil =
    record.cooldown_until === null
      ? null
      : parseNonEmptyString(record.cooldown_until);
  const dailyRunsUsed = parseNonNegativeInt(record.daily_runs_used);
  const dailyRunsLimit = parseNonNegativeInt(record.daily_runs_limit);
  const dailyRunsRemaining = parseNonNegativeInt(record.daily_runs_remaining);
  const dailyQuotaResetsAt =
    record.daily_quota_resets_at === null
      ? null
      : parseNonEmptyString(record.daily_quota_resets_at);
  return {
    code,
    existingSourceId,
    existingEnabled,
    blockReason,
    activeRunSource,
    cooldownUntil,
    dailyRunsUsed,
    dailyRunsLimit,
    dailyRunsRemaining,
    dailyQuotaResetsAt,
  };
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
      const { status, data, headers: responseHeaders } = err.response;
      if (status === 401 && !skipAuth) {
        onUnauthorized?.();
        throw new ApiError(401, 'Сессия истекла, войдите снова');
      }
      const { detail, rawDetail } = extractErrorDetail(status, data);
      const retryAfterSeconds =
        status === 429
          ? extractRetryAfterSeconds(data, responseHeaders)
          : undefined;
      const structuredFields = extractStructuredErrorFields(data);
      throw new ApiError(
        status,
        detail,
        rawDetail,
        retryAfterSeconds,
        structuredFields,
      );
    }

    throw new ApiError(0, 'Нет связи с сервером. Проверьте подключение.');
  }
}
