import type { InitialRunStatusResponse } from '../types/api';
import { apiRequest } from './client';

export function completeOnboarding(
  signal?: AbortSignal,
): Promise<InitialRunStatusResponse> {
  return apiRequest<InitialRunStatusResponse>('/api/onboarding/complete', {
    method: 'POST',
    signal,
  });
}

export function fetchInitialRunStatus(
  signal?: AbortSignal,
): Promise<InitialRunStatusResponse> {
  return apiRequest<InitialRunStatusResponse>('/api/onboarding/initial-run', {
    method: 'GET',
    signal,
  });
}

export function retryInitialRun(
  signal?: AbortSignal,
): Promise<InitialRunStatusResponse> {
  return apiRequest<InitialRunStatusResponse>(
    '/api/onboarding/initial-run/retry',
    {
      method: 'POST',
      signal,
    },
  );
}
