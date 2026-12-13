import type {
  CurrentUserResponse,
  LoginRequest,
  LoginResponse,
} from '../types/api';
import { apiRequest } from './client';

export function login(payload: LoginRequest): Promise<LoginResponse> {
  return apiRequest<LoginResponse>('/api/auth/login', {
    method: 'POST',
    body: payload,
    skipAuth: true,
  });
}

export function fetchCurrentUser(
  signal?: AbortSignal,
): Promise<CurrentUserResponse> {
  return apiRequest<CurrentUserResponse>('/api/auth/me', {
    method: 'GET',
    skipAuth: true,
    signal,
  });
}

export function logout(): Promise<void> {
  return apiRequest<void>('/api/auth/logout', {
    method: 'POST',
    skipAuth: true,
  });
}
