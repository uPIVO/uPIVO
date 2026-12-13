import type {
  FavoriteCreateRequest,
  FavoriteItemResponse,
  PaginatedFavoritesResponse,
  TargetType,
} from '../types/api';
import { apiRequest } from './client';

export function fetchFavorites(
  limit = 100,
  offset = 0,
  signal?: AbortSignal,
): Promise<PaginatedFavoritesResponse> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return apiRequest<PaginatedFavoritesResponse>(
    `/api/favorites?${query.toString()}`,
    { signal },
  );
}

export function addFavorite(
  payload: FavoriteCreateRequest,
): Promise<FavoriteItemResponse> {
  return apiRequest<FavoriteItemResponse>('/api/favorites', {
    method: 'POST',
    body: payload,
  });
}

export function removeFavoriteByTarget(
  targetType: TargetType,
  targetId: number,
): Promise<void> {
  const query = new URLSearchParams({
    target_type: targetType,
    target_id: String(targetId),
  });
  return apiRequest<void>(`/api/favorites?${query.toString()}`, {
    method: 'DELETE',
  });
}
