import type {
  FeedItemDetail,
  PaginatedFeedResponse,
  SourceType,
} from '../types/api';
import { apiRequest } from './client';

export interface FetchFeedParams {
  userId: number;
  q?: string;
  sourceTypes?: SourceType[];
  sourceIds?: number[];
  topic?: string;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

export function fetchFeed(
  params: FetchFeedParams,
): Promise<PaginatedFeedResponse> {
  const query = new URLSearchParams({
    user_id: String(params.userId),
    limit: String(params.limit ?? 20),
    offset: String(params.offset ?? 0),
  });
  const trimmedQ = params.q?.trim();
  if (trimmedQ) {
    query.set('q', trimmedQ);
  }
  if (params.sourceTypes) {
    for (const sourceType of params.sourceTypes) {
      query.append('source_type', sourceType);
    }
  }
  if (params.sourceIds) {
    for (const sourceId of params.sourceIds) {
      query.append('source_id', String(sourceId));
    }
  }
  const trimmedTopic = params.topic?.trim();
  if (trimmedTopic) {
    query.set('topic', trimmedTopic);
  }
  return apiRequest<PaginatedFeedResponse>(`/api/feed?${query.toString()}`, {
    signal: params.signal,
  });
}

export function fetchFeedItemDetail(
  itemId: number,
  userId: number,
  signal?: AbortSignal,
): Promise<FeedItemDetail> {
  const query = new URLSearchParams({
    user_id: String(userId),
  });
  return apiRequest<FeedItemDetail>(`/api/feed/${itemId}?${query.toString()}`, {
    signal,
  });
}
