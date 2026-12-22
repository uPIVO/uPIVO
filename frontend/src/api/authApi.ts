import type {
  ChangePasswordRequest,
  CurrentUserResponse,
  LoginRequest,
  LoginResponse,
  RegisteredUserResponse,
  RegisterRequest,
} from '../types/api';
import { apiRequest } from './client';

export function register(
  payload: RegisterRequest,
  signal?: AbortSignal,
): Promise<RegisteredUserResponse> {
  return apiRequest<RegisteredUserResponse>('/api/auth/register', {
    method: 'POST',
    body: payload,
    skipAuth: true,
    signal,
  });
}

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

export function changePassword(
  payload: ChangePasswordRequest,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>('/api/auth/change-password', {
    method: 'POST',
    body: payload,
    signal,
  });
}

export function upgradeGuest(
  payload: RegisterRequest,
  signal?: AbortSignal,
): Promise<LoginResponse> {
  return apiRequest<LoginResponse>('/api/auth/guest/upgrade', {
    method: 'POST',
    body: payload,
    signal,
  });
}

export function deleteAccount(signal?: AbortSignal): Promise<void> {
  return apiRequest<void>('/api/auth/me', {
    method: 'DELETE',
    signal,
  });
}
