import { ApiError, isAbortError } from '@/api/client';
import { addInterest } from '@/api/interestsApi';
import { addSource } from '@/api/sourcesApi';
import {
  clearGuestState,
  loadGuestState,
  saveGuestState,
  type GuestInterest,
  type GuestSource,
} from './guestStorage';

export interface FailedSourceMigrationDetail {
  name: string;
  url: string;
  reason: string;
  status: number;
}

export interface GuestMigrationResult {
  migratedSources: number;
  migratedInterests: number;
  failedSources: number;
  failedInterests: number;
  failedSourceDetails: FailedSourceMigrationDetail[];
}

/**
 * Transfers guest draft sources and interests to the authenticated account
 * right after registration, ignoring duplicate (409) conflicts.
 * Stops on abort and preserves unmigrated/failed items in local guest storage.
 */
export async function migrateGuestDataToAccount(
  userId: number,
  signal?: AbortSignal,
): Promise<GuestMigrationResult> {
  const guest = loadGuestState();
  let migratedSources = 0;
  let migratedInterests = 0;
  const remainingSources: GuestSource[] = [];
  const remainingInterests: GuestInterest[] = [];
  const failedSourceDetails: FailedSourceMigrationDetail[] = [];

  for (let i = 0; i < guest.sources.length; i++) {
    const source = guest.sources[i];
    if (signal?.aborted) {
      remainingSources.push(...guest.sources.slice(i));
      remainingInterests.push(...guest.interests);
      saveGuestState({
        ...guest,
        sources: remainingSources,
        interests: remainingInterests,
      });
      throw new DOMException('Aborted', 'AbortError');
    }
    try {
      await addSource(
        userId,
        {
          type: source.type,
          url: source.url,
          name: source.name || null,
        },
        signal,
      );
      migratedSources += 1;
    } catch (err: unknown) {
      if (isAbortError(err)) {
        remainingSources.push(...guest.sources.slice(i));
        remainingInterests.push(...guest.interests);
        saveGuestState({
          ...guest,
          sources: remainingSources,
          interests: remainingInterests,
        });
        throw err;
      }
      if (err instanceof ApiError && err.status === 409) {
        continue;
      }
      remainingSources.push(source);
      failedSourceDetails.push({
        name: source.name || source.url,
        url: source.url,
        reason:
          err instanceof ApiError
            ? err.detail
            : 'Не удалось перенести источник. Попробуйте позже.',
        status: err instanceof ApiError ? err.status : 0,
      });
    }
  }

  for (let i = 0; i < guest.interests.length; i++) {
    const interest = guest.interests[i];
    if (signal?.aborted) {
      remainingInterests.push(...guest.interests.slice(i));
      saveGuestState({
        ...guest,
        sources: remainingSources,
        interests: remainingInterests,
      });
      throw new DOMException('Aborted', 'AbortError');
    }
    try {
      await addInterest(userId, { text: interest.text }, signal);
      migratedInterests += 1;
    } catch (err: unknown) {
      if (isAbortError(err)) {
        remainingInterests.push(...guest.interests.slice(i));
        saveGuestState({
          ...guest,
          sources: remainingSources,
          interests: remainingInterests,
        });
        throw err;
      }
      if (err instanceof ApiError && err.status === 409) {
        continue;
      }
      remainingInterests.push(interest);
    }
  }

  const failedSources = remainingSources.length;
  const failedInterests = remainingInterests.length;

  if (failedSources === 0 && failedInterests === 0) {
    clearGuestState();
  } else {
    saveGuestState({
      ...guest,
      sources: remainingSources,
      interests: remainingInterests,
    });
  }

  return {
    migratedSources,
    migratedInterests,
    failedSources,
    failedInterests,
    failedSourceDetails,
  };
}

export function discardGuestDraft(): void {
  clearGuestState();
}
