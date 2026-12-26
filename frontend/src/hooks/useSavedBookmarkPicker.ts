import { useCallback, useMemo, useRef, useState } from 'react';
import type { FolderPickerOption } from '@/components/overlays';
import {
  removeGuestBookmark,
  upsertGuestBookmark,
} from '@/guest/guestFeedHelpers';
import {
  getGuestFavoriteDigests,
  getGuestFavoritesList,
  getGuestFoldersList,
  toggleGuestDigestFavorite,
} from '@/guest/guestSandboxHelpers';
import { useCreateFolderAction } from '@/hooks/useCreateFolderAction';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  restoreFavoriteDigestLocal,
  setFavoriteDigests,
  toggleDigestFavoriteThunk,
  updateDigestFavoriteLocal,
} from '@/store/digestsSlice';
import {
  createFavoriteThunk,
  deleteFavoriteThunk,
  moveFavoriteToFolderThunk,
  setFavorites,
  setFolders,
} from '@/store/favoritesSlice';
import { setBookmarkedKey } from '@/store/feedSlice';
import {
  selectFavoritesFolders,
  selectFolderCounts,
} from '@/store/selectors';
import { registerUndoCallback, showToast } from '@/store/uiSlice';
import type { DigestListItem, FavoriteItemResponse } from '@/types/api';

type SavedPickerTarget =
  | { kind: 'article'; favorite: FavoriteItemResponse }
  | { kind: 'digest'; digest: DigestListItem };

export function useSavedBookmarkPicker(isGuest: boolean) {
  const dispatch = useAppDispatch();
  const folders = useAppSelector(selectFavoritesFolders);
  const folderCounts = useAppSelector(selectFolderCounts);

  const [target, setTarget] = useState<SavedPickerTarget | null>(null);
  const [saving, setSaving] = useState(false);
  const [removing, setRemoving] = useState(false);
  const busyRef = useRef(false);

  const folderOptions = useMemo<FolderPickerOption[]>(
    () =>
      folders.map((folder) => ({
        id: folder.id,
        name: folder.name,
        count: folderCounts.get(folder.id) ?? 0,
      })),
    [folders, folderCounts],
  );

  const syncGuestLists = useCallback(() => {
    dispatch(setFavorites(getGuestFavoritesList()));
    dispatch(setFavoriteDigests(getGuestFavoriteDigests()));
    dispatch(setFolders(getGuestFoldersList()));
  }, [dispatch]);

  const handleCreateFolder = useCreateFolderAction(isGuest);

  const openArticlePicker = useCallback((favorite: FavoriteItemResponse) => {
    setTarget({ kind: 'article', favorite });
  }, []);

  const openDigestPicker = useCallback((digest: DigestListItem) => {
    setTarget({ kind: 'digest', digest });
  }, []);

  const closePicker = useCallback(() => {
    if (busyRef.current) {
      return;
    }
    setTarget(null);
  }, []);

  const selectedFolderId =
    target === null
      ? null
      : target.kind === 'article'
        ? (target.favorite.folder_id ?? null)
        : (target.digest.folder_id ?? null);

  const handleSelectFolder = useCallback(
    async (folderId: number | null, folderNameOverride?: string) => {
      if (!target || busyRef.current) {
        return;
      }

      const previousFolderId =
        target.kind === 'article'
          ? (target.favorite.folder_id ?? null)
          : (target.digest.folder_id ?? null);

      if (folderId === previousFolderId) {
        setTarget(null);
        return;
      }

      const folderName =
        folderId === null
          ? 'Без папки'
          : (folderNameOverride?.trim() ||
            folders.find((f) => f.id === folderId)?.name ||
            'выбранную папку');
      const movedMessage =
        folderId === null
          ? 'Перенесено в «Без папки»'
          : `Перенесено в «${folderName}»`;

      if (target.kind === 'article') {
        const fav = target.favorite;
        if (isGuest) {
          upsertGuestBookmark(fav.target_type, fav.target_id, folderId);
          syncGuestLists();
          setTarget(null);
          const undoKey = registerUndoCallback(() => {
            upsertGuestBookmark(fav.target_type, fav.target_id, previousFolderId);
            syncGuestLists();
          });
          dispatch(
            showToast({
              message: movedMessage,
              tone: 'undo',
              undoLabel: 'Отменить',
              undoKey,
            }),
          );
          return;
        }

        busyRef.current = true;
        setSaving(true);
        try {
          const result = await dispatch(
            moveFavoriteToFolderThunk({ favoriteId: fav.id, folderId }),
          );
          if (moveFavoriteToFolderThunk.rejected.match(result)) {
            if (!result.meta.aborted) {
              dispatch(
                showToast({
                  message: result.payload ?? 'Не удалось перенести материал',
                  tone: 'error',
                }),
              );
            }
            return;
          }

          setTarget(null);
          const undoKey = registerUndoCallback(() => {
            void dispatch(
              moveFavoriteToFolderThunk({
                favoriteId: fav.id,
                folderId: previousFolderId,
              }),
            ).then((action) => {
              if (moveFavoriteToFolderThunk.rejected.match(action)) {
                dispatch(
                  showToast({
                    message: 'Не удалось отменить перенос',
                    tone: 'error',
                  }),
                );
              }
            });
          });
          dispatch(
            showToast({
              message: movedMessage,
              tone: 'undo',
              undoLabel: 'Отменить',
              undoKey,
            }),
          );
        } finally {
          busyRef.current = false;
          setSaving(false);
        }
        return;
      }

      const digest = target.digest;
      if (isGuest) {
        toggleGuestDigestFavorite(digest.id, true, folderId);
        syncGuestLists();
        setTarget(null);
        const undoKey = registerUndoCallback(() => {
          toggleGuestDigestFavorite(digest.id, true, previousFolderId);
          syncGuestLists();
        });
        dispatch(
          showToast({
            message: movedMessage,
            tone: 'undo',
            undoLabel: 'Отменить',
            undoKey,
          }),
        );
        return;
      }

      busyRef.current = true;
      setSaving(true);
      try {
        const result = await dispatch(
          toggleDigestFavoriteThunk({
            digestId: digest.id,
            body: { is_favorite: true, folder_id: folderId },
          }),
        );
        if (toggleDigestFavoriteThunk.rejected.match(result)) {
          if (!result.meta.aborted) {
            dispatch(
              showToast({
                message: result.payload ?? 'Не удалось перенести дайджест',
                tone: 'error',
              }),
            );
          }
          return;
        }

        setTarget(null);
        const undoKey = registerUndoCallback(() => {
          void dispatch(
            toggleDigestFavoriteThunk({
              digestId: digest.id,
              body: { is_favorite: true, folder_id: previousFolderId },
            }),
          ).then((action) => {
            if (toggleDigestFavoriteThunk.rejected.match(action)) {
              dispatch(
                showToast({
                  message: 'Не удалось отменить перенос',
                  tone: 'error',
                }),
              );
            }
          });
        });
        dispatch(
          showToast({
            message: movedMessage,
            tone: 'undo',
            undoLabel: 'Отменить',
            undoKey,
          }),
        );
      } finally {
        busyRef.current = false;
        setSaving(false);
      }
    },
    [target, folders, isGuest, dispatch, syncGuestLists],
  );

  const handleRemove = useCallback(async () => {
    if (!target || busyRef.current) {
      return;
    }

    if (target.kind === 'article') {
      const fav = target.favorite;
      const targetKey = `${fav.target_type}:${fav.target_id}`;
      const previousFolderId = fav.folder_id ?? null;

      if (isGuest) {
        const removedFolderId = removeGuestBookmark(
          fav.target_type,
          fav.target_id,
        );
        syncGuestLists();
        dispatch(setBookmarkedKey({ key: targetKey, value: false }));
        setTarget(null);
        const undoKey = registerUndoCallback(() => {
          upsertGuestBookmark(fav.target_type, fav.target_id, removedFolderId);
          syncGuestLists();
          dispatch(setBookmarkedKey({ key: targetKey, value: true }));
        });
        dispatch(
          showToast({
            message: 'Материал убран из избранного',
            tone: 'undo',
            undoLabel: 'Отменить',
            undoKey,
          }),
        );
        return;
      }

      busyRef.current = true;
      setRemoving(true);
      try {
        const result = await dispatch(deleteFavoriteThunk(fav.id));
        if (deleteFavoriteThunk.rejected.match(result)) {
          if (!result.meta.aborted) {
            dispatch(
              showToast({
                message: result.payload ?? 'Не удалось убрать материал',
                tone: 'error',
              }),
            );
          }
          return;
        }

        dispatch(setBookmarkedKey({ key: targetKey, value: false }));
        setTarget(null);
        const undoKey = registerUndoCallback(() => {
          dispatch(setBookmarkedKey({ key: targetKey, value: true }));
          void dispatch(
            createFavoriteThunk({
              target_type: fav.target_type,
              target_id: fav.target_id,
              folder_id: previousFolderId,
            }),
          ).then((action) => {
            if (createFavoriteThunk.rejected.match(action)) {
              dispatch(setBookmarkedKey({ key: targetKey, value: false }));
              dispatch(
                showToast({
                  message: 'Не удалось восстановить закладку',
                  tone: 'error',
                }),
              );
            }
          });
        });
        dispatch(
          showToast({
            message: 'Материал убран из избранного',
            tone: 'undo',
            undoLabel: 'Отменить',
            undoKey,
          }),
        );
      } finally {
        busyRef.current = false;
        setRemoving(false);
      }
      return;
    }

    const digest = target.digest;
    const previousFolderId = digest.folder_id ?? null;

    if (isGuest) {
      toggleGuestDigestFavorite(digest.id, false, null);
      syncGuestLists();
      setTarget(null);
      const undoKey = registerUndoCallback(() => {
        toggleGuestDigestFavorite(digest.id, true, previousFolderId);
        syncGuestLists();
      });
      dispatch(
        showToast({
          message: 'Материал убран из избранного',
          tone: 'undo',
          undoLabel: 'Отменить',
          undoKey,
        }),
      );
      return;
    }

    busyRef.current = true;
    setRemoving(true);
    try {
      const result = await dispatch(
        toggleDigestFavoriteThunk({
          digestId: digest.id,
          body: { is_favorite: false, folder_id: null },
        }),
      );
      if (toggleDigestFavoriteThunk.rejected.match(result)) {
        if (!result.meta.aborted) {
          dispatch(
            showToast({
              message: result.payload ?? 'Не удалось убрать дайджест',
              tone: 'error',
            }),
          );
        }
        return;
      }

      setTarget(null);
      const undoKey = registerUndoCallback(() => {
        dispatch(
          restoreFavoriteDigestLocal({
            ...digest,
            is_favorite: true,
            folder_id: previousFolderId,
          }),
        );
        void dispatch(
          toggleDigestFavoriteThunk({
            digestId: digest.id,
            body: { is_favorite: true, folder_id: previousFolderId },
          }),
        ).then((action) => {
          if (
            toggleDigestFavoriteThunk.rejected.match(action) &&
            !action.meta.aborted
          ) {
            dispatch(
              updateDigestFavoriteLocal({
                id: digest.id,
                isFavorite: false,
                folderId: null,
              }),
            );
            dispatch(
              showToast({
                message: 'Не удалось восстановить дайджест в избранном',
                tone: 'error',
              }),
            );
          }
        });
      });
      dispatch(
        showToast({
          message: 'Материал убран из избранного',
          tone: 'undo',
          undoLabel: 'Отменить',
          undoKey,
        }),
      );
    } finally {
      busyRef.current = false;
      setRemoving(false);
    }
  }, [target, isGuest, dispatch, syncGuestLists]);

  return {
    pickerOpen: target !== null,
    folders: folderOptions,
    selectedFolderId,
    saving,
    removing,
    openArticlePicker,
    openDigestPicker,
    closePicker,
    handleSelectFolder,
    handleCreateFolder,
    handleRemove,
  };
}
