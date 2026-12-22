import type {
  GuestOnboardingCompleteRequest,
  GuestOnboardingCompleteResponse,
  InitialRunStatusResponse,
} from '../types/api';
import { apiRequest } from './client';

export function completeGuestOnboarding(
  payload: GuestOnboardingCompleteRequest,
  signal?: AbortSignal,
): Promise<GuestOnboardingCompleteResponse> {
  return apiRequest<GuestOnboardingCompleteResponse>(
    '/api/onboarding/guest-complete',
    {
      method: 'POST',
      body: payload,
      skipAuth: true,
      signal,
    },
  );
}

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
