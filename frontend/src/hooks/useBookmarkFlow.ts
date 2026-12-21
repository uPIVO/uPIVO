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
  selectFolderCounts,
  selectFolderCountsReady,
} from '@/store/selectors';
import { registerUndoCallback, showToast } from '@/store/uiSlice';
import type { TargetType } from '@/types/api';

interface PendingFolderTarget {
  targetType: TargetType;
  targetId: number;
  favoriteId: number | null;
  selectedFolderId: number | null;
}

export function useBookmarkFlow(isGuest: boolean) {
  const dispatch = useAppDispatch();
  const authFolders = useAppSelector(selectFavoritesFolders);
  const authFavorites = useAppSelector(selectFavoritesItems);
  const folderCounts = useAppSelector(selectFolderCounts);
  const folderCountsReady = useAppSelector(selectFolderCountsReady);

  const [pickerOpen, setPickerOpen] = useState(false);
  const [savingFolder, setSavingFolder] = useState(false);
  const [pendingTarget, setPendingTarget] = useState<PendingFolderTarget | null>(
    null,
  );
  const [guestFolders, setGuestFolders] = useState<FolderPickerOption[]>([]);
  const foldersRequestRef = useRef<{ abort: () => void } | null>(null);
  const sessionIdRef = useRef(0);
  const savingFolderRef = useRef(false);

  useEffect(() => {
    return () => {
      sessionIdRef.current += 1;
      savingFolderRef.current = false;
      foldersRequestRef.current?.abort();
      foldersRequestRef.current = null;
    };
  }, []);

  const folders = useMemo<FolderPickerOption[]>(() => {
    if (isGuest) {
      return guestFolders;
    }
    return authFolders.map((folder) => ({
      id: folder.id,
      name: folder.name,
      count: folderCountsReady ? (folderCounts.get(folder.id) ?? 0) : undefined,
    }));
  }, [isGuest, guestFolders, authFolders, folderCounts, folderCountsReady]);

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

  const handleToggleBookmark = useCallback(
    async (
      targetType: TargetType,
      targetId: number,
      currentlyBookmarked: boolean,
    ) => {
      const key = makeTargetKey(targetType, targetId);

      if (currentlyBookmarked) {
        if (isGuest) {
          const previousFolderId = removeGuestBookmark(targetType, targetId);
          dispatch(setBookmarkedKey({ key, value: false }));
          const undoKey = registerUndoCallback(() => {
            upsertGuestBookmark(targetType, targetId, previousFolderId);
            dispatch(setBookmarkedKey({ key, value: true }));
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

        let existing = authFavorites.find(
          (fav) => fav.target_type === targetType && fav.target_id === targetId,
        );
        if (!existing) {
          const loadAction = await dispatch(loadFavoritesThunk());
          if (loadFavoritesThunk.fulfilled.match(loadAction)) {
            existing = loadAction.payload.find(
              (fav) =>
                fav.target_type === targetType && fav.target_id === targetId,
            );
          }
        }
        const previousFolderId =
          existing?.folder_id ??
          (targetType === 'feed_item'
            ? (authFolders.find((f) => f.feed_item_ids.includes(targetId))?.id ??
              null)
            : null);

        dispatch(setBookmarkedKey({ key, value: false }));
        try {
          await removeFavoriteByTarget(targetType, targetId);
          if (existing) {
            dispatch(removeFavoriteLocal(existing.id));
          }
          const undoKey = registerUndoCallback(() => {
            dispatch(setBookmarkedKey({ key, value: true }));
            void dispatch(
              createFavoriteThunk({
                target_type: targetType,
                target_id: targetId,
                folder_id: previousFolderId,
              }),
            ).then((action) => {
              if (createFavoriteThunk.rejected.match(action)) {
                dispatch(setBookmarkedKey({ key, value: false }));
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
          dispatch(setBookmarkedKey({ key, value: true }));
          dispatch(
            showToast({
              message: 'Не удалось обновить избранное',
              tone: 'error',
            }),
          );
        }
        return;
      }

      // Adding bookmark: open folder picker without persisting until user confirms
      sessionIdRef.current += 1;
      savingFolderRef.current = false;
      setSavingFolder(false);

      if (isGuest) {
        const currentFolderId = getGuestBookmarkFolderId(targetType, targetId);
        refreshGuestFolders();
        setPendingTarget({
          targetType,
          targetId,
          favoriteId: null,
          selectedFolderId: currentFolderId,
        });
        setPickerOpen(true);
        return;
      }

      const existing = authFavorites.find(
        (fav) => fav.target_type === targetType && fav.target_id === targetId,
      );
      setPendingTarget({
        targetType,
        targetId,
        favoriteId: existing?.id ?? null,
        selectedFolderId: existing?.folder_id ?? null,
      });
      setPickerOpen(true);

      if (authFolders.length === 0) {
        foldersRequestRef.current?.abort();
        foldersRequestRef.current = dispatch(loadFoldersThunk());
      }
    },
    [
      isGuest,
      authFavorites,
      authFolders,
      dispatch,
      refreshGuestFolders,
    ],
  );

  const handleSelectFolder = useCallback(
    async (folderId: number | null) => {
      if (!pendingTarget) {
        setPickerOpen(false);
        return;
      }

      const folderName =
        folderId === null
          ? 'Без папки'
          : (folders.find((f) => f.id === folderId)?.name ?? 'выбранную папку');

      const target = pendingTarget;
      const targetKey = makeTargetKey(target.targetType, target.targetId);

      if (isGuest) {
        upsertGuestBookmark(target.targetType, target.targetId, folderId);
        dispatch(setBookmarkedKey({ key: targetKey, value: true }));
        setPickerOpen(false);
        setPendingTarget(null);
        dispatch(
          showToast({
            message:
              folderId === null
                ? 'Сохранено в избранное'
                : `Сохранено в «${folderName}»`,
            tone: 'success',
          }),
        );
        return;
      }

      if (savingFolderRef.current) {
        return;
      }

      const requestSessionId = sessionIdRef.current;
      savingFolderRef.current = true;
      setSavingFolder(true);
      try {
        const favoriteId = target.favoriteId;

        if (favoriteId !== null) {
          const action = await dispatch(
            moveFavoriteToFolderThunk({ favoriteId, folderId }),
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
        dispatch(
          showToast({
            message:
              folderId === null
                ? 'Сохранено в избранное'
                : `Сохранено в «${folderName}»`,
            tone: 'success',
          }),
        );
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
    [pendingTarget, folders, isGuest, dispatch],
  );

  const closePicker = useCallback(() => {
    if (savingFolderRef.current) {
      return;
    }
    sessionIdRef.current += 1;
    setPickerOpen(false);
    setPendingTarget(null);
  }, []);

  return {
    pickerOpen,
    savingFolder,
    folders,
    selectedFolderId: pendingTarget?.selectedFolderId ?? null,
    handleToggleBookmark,
    handleSelectFolder,
    closePicker,
  };
}
