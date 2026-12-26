import type {
  AccountImportPlatform,
  ImportSessionResponse,
  OAuthCompleteRequest,
  OAuthCompleteResponse,
  OAuthStartRequest,
  OAuthStartResponse,
  SourceImportCapabilities,
  TelegramImportCancelRequest,
  TelegramImportStartRequest,
  TelegramImportStartResponse,
  TelegramImportVerifyCodeRequest,
  TelegramImportVerifyPasswordRequest,
  TelegramImportVerifyResponse,
} from '../types/api';
import { apiRequest } from './client';

export function fetchSourceImportCapabilities(
  signal?: AbortSignal,
): Promise<SourceImportCapabilities> {
  return apiRequest<SourceImportCapabilities>(
    '/api/source-import/capabilities',
    { signal },
  );
}

export function startOAuthImport(
  platform: AccountImportPlatform,
  payload: OAuthStartRequest,
  signal?: AbortSignal,
): Promise<OAuthStartResponse> {
  return apiRequest<OAuthStartResponse>(
    `/api/source-import/${platform}/oauth/start`,
    {
      method: 'POST',
      body: payload,
      signal,
    },
  );
}

export function completeOAuthImport(
  platform: AccountImportPlatform,
  payload: OAuthCompleteRequest,
  signal?: AbortSignal,
): Promise<OAuthCompleteResponse> {
  return apiRequest<OAuthCompleteResponse>(
    `/api/source-import/${platform}/oauth/complete`,
    {
      method: 'POST',
      body: payload,
      signal,
    },
  );
}

export function startTelegramImport(
  payload: TelegramImportStartRequest,
  signal?: AbortSignal,
): Promise<TelegramImportStartResponse> {
  return apiRequest<TelegramImportStartResponse>(
    '/api/source-import/telegram/start',
    {
      method: 'POST',
      body: payload,
      signal,
    },
  );
}

export function verifyTelegramImportCode(
  payload: TelegramImportVerifyCodeRequest,
  signal?: AbortSignal,
): Promise<TelegramImportVerifyResponse> {
  return apiRequest<TelegramImportVerifyResponse>(
    '/api/source-import/telegram/verify-code',
    {
      method: 'POST',
      body: payload,
      signal,
    },
  );
}

export function verifyTelegramImportPassword(
  payload: TelegramImportVerifyPasswordRequest,
  signal?: AbortSignal,
): Promise<TelegramImportVerifyResponse> {
  return apiRequest<TelegramImportVerifyResponse>(
    '/api/source-import/telegram/verify-password',
    {
      method: 'POST',
      body: payload,
      signal,
    },
  );
}

export function cancelTelegramImport(
  payload: TelegramImportCancelRequest,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>('/api/source-import/telegram/cancel', {
    method: 'POST',
    body: payload,
    signal,
  });
}

export function fetchImportSession(
  importSessionId: string,
  signal?: AbortSignal,
): Promise<ImportSessionResponse> {
  return apiRequest<ImportSessionResponse>(
    `/api/source-import/sessions/${encodeURIComponent(importSessionId)}`,
    { signal },
  );
}

export function deleteImportSession(
  importSessionId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(
    `/api/source-import/sessions/${encodeURIComponent(importSessionId)}`,
    {
      method: 'DELETE',
      signal,
    },
  );
}
