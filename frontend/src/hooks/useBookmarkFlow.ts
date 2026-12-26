import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { removeFavoriteByTarget } from '@/api/favoritesApi';
import type { FolderPickerOption } from '@/components/overlays';
import {
  getGuestBookmarkFolderId,
  makeTargetKey,
  removeGuestBookmark,
  upsertGuestBookmark,
} from '@/guest/guestFeedHelpers';
import { loadGuestState } from '@/guest/guestStorage';
import { useCreateFolderAction } from '@/hooks/useCreateFolderAction';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  createFavoriteThunk,
  loadFavoritesThunk,
  loadFoldersThunk,
  moveFavoriteToFolderThunk,
  removeFavoriteLocal,
} from '@/store/favoritesSlice';
import { setBookmarkedKey } from '@/store/feedSlice';
import {
  selectFavoritesFolders,
  selectFavoritesItems,
  selectFavoritesLoaded,
  selectFolderCounts,
  selectFolderCountsReady,
} from '@/store/selectors';
import { registerUndoCallback, showToast } from '@/store/uiSlice';
import type { TargetType } from '@/types/api';

interface PendingFolderTarget {
  targetType: TargetType;
  targetId: number;
  isExisting: boolean;
  selectionVerified: boolean;
  favoriteId: number | null;
  selectedFolderId: number | null;
}

export function useBookmarkFlow(isDemo: boolean) {
  const dispatch = useAppDispatch();
  const authFolders = useAppSelector(selectFavoritesFolders);
  const authFavorites = useAppSelector(selectFavoritesItems);
  const favoritesLoaded = useAppSelector(selectFavoritesLoaded);
  const folderCounts = useAppSelector(selectFolderCounts);
  const folderCountsReady = useAppSelector(selectFolderCountsReady);

  const [pickerOpen, setPickerOpen] = useState(false);
  const [savingFolder, setSavingFolder] = useState(false);
  const [removingBookmark, setRemovingBookmark] = useState(false);
  const [loadingSelection, setLoadingSelection] = useState(false);
  const [pendingTarget, setPendingTarget] = useState<PendingFolderTarget | null>(
    null,
  );
  const [guestFolders, setGuestFolders] = useState<FolderPickerOption[]>([]);
  const foldersRequestRef = useRef<{ abort: () => void } | null>(null);
  const favoritesRequestRef = useRef<{ abort: () => void } | null>(null);
  const sessionIdRef = useRef(0);
  const savingFolderRef = useRef(false);
  const removingBookmarkRef = useRef(false);
  const loadingSelectionRef = useRef(false);

  useEffect(() => {
    return () => {
      sessionIdRef.current += 1;
      savingFolderRef.current = false;
      removingBookmarkRef.current = false;
      loadingSelectionRef.current = false;
      foldersRequestRef.current?.abort();
      foldersRequestRef.current = null;
      favoritesRequestRef.current?.abort();
      favoritesRequestRef.current = null;
    };
  }, []);

  const folders = useMemo<FolderPickerOption[]>(() => {
    if (isDemo) {
      return guestFolders;
    }
    return authFolders.map((folder) => ({
      id: folder.id,
      name: folder.name,
      count: folderCountsReady ? (folderCounts.get(folder.id) ?? 0) : undefined,
    }));
  }, [isDemo, guestFolders, authFolders, folderCounts, folderCountsReady]);

  const refreshGuestFolders = useCallback(() => {
    const state = loadGuestState();
    const counts = new Map<number, number>();
    for (const bookmark of state.bookmarks) {
      if (bookmark.folderId !== null) {
        counts.set(bookmark.folderId, (counts.get(bookmark.folderId) ?? 0) + 1);
      }
    }
    setGuestFolders(
      state.folders.map((folder) => ({
        id: folder.id,
        name: folder.name,
        count: counts.get(folder.id) ?? 0,
      })),
    );
  }, []);

  const handleCreateFolder = useCreateFolderAction(isDemo, refreshGuestFolders);

  const handleToggleBookmark = useCallback(
    async (
      targetType: TargetType,
      targetId: number,
      currentlyBookmarked: boolean,
    ) => {
      const requestSessionId = sessionIdRef.current + 1;
      sessionIdRef.current = requestSessionId;
      savingFolderRef.current = false;
      removingBookmarkRef.current = false;
      loadingSelectionRef.current = false;
      setSavingFolder(false);
      setRemovingBookmark(false);
      favoritesRequestRef.current?.abort();
      favoritesRequestRef.current = null;

      if (isDemo) {
        const currentFolderId = currentlyBookmarked
          ? getGuestBookmarkFolderId(targetType, targetId)
          : null;
        refreshGuestFolders();
        setPendingTarget({
          targetType,
          targetId,
          isExisting: currentlyBookmarked,
          selectionVerified: true,
          favoriteId: null,
          selectedFolderId: currentFolderId,
        });
        setLoadingSelection(false);
        setPickerOpen(true);
        return;
      }

      const existing = authFavorites.find(
        (fav) => fav.target_type === targetType && fav.target_id === targetId,
      );
      const fallbackFolderId =
        currentlyBookmarked && targetType === 'feed_item'
          ? (authFolders.find((f) => f.feed_item_ids.includes(targetId))?.id ??
            null)
          : null;

      setPendingTarget({
        targetType,
        targetId,
        isExisting: currentlyBookmarked,
        selectionVerified: !currentlyBookmarked || Boolean(existing),
        favoriteId: existing?.id ?? null,
        selectedFolderId: existing
          ? (existing.folder_id ?? null)
          : fallbackFolderId,
      });
      setPickerOpen(true);

      if (authFolders.length === 0) {
        foldersRequestRef.current?.abort();
        foldersRequestRef.current = dispatch(loadFoldersThunk());
      }

      if (currentlyBookmarked && (!favoritesLoaded || !existing)) {
        loadingSelectionRef.current = true;
        setLoadingSelection(true);
        const favRequest = dispatch(loadFavoritesThunk());
        favoritesRequestRef.current = favRequest;
        try {
          const loadAction = await favRequest;
          if (sessionIdRef.current !== requestSessionId) {
            return;
          }
          if (loadFavoritesThunk.fulfilled.match(loadAction)) {
            const loadedExisting = loadAction.payload.find(
              (fav) =>
                fav.target_type === targetType && fav.target_id === targetId,
            );
            if (loadedExisting) {
              setPendingTarget((prev) =>
                prev &&
                prev.targetType === targetType &&
                prev.targetId === targetId
                  ? {
                      ...prev,
                      selectionVerified: true,
                      favoriteId: loadedExisting.id,
                      selectedFolderId: loadedExisting.folder_id ?? null,
                    }
                  : prev,
              );
            }
          } else if (
            loadFavoritesThunk.rejected.match(loadAction) &&
            !loadAction.meta.aborted
          ) {
            dispatch(
              showToast({
                message:
                  loadAction.payload ?? 'Не удалось определить текущую папку',
                tone: 'error',
              }),
            );
          }
        } finally {
          if (sessionIdRef.current === requestSessionId) {
            favoritesRequestRef.current = null;
            loadingSelectionRef.current = false;
            setLoadingSelection(false);
          }
        }
      } else {
        setLoadingSelection(false);
      }
    },
    [
      isDemo,
      authFavorites,
      favoritesLoaded,
      authFolders,
      dispatch,
      refreshGuestFolders,
    ],
  );

  const handleSelectFolder = useCallback(
    async (folderId: number | null, folderNameOverride?: string) => {
      if (!pendingTarget) {
        setPickerOpen(false);
        return;
      }

      const target = pendingTarget;
      if (loadingSelectionRef.current) {
        return;
      }
      const previousFolderId = target.selectedFolderId;
      if (
        target.isExisting &&
        target.selectionVerified &&
        folderId === previousFolderId
      ) {
        setPickerOpen(false);
        setPendingTarget(null);
        return;
      }

      const folderName =
        folderId === null
          ? 'Без папки'
          : (folderNameOverride?.trim() ||
            folders.find((f) => f.id === folderId)?.name ||
            'выбранную папку');
      const targetKey = makeTargetKey(target.targetType, target.targetId);

      if (isDemo) {
        upsertGuestBookmark(target.targetType, target.targetId, folderId);
        dispatch(setBookmarkedKey({ key: targetKey, value: true }));
        setPickerOpen(false);
        setPendingTarget(null);
        if (target.isExisting) {
          const undoKey = registerUndoCallback(() => {
            upsertGuestBookmark(
              target.targetType,
              target.targetId,
              previousFolderId,
            );
            dispatch(setBookmarkedKey({ key: targetKey, value: true }));
          });
          dispatch(
            showToast({
              message:
                folderId === null
                  ? 'Перенесено в «Без папки»'
                  : `Перенесено в «${folderName}»`,
              tone: 'undo',
              undoLabel: 'Отменить',
              undoKey,
            }),
          );
        } else {
          dispatch(
            showToast({
              message:
                folderId === null
                  ? 'Сохранено в избранное'
                  : `Сохранено в «${folderName}»`,
              tone: 'success',
            }),
          );
        }
        return;
      }

      if (savingFolderRef.current || removingBookmarkRef.current) {
        return;
      }

      const requestSessionId = sessionIdRef.current;
      savingFolderRef.current = true;
      setSavingFolder(true);
      try {
        let resolvedFavoriteId = target.favoriteId;

        if (resolvedFavoriteId !== null) {
          const action = await dispatch(
            moveFavoriteToFolderThunk({
              favoriteId: resolvedFavoriteId,
              folderId,
            }),
          );
          if (moveFavoriteToFolderThunk.rejected.match(action)) {
            throw new Error(action.payload ?? 'move_failed');
          }
        } else {
          const createAction = await dispatch(
            createFavoriteThunk({
              target_type: target.targetType,
              target_id: target.targetId,
              folder_id: folderId,
            }),
          );
          if (createFavoriteThunk.rejected.match(createAction)) {
            throw new Error(createAction.payload ?? 'create_failed');
          }
          const created = createAction.payload;
          resolvedFavoriteId = created.id;
          // Bookmark now exists on the server even if moving into the folder fails.
          dispatch(setBookmarkedKey({ key: targetKey, value: true }));
          if (sessionIdRef.current !== requestSessionId) {
            return;
          }
          setPendingTarget((prev) =>
            prev &&
            prev.targetType === target.targetType &&
            prev.targetId === target.targetId
              ? { ...prev, favoriteId: created.id }
              : prev,
          );
          if (created.folder_id !== folderId) {
            const moveAction = await dispatch(
              moveFavoriteToFolderThunk({ favoriteId: created.id, folderId }),
            );
            if (moveFavoriteToFolderThunk.rejected.match(moveAction)) {
              throw new Error(moveAction.payload ?? 'move_failed');
            }
          }
        }

        if (sessionIdRef.current !== requestSessionId) {
          return;
        }
        dispatch(setBookmarkedKey({ key: targetKey, value: true }));
        setPickerOpen(false);
        setPendingTarget(null);

        if (target.isExisting && resolvedFavoriteId !== null) {
          const undoFavoriteId = resolvedFavoriteId;
          const undoKey = registerUndoCallback(() => {
            void dispatch(
              moveFavoriteToFolderThunk({
                favoriteId: undoFavoriteId,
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
              message:
                folderId === null
                  ? 'Перенесено в «Без папки»'
                  : `Перенесено в «${folderName}»`,
              tone: 'undo',
              undoLabel: 'Отменить',
              undoKey,
            }),
          );
        } else {
          dispatch(
            showToast({
              message:
                folderId === null
                  ? 'Сохранено в избранное'
                  : `Сохранено в «${folderName}»`,
              tone: 'success',
            }),
          );
        }
      } catch {
        if (sessionIdRef.current !== requestSessionId) {
          return;
        }
        dispatch(
          showToast({
            message: 'Не удалось сохранить в папку',
            tone: 'error',
          }),
        );
      } finally {
        if (sessionIdRef.current === requestSessionId) {
          savingFolderRef.current = false;
          setSavingFolder(false);
        }
      }
    },
    [pendingTarget, folders, isDemo, dispatch],
  );

  const handleRemoveBookmark = useCallback(async () => {
    if (!pendingTarget || !pendingTarget.isExisting) {
      return;
    }
    if (
      savingFolderRef.current ||
      removingBookmarkRef.current ||
      loadingSelectionRef.current
    ) {
      return;
    }

    const target = pendingTarget;
    const targetKey = makeTargetKey(target.targetType, target.targetId);

    if (isDemo) {
      const previousFolderId = removeGuestBookmark(
        target.targetType,
        target.targetId,
      );
      dispatch(setBookmarkedKey({ key: targetKey, value: false }));
      setPickerOpen(false);
      setPendingTarget(null);
      const undoKey = registerUndoCallback(() => {
        upsertGuestBookmark(
          target.targetType,
          target.targetId,
          previousFolderId,
        );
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

    const requestSessionId = sessionIdRef.current;
    const previousFolderId = target.selectedFolderId;
    removingBookmarkRef.current = true;
    setRemovingBookmark(true);
    try {
      await removeFavoriteByTarget(target.targetType, target.targetId);
      if (target.favoriteId !== null) {
        dispatch(removeFavoriteLocal(target.favoriteId));
      }
      dispatch(setBookmarkedKey({ key: targetKey, value: false }));
      if (sessionIdRef.current !== requestSessionId) {
        return;
      }
      setPickerOpen(false);
      setPendingTarget(null);
      const undoKey = registerUndoCallback(() => {
        dispatch(setBookmarkedKey({ key: targetKey, value: true }));
        void dispatch(
          createFavoriteThunk({
            target_type: target.targetType,
            target_id: target.targetId,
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
    } catch {
      if (sessionIdRef.current !== requestSessionId) {
        return;
      }
      dispatch(
        showToast({
          message: 'Не удалось обновить избранное',
          tone: 'error',
        }),
      );
    } finally {
      if (sessionIdRef.current === requestSessionId) {
        removingBookmarkRef.current = false;
        setRemovingBookmark(false);
      }
    }
  }, [pendingTarget, isDemo, dispatch]);

  const closePicker = useCallback(() => {
    if (savingFolderRef.current || removingBookmarkRef.current) {
      return;
    }
    sessionIdRef.current += 1;
    favoritesRequestRef.current?.abort();
    favoritesRequestRef.current = null;
    loadingSelectionRef.current = false;
    setLoadingSelection(false);
    setPickerOpen(false);
    setPendingTarget(null);
  }, []);

  return {
    pickerOpen,
    isEditMode: Boolean(pendingTarget?.isExisting),
    savingFolder,
    removingBookmark,
    loadingSelection,
    folders,
    selectedFolderId: pendingTarget?.selectedFolderId ?? null,
    handleToggleBookmark,
    handleSelectFolder,
    handleCreateFolder,
    handleRemoveBookmark,
    closePicker,
  };
}
