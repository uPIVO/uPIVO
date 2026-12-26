import type {
  InterestCreateRequest,
  InterestReplaceRequest,
  InterestReplaceResponse,
  InterestResponse,
  InterestsRecalculationStatusResponse,
  InterestUpdateRequest,
} from '../types/api';
import { apiRequest } from './client';

export function fetchInterests(
  userId: number,
  signal?: AbortSignal,
): Promise<InterestResponse[]> {
  return apiRequest<InterestResponse[]>(`/api/users/${userId}/interests`, {
    signal,
  });
}

export function addInterest(
  userId: number,
  payload: InterestCreateRequest,
  signal?: AbortSignal,
): Promise<InterestResponse> {
  return apiRequest<InterestResponse>(`/api/users/${userId}/interests`, {
    method: 'POST',
    body: payload,
    signal,
  });
}

export function updateInterest(
  userId: number,
  interestId: number,
  payload: InterestUpdateRequest,
  signal?: AbortSignal,
): Promise<InterestResponse> {
  return apiRequest<InterestResponse>(
    `/api/users/${userId}/interests/${interestId}`,
    {
      method: 'PATCH',
      body: payload,
      signal,
    },
  );
}

export function deleteInterest(
  userId: number,
  interestId: number,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(`/api/users/${userId}/interests/${interestId}`, {
    method: 'DELETE',
    signal,
  });
}

export function replaceInterests(
  userId: number,
  payload: InterestReplaceRequest,
  signal?: AbortSignal,
): Promise<InterestReplaceResponse> {
  return apiRequest<InterestReplaceResponse>(`/api/users/${userId}/interests`, {
    method: 'PUT',
    body: payload,
    signal,
  });
}

export function fetchInterestsRecalculationStatus(
  userId: number,
  signal?: AbortSignal,
): Promise<InterestsRecalculationStatusResponse> {
  return apiRequest<InterestsRecalculationStatusResponse>(
    `/api/users/${userId}/interests/recalculation-status`,
    {
      signal,
    },
  );
}
