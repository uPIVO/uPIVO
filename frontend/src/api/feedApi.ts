import type { FeedItemDetail, PaginatedFeedResponse } from '../types/api';
import { apiRequest } from './client';

export function fetchFeed(params: {
  userId: number;
  limit?: number;
  offset?: number;
}): Promise<PaginatedFeedResponse> {
  const query = new URLSearchParams({
    user_id: String(params.userId),
    limit: String(params.limit ?? 20),
    offset: String(params.offset ?? 0),
  });
  return apiRequest<PaginatedFeedResponse>(`/api/feed?${query.toString()}`);
}

export function fetchFeedItemDetail(
  itemId: number,
  userId: number,
): Promise<FeedItemDetail> {
  const query = new URLSearchParams({
    user_id: String(userId),
  });
  return apiRequest<FeedItemDetail>(`/api/feed/${itemId}?${query.toString()}`);
}
