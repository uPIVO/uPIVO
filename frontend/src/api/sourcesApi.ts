import type {
  SourceAttachRequest,
  SourceBatchSyncRequest,
  SourceBatchSyncResponse,
  SourceLinkResponse,
  SourcePreviewRequest,
  SourcePreviewResponse,
  SourceQuotaResponse,
  SourceUpdateRequest,
} from '../types/api';
import { apiRequest } from './client';

export function previewSource(
  payload: SourcePreviewRequest,
  signal?: AbortSignal,
): Promise<SourcePreviewResponse> {
  return apiRequest<SourcePreviewResponse>('/api/sources/preview', {
    method: 'POST',
    body: payload,
    skipAuth: true,
    signal,
  });
}

export function fetchSources(
  userId: number,
  signal?: AbortSignal,
): Promise<SourceLinkResponse[]> {
  return apiRequest<SourceLinkResponse[]>(`/api/users/${userId}/sources`, {
    signal,
  });
}

export function addSource(
  userId: number,
  payload: SourceAttachRequest,
  signal?: AbortSignal,
): Promise<SourceLinkResponse> {
  return apiRequest<SourceLinkResponse>(`/api/users/${userId}/sources`, {
    method: 'POST',
    body: payload,
    signal,
  });
}

export function updateSource(
  userId: number,
  sourceId: number,
  payload: SourceUpdateRequest,
  signal?: AbortSignal,
): Promise<SourceLinkResponse> {
  return apiRequest<SourceLinkResponse>(
    `/api/users/${userId}/sources/${sourceId}`,
    {
      method: 'PATCH',
      body: payload,
      signal,
    },
  );
}

export function deleteSource(
  userId: number,
  sourceId: number,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(`/api/users/${userId}/sources/${sourceId}`, {
    method: 'DELETE',
    signal,
  });
}

export function checkSource(
  userId: number,
  sourceId: number,
  signal?: AbortSignal,
): Promise<SourceLinkResponse> {
  return apiRequest<SourceLinkResponse>(
    `/api/users/${userId}/sources/${sourceId}/check`,
    {
      method: 'POST',
      signal,
    },
  );
}

export function fetchSourceQuota(
  userId: number,
  signal?: AbortSignal,
): Promise<SourceQuotaResponse> {
  return apiRequest<SourceQuotaResponse>(
    `/api/users/${userId}/sources/quota`,
    {
      signal,
    },
  );
}

export function batchSyncSources(
  userId: number,
  payload: SourceBatchSyncRequest,
  signal?: AbortSignal,
): Promise<SourceBatchSyncResponse> {
  return apiRequest<SourceBatchSyncResponse>(
    `/api/users/${userId}/sources/batch-sync`,
    {
      method: 'POST',
      body: payload,
      signal,
    },
  );
}
