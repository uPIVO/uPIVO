import { ApiError } from '@/api/client';
import { addInterest } from '@/api/interestsApi';
import { addSource } from '@/api/sourcesApi';
import { clearGuestState, loadGuestState } from './guestStorage';

export interface GuestMigrationResult {
  migratedSources: number;
  migratedInterests: number;
  failedSources: number;
  failedInterests: number;
}

/**
 * Transfers guest draft sources and interests to the authenticated account
 * right after registration, ignoring duplicate (409) conflicts.
 * Always clears local guest storage afterwards.
 */
export async function migrateGuestDataToAccount(
  userId: number,
  signal?: AbortSignal,
): Promise<GuestMigrationResult> {
  const guest = loadGuestState();
  let migratedSources = 0;
  let migratedInterests = 0;
  let failedSources = 0;
  let failedInterests = 0;

  for (const source of guest.sources) {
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
      if (err instanceof ApiError && err.status === 409) {
        continue;
      }
      failedSources += 1;
    }
  }

  for (const interest of guest.interests) {
    try {
      await addInterest(userId, { text: interest.text }, signal);
      migratedInterests += 1;
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 409) {
        continue;
      }
      failedInterests += 1;
    }
  }

  clearGuestState();

  return {
    migratedSources,
    migratedInterests,
    failedSources,
    failedInterests,
  };
}

export function discardGuestDraft(): void {
  clearGuestState();
}
