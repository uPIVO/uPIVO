import type {
  FolderCreateRequest,
  FolderResponse,
  FolderUpdateRequest,
} from '../types/api';
import { apiRequest } from './client';

export function fetchFolders(
  userId: number,
  signal?: AbortSignal,
): Promise<FolderResponse[]> {
  return apiRequest<FolderResponse[]>(`/api/users/${userId}/topics`, {
    signal,
  });
}

export function createFolder(
  userId: number,
  payload: FolderCreateRequest,
  signal?: AbortSignal,
): Promise<FolderResponse> {
  return apiRequest<FolderResponse>(`/api/users/${userId}/topics`, {
    method: 'POST',
    body: payload,
    signal,
  });
}

export function updateFolder(
  userId: number,
  folderId: number,
  payload: FolderUpdateRequest,
  signal?: AbortSignal,
): Promise<FolderResponse> {
  return apiRequest<FolderResponse>(
    `/api/users/${userId}/topics/${folderId}`,
    {
      method: 'PATCH',
      body: payload,
      signal,
    },
  );
}

export function deleteFolder(
  userId: number,
  folderId: number,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(`/api/users/${userId}/topics/${folderId}`, {
    method: 'DELETE',
    signal,
  });
}

export function addFolderItem(
  userId: number,
  folderId: number,
  feedItemId: number,
  signal?: AbortSignal,
): Promise<FolderResponse> {
  return apiRequest<FolderResponse>(
    `/api/users/${userId}/topics/${folderId}/items`,
    {
      method: 'POST',
      body: { feed_item_id: feedItemId },
      signal,
    },
  );
}

export function removeFolderItem(
  userId: number,
  folderId: number,
  feedItemId: number,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(
    `/api/users/${userId}/topics/${folderId}/items/${feedItemId}`,
    {
      method: 'DELETE',
      signal,
    },
  );
}
