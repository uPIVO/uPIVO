import type {
  SourceCatalogResponse,
  SourceSearchResponse,
  SupportedPlatform,
  TelegramFolderRequest,
  TelegramFolderResponse,
} from '../types/api';
import { apiRequest } from './client';

export function fetchSourceCatalog(
  platform: SupportedPlatform,
  category?: string,
  signal?: AbortSignal,
): Promise<SourceCatalogResponse> {
  const params = new URLSearchParams({ platform });
  if (category) {
    params.set('category', category);
  }
  return apiRequest<SourceCatalogResponse>(
    `/api/source-discovery/catalog?${params.toString()}`,
    { signal },
  );
}

export function searchSourceDiscovery(
  platform: SupportedPlatform,
  query: string,
  limit?: number,
  signal?: AbortSignal,
): Promise<SourceSearchResponse> {
  const params = new URLSearchParams({ platform, q: query });
  if (limit !== undefined) {
    params.set('limit', String(limit));
  }
  return apiRequest<SourceSearchResponse>(
    `/api/source-discovery/search?${params.toString()}`,
    { signal },
  );
}

export function importTelegramFolder(
  payload: TelegramFolderRequest,
  signal?: AbortSignal,
): Promise<TelegramFolderResponse> {
  return apiRequest<TelegramFolderResponse>(
    '/api/source-discovery/telegram/folder',
    {
      method: 'POST',
      body: payload,
      signal,
    },
  );
}
