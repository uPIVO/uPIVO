import type { FeedbackResponse, FeedbackType, TargetType } from '../types/api';
import { apiRequest } from './client';

export function fetchFeedbackBatch(
  userId: number,
  kind: TargetType,
  unitIds: number[],
  signal?: AbortSignal,
): Promise<FeedbackResponse[]> {
  if (unitIds.length === 0) {
    return Promise.resolve([]);
  }
  const query = new URLSearchParams({ kind });
  for (const id of unitIds) {
    query.append('unit_id', String(id));
  }
  return apiRequest<FeedbackResponse[]>(
    `/api/users/${userId}/feedback?${query.toString()}`,
    { signal },
  );
}

export function putFeedback(
  userId: number,
  kind: TargetType,
  unitId: number,
  reaction: FeedbackType,
): Promise<FeedbackResponse> {
  return apiRequest<FeedbackResponse>(
    `/api/users/${userId}/feedback/${kind}/${unitId}`,
    {
      method: 'PUT',
      body: { reaction },
    },
  );
}

export function deleteFeedback(
  userId: number,
  kind: TargetType,
  unitId: number,
): Promise<void> {
  return apiRequest<void>(`/api/users/${userId}/feedback/${kind}/${unitId}`, {
    method: 'DELETE',
  });
}
