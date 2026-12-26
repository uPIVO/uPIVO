import { useCallback } from 'react';
import type {
  CreatedFolderResult,
  CreateFolderPayload,
} from '@/components/overlays';
import {
  createGuestFolder,
  getGuestFoldersList,
} from '@/guest/guestSandboxHelpers';
import { useAppDispatch } from '@/store';
import { createFolderThunk, setFolders } from '@/store/favoritesSlice';

export function useCreateFolderAction(
  isDemo: boolean,
  onGuestCreated?: () => void,
) {
  const dispatch = useAppDispatch();

  return useCallback(
    async (payload: CreateFolderPayload): Promise<CreatedFolderResult> => {
      if (isDemo) {
        const created = createGuestFolder(payload.name, payload.description);
        dispatch(setFolders(getGuestFoldersList()));
        onGuestCreated?.();
        return { id: created.id, name: created.name };
      }

      const result = await dispatch(
        createFolderThunk({
          name: payload.name,
          description: payload.description,
        }),
      );
      if (createFolderThunk.fulfilled.match(result)) {
        return { id: result.payload.id, name: result.payload.name };
      }
      throw new Error(result.payload ?? 'Не удалось создать папку');
    },
    [dispatch, isDemo, onGuestCreated],
  );
}
