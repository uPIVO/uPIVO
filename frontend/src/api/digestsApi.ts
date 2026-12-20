import type {
  DigestCreateRequest,
  DigestDetailResponse,
  DigestListItem,
  DigestSettingsResponse,
  DigestSettingsUpdateRequest,
  DigestToggleFavoriteRequest,
  DigestToggleFavoriteResponse,
  DigestType,
} from '../types/api';
import { apiRequest } from './client';

export function fetchDigests(params: {
  userId: number;
  type?: DigestType;
  onlyFavorites?: boolean;
  signal?: AbortSignal;
}): Promise<DigestListItem[]> {
  const query = new URLSearchParams({
    user_id: String(params.userId),
  });
  if (params.type) {
    query.set('type', params.type);
  }
  if (params.onlyFavorites !== undefined) {
    query.set('only_favorites', String(params.onlyFavorites));
  }
  return apiRequest<DigestListItem[]>(`/api/digests?${query.toString()}`, {
    signal: params.signal,
  });
}

export function fetchDigestDetail(
  digestId: number,
  userId: number,
  signal?: AbortSignal,
): Promise<DigestDetailResponse> {
  const query = new URLSearchParams({
    user_id: String(userId),
  });
  return apiRequest<DigestDetailResponse>(
    `/api/digests/${digestId}?${query.toString()}`,
    { signal },
  );
}

export function generateDigest(
  payload: DigestCreateRequest,
  signal?: AbortSignal,
): Promise<DigestDetailResponse> {
  return apiRequest<DigestDetailResponse>('/api/digests/generate', {
    method: 'POST',
    body: payload,
    signal,
  });
}

export function deleteDigest(
  digestId: number,
  userId: number,
  signal?: AbortSignal,
): Promise<void> {
  const query = new URLSearchParams({
    user_id: String(userId),
  });
  return apiRequest<void>(`/api/digests/${digestId}?${query.toString()}`, {
    method: 'DELETE',
    signal,
  });
}

export function fetchDigestSettings(
  userId: number,
  signal?: AbortSignal,
): Promise<DigestSettingsResponse> {
  const query = new URLSearchParams({
    user_id: String(userId),
  });
  return apiRequest<DigestSettingsResponse>(
    `/api/digests/settings?${query.toString()}`,
    { signal },
  );
}

export function updateDigestSettings(
  userId: number,
  payload: DigestSettingsUpdateRequest,
  signal?: AbortSignal,
): Promise<DigestSettingsResponse> {
  const query = new URLSearchParams({
    user_id: String(userId),
  });
  return apiRequest<DigestSettingsResponse>(
    `/api/digests/settings?${query.toString()}`,
    {
      method: 'PUT',
      body: payload,
      signal,
    },
  );
}

export function toggleDigestFavorite(
  digestId: number,
  userId: number,
  body?: DigestToggleFavoriteRequest,
  signal?: AbortSignal,
): Promise<DigestToggleFavoriteResponse> {
  const query = new URLSearchParams({
    user_id: String(userId),
  });
  return apiRequest<DigestToggleFavoriteResponse>(
    `/api/digests/${digestId}/favorite?${query.toString()}`,
    {
      method: 'PATCH',
      body,
      signal,
    },
  );
}
