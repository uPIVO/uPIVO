import type {
  FavoriteCreateRequest,
  FavoriteItemResponse,
  FavoriteUpdateRequest,
  PaginatedFavoritesResponse,
  TargetType,
} from '../types/api';
import { apiRequest } from './client';

export interface FetchFavoritesParams {
  limit?: number;
  offset?: number;
  folderId?: number;
  withoutFolder?: boolean;
  signal?: AbortSignal;
}

export function fetchFavorites(
  params: FetchFavoritesParams = {},
): Promise<PaginatedFavoritesResponse> {
  const query = new URLSearchParams({
    limit: String(params.limit ?? 100),
    offset: String(params.offset ?? 0),
  });
  if (params.folderId !== undefined) {
    query.set('folder_id', String(params.folderId));
  }
  if (params.withoutFolder) {
    query.set('without_folder', 'true');
  }
  return apiRequest<PaginatedFavoritesResponse>(
    `/api/favorites?${query.toString()}`,
    { signal: params.signal },
  );
}

export function addFavorite(
  payload: FavoriteCreateRequest,
  signal?: AbortSignal,
): Promise<FavoriteItemResponse> {
  return apiRequest<FavoriteItemResponse>('/api/favorites', {
    method: 'POST',
    body: payload,
    signal,
  });
}

export function updateFavorite(
  favoriteId: number,
  payload: FavoriteUpdateRequest,
  signal?: AbortSignal,
): Promise<FavoriteItemResponse> {
  return apiRequest<FavoriteItemResponse>(`/api/favorites/${favoriteId}`, {
    method: 'PATCH',
    body: payload,
    signal,
  });
}

export function removeFavoriteById(
  favoriteId: number,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(`/api/favorites/${favoriteId}`, {
    method: 'DELETE',
    signal,
  });
}

export function removeFavoriteByTarget(
  targetType: TargetType,
  targetId: number,
  signal?: AbortSignal,
): Promise<void> {
  const query = new URLSearchParams({
    target_type: targetType,
    target_id: String(targetId),
  });
  return apiRequest<void>(`/api/favorites?${query.toString()}`, {
    method: 'DELETE',
    signal,
  });
}
