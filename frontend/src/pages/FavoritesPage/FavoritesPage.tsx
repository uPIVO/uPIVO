import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronRight, Folder, FolderOpen, MoreVertical, Plus } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { BottomTabBar } from '@/components/BottomTabBar/BottomTabBar';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { FeedCard } from '@/components/FeedCard/FeedCard';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { SegmentedControl } from '@/components/SegmentedControl/SegmentedControl';
import { FeedSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import {
  removeGuestBookmark,
  setGuestReaction,
  upsertGuestBookmark,
} from '@/guest/guestFeedHelpers';
import {
  createGuestFolder,
  deleteGuestFolder,
  getGuestFavoriteDigests,
  getGuestFavoritesList,
  getGuestFoldersList,
  renameGuestFolder,
  toggleGuestDigestFavorite,
} from '@/guest/guestSandboxHelpers';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  loadDigestsThunk,
  restoreFavoriteDigestLocal,
  setFavoriteDigests,
  toggleDigestFavoriteThunk,
  updateDigestFavoriteLocal,
} from '@/store/digestsSlice';
import {
  createFavoriteThunk,
  createFolderThunk,
  deleteFavoriteThunk,
  deleteFolderThunk,
  loadFavoritesThunk,
  loadFoldersThunk,
  removeFavoriteLocal,
  removeFolderLocal,
  renameFolderThunk,
  restoreFavoriteLocal,
  setFavorites,
  setFolders,
} from '@/store/favoritesSlice';
import {
  loadReactionsForTargets,
  setBookmarkedKey,
  setReactionKey,
  toggleReaction,
} from '@/store/feedSlice';
import {
  selectFavoriteDigests,
  selectFavoriteDigestsError,
  selectFavoriteDigestsLoading,
  selectFavoritesError,
  selectFavoritesFolders,
  selectFavoritesItems,
  selectFavoritesLoading,
  selectFoldersError,
  selectFoldersLoading,
  selectIsGuestMode,
  selectReactionsByKey,
} from '@/store/selectors';
import { registerUndoCallback, showToast } from '@/store/uiSlice';
import {
  getTargetRef,
  type DigestListItem,
  type FavoriteItemResponse,
  type FeedbackType,
  type FolderResponse,
} from '@/types/api';
import { pluralizeMaterials } from '@/utils/formatDomain';
import { CreateFolderSheet } from './CreateFolderSheet';
import { FolderMenuSheet } from './FolderMenuSheet';
import { SavedDigestCard } from './SavedDigestCard';

type FavoritesTab = 'items' | 'folders';

const TAB_OPTIONS = [
  { value: 'items', label: 'Статьи' },
  { value: 'folders', label: 'Папки' },
] as const;

export function FavoritesPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsGuestMode);
  const favorites = useAppSelector(selectFavoritesItems);
  const favoriteDigests = useAppSelector(selectFavoriteDigests);
  const favoriteDigestsLoading = useAppSelector(selectFavoriteDigestsLoading);
  const favoriteDigestsError = useAppSelector(selectFavoriteDigestsError);
  const folders = useAppSelector(selectFavoritesFolders);
  const foldersLoading = useAppSelector(selectFoldersLoading);
  const foldersError = useAppSelector(selectFoldersError);
  const loading = useAppSelector(selectFavoritesLoading);
  const error = useAppSelector(selectFavoritesError);
  const reactionsByKey = useAppSelector(selectReactionsByKey);

  const initialTab: FavoritesTab =
    searchParams.get('tab') === 'folders' ? 'folders' : 'items';
  const [activeTab, setActiveTab] = useState<FavoritesTab>(initialTab);

  const [createSheetOpen, setCreateSheetOpen] = useState(false);
  const [createSheetMode, setCreateSheetMode] = useState<'create' | 'rename'>(
    'create',
  );
  const [editingFolder, setEditingFolder] = useState<FolderResponse | null>(null);
  const [folderSaving, setFolderSaving] = useState(false);
  const [folderError, setFolderError] = useState<string | null>(null);

  const [menuFolder, setMenuFolder] = useState<FolderResponse | null>(null);
  const [deleteTargetFolder, setDeleteTargetFolder] =
    useState<FolderResponse | null>(null);
  const [deletingFolder, setDeletingFolder] = useState(false);

  const favReqRef = useRef<{ abort: () => void } | null>(null);
  const foldersReqRef = useRef<{ abort: () => void } | null>(null);
  const digestsReqRef = useRef<{ abort: () => void } | null>(null);
  const reactionsReqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    const paramTab = searchParams.get('tab');
    if (paramTab === 'folders') {
      setActiveTab('folders');
    } else if (paramTab === 'items') {
      setActiveTab('items');
    }
  }, [searchParams]);

  useEffect(() => {
    if (isGuest) {
      dispatch(setFavorites(getGuestFavoritesList()));
      dispatch(setFolders(getGuestFoldersList()));
      dispatch(setFavoriteDigests(getGuestFavoriteDigests()));
      return;
    }

    const favPromise = dispatch(loadFavoritesThunk());
    favReqRef.current = favPromise;
    void favPromise.then((action) => {
      if (loadFavoritesThunk.fulfilled.match(action) && action.payload.length > 0) {
        const targets = action.payload.map((fav) => {
          const ref = getTargetRef(fav.card);
          return { targetType: ref.targetType, targetId: ref.targetId };
        });
        reactionsReqRef.current?.abort();
        reactionsReqRef.current = dispatch(loadReactionsForTargets(targets));
      }
    });
    foldersReqRef.current = dispatch(loadFoldersThunk());
    digestsReqRef.current = dispatch(loadDigestsThunk({ onlyFavorites: true }));

    return () => {
      favReqRef.current?.abort();
      foldersReqRef.current?.abort();
      digestsReqRef.current?.abort();
      reactionsReqRef.current?.abort();
    };
  }, [dispatch, isGuest]);

  const folderCounts = useMemo(() => {
    const counts = new Map<number | null, number>();
    for (const fav of favorites) {
      const key = fav.folder_id ?? null;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    for (const digest of favoriteDigests) {
      const key = digest.folder_id ?? null;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return counts;
  }, [favorites, favoriteDigests]);

  const withoutFolderCount = folderCounts.get(null) ?? 0;

  const handleTabChange = (nextTab: FavoritesTab) => {
    setActiveTab(nextTab);
    const nextParams = new URLSearchParams(searchParams);
    if (nextTab === 'folders') {
      nextParams.set('tab', 'folders');
    } else {
      nextParams.delete('tab');
    }
    setSearchParams(nextParams, { replace: true });
  };

  const handleRetry = () => {
    favReqRef.current?.abort();
    foldersReqRef.current?.abort();
    digestsReqRef.current?.abort();
    reactionsReqRef.current?.abort();
    const favPromise = dispatch(loadFavoritesThunk());
    favReqRef.current = favPromise;
    void favPromise.then((action) => {
      if (loadFavoritesThunk.fulfilled.match(action) && action.payload.length > 0) {
        const targets = action.payload.map((fav) => {
          const ref = getTargetRef(fav.card);
          return { targetType: ref.targetType, targetId: ref.targetId };
        });
        reactionsReqRef.current?.abort();
        reactionsReqRef.current = dispatch(loadReactionsForTargets(targets));
      }
    });
    foldersReqRef.current = dispatch(loadFoldersThunk());
    digestsReqRef.current = dispatch(loadDigestsThunk({ onlyFavorites: true }));
  };

  const handleUnbookmarkArticle = async (fav: FavoriteItemResponse) => {
    const targetKey = `${fav.target_type}:${fav.target_id}`;
    dispatch(removeFavoriteLocal(fav.id));
    dispatch(setBookmarkedKey({ key: targetKey, value: false }));

    if (isGuest) {
      const prevFolderId = removeGuestBookmark(fav.target_type, fav.target_id);
      const undoKey = registerUndoCallback(() => {
        upsertGuestBookmark(fav.target_type, fav.target_id, prevFolderId);
        dispatch(restoreFavoriteLocal(fav));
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

    const result = await dispatch(deleteFavoriteThunk(fav.id));
    if (deleteFavoriteThunk.rejected.match(result)) {
      if (!result.meta.aborted) {
        dispatch(restoreFavoriteLocal(fav));
        dispatch(setBookmarkedKey({ key: targetKey, value: true }));
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось убрать материал',
            tone: 'error',
          }),
        );
      }
      return;
    }

    const undoKey = registerUndoCallback(() => {
      dispatch(setBookmarkedKey({ key: targetKey, value: true }));
      void dispatch(
        createFavoriteThunk({
          target_type: fav.target_type,
          target_id: fav.target_id,
          folder_id: fav.folder_id ?? null,
        }),
      );
    });
    dispatch(
      showToast({
        message: 'Материал убран из избранного',
        tone: 'undo',
        undoLabel: 'Отменить',
        undoKey,
      }),
    );
  };

  const handleUnbookmarkDigest = async (digest: DigestListItem) => {
    const prevFolderId = digest.folder_id ?? null;
    dispatch(
      updateDigestFavoriteLocal({
        id: digest.id,
        isFavorite: false,
        folderId: null,
      }),
    );

    if (isGuest) {
      toggleGuestDigestFavorite(digest.id, false, null);
      const undoKey = registerUndoCallback(() => {
        toggleGuestDigestFavorite(digest.id, true, prevFolderId);
        dispatch(
          restoreFavoriteDigestLocal({
            ...digest,
            is_favorite: true,
            folder_id: prevFolderId,
          }),
        );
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

    const result = await dispatch(
      toggleDigestFavoriteThunk({
        digestId: digest.id,
        body: { is_favorite: false, folder_id: null },
      }),
    );
    if (toggleDigestFavoriteThunk.rejected.match(result)) {
      if (!result.meta.aborted) {
        dispatch(
          restoreFavoriteDigestLocal({
            ...digest,
            is_favorite: true,
            folder_id: prevFolderId,
          }),
        );
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось убрать дайджест',
            tone: 'error',
          }),
        );
      }
      return;
    }

    const undoKey = registerUndoCallback(() => {
      dispatch(
        restoreFavoriteDigestLocal({
          ...digest,
          is_favorite: true,
          folder_id: prevFolderId,
        }),
      );
      void dispatch(
        toggleDigestFavoriteThunk({
          digestId: digest.id,
          body: { is_favorite: true, folder_id: prevFolderId },
        }),
      );
    });
    dispatch(
      showToast({
        message: 'Материал убран из избранного',
        tone: 'undo',
        undoLabel: 'Отменить',
        undoKey,
      }),
    );
  };

  const handleReactArticle = (
    fav: FavoriteItemResponse,
    nextReaction: FeedbackType,
  ) => {
    const ref = getTargetRef(fav.card);
    const current = reactionsByKey[ref.targetKey];
    const resolved = current === nextReaction ? undefined : nextReaction;
    if (isGuest) {
      setGuestReaction(ref.targetType, ref.targetId, resolved, false);
      dispatch(setReactionKey({ key: ref.targetKey, reaction: resolved }));
      dispatch(showToast({ message: 'Оценка сохранена', tone: 'default' }));
      return;
    }
    void dispatch(
      toggleReaction({
        targetType: ref.targetType,
        targetId: ref.targetId,
        reaction: nextReaction,
      }),
    );
  };

  const openCreateFolder = () => {
    setCreateSheetMode('create');
    setEditingFolder(null);
    setFolderError(null);
    setCreateSheetOpen(true);
  };

  const openRenameFolder = (folder: FolderResponse) => {
    setCreateSheetMode('rename');
    setEditingFolder(folder);
    setFolderError(null);
    setCreateSheetOpen(true);
  };

  const handleSubmitFolder = async (payload: {
    name: string;
    description: string | null;
  }) => {
    setFolderError(null);

    if (isGuest) {
      if (createSheetMode === 'rename' && editingFolder) {
        renameGuestFolder(editingFolder.id, payload.name, payload.description);
        dispatch(setFolders(getGuestFoldersList()));
        dispatch(
          showToast({ message: 'Папка переименована', tone: 'success' }),
        );
      } else {
        createGuestFolder(payload.name, payload.description);
        dispatch(setFolders(getGuestFoldersList()));
        dispatch(showToast({ message: 'Папка создана', tone: 'success' }));
      }
      setCreateSheetOpen(false);
      return;
    }

    setFolderSaving(true);
    try {
      if (createSheetMode === 'rename' && editingFolder) {
        const result = await dispatch(
          renameFolderThunk({
            folderId: editingFolder.id,
            payload: {
              name: payload.name,
              description: payload.description,
            },
          }),
        );
        if (renameFolderThunk.fulfilled.match(result)) {
          setCreateSheetOpen(false);
          dispatch(
            showToast({ message: 'Папка переименована', tone: 'success' }),
          );
        } else if (!result.meta.aborted) {
          setFolderError(result.payload ?? 'Не удалось обновить папку');
        }
      } else {
        const result = await dispatch(
          createFolderThunk({
            name: payload.name,
            description: payload.description,
          }),
        );
        if (createFolderThunk.fulfilled.match(result)) {
          setCreateSheetOpen(false);
          dispatch(showToast({ message: 'Папка создана', tone: 'success' }));
        } else if (!result.meta.aborted) {
          setFolderError(result.payload ?? 'Не удалось создать папку');
        }
      }
    } finally {
      setFolderSaving(false);
    }
  };

  const handleConfirmDeleteFolder = async () => {
    if (!deleteTargetFolder) return;
    const folderId = deleteTargetFolder.id;

    if (isGuest) {
      deleteGuestFolder(folderId);
      dispatch(removeFolderLocal(folderId));
      setDeleteTargetFolder(null);
      dispatch(
        showToast({
          message: 'Папка удалена — материалы оставлены в «Без папки»',
          tone: 'info',
        }),
      );
      return;
    }

    setDeletingFolder(true);
    try {
      const result = await dispatch(deleteFolderThunk(folderId));
      if (deleteFolderThunk.fulfilled.match(result)) {
        setDeleteTargetFolder(null);
        dispatch(
          showToast({
            message: 'Папка удалена — материалы оставлены в «Без папки»',
            tone: 'info',
          }),
        );
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось удалить папку',
            tone: 'error',
          }),
        );
      }
    } finally {
      setDeletingFolder(false);
    }
  };

  const hasSavedItems = favorites.length > 0 || favoriteDigests.length > 0;
  const deleteFolderCount = deleteTargetFolder
    ? (folderCounts.get(deleteTargetFolder.id) ?? 0)
    : 0;

  return (
    <MobileShell>
      <TopBar
        variant="main"
        title="Избранное"
        rightSlot={
          activeTab === 'folders' ? (
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-11 shrink-0 rounded-input border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle"
              aria-label="Создать папку"
              onClick={openCreateFolder}
            >
              <Plus className="size-5" strokeWidth={1.9} />
            </Button>
          ) : undefined
        }
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <SegmentedControl
          ariaLabel="Раздел избранного"
          options={TAB_OPTIONS}
          value={activeTab}
          onChange={handleTabChange}
        />

        {activeTab === 'items' && (
          <>
            {(loading || favoriteDigestsLoading) && !hasSavedItems ? (
              <FeedSkeleton count={4} />
            ) : (error || favoriteDigestsError) && !hasSavedItems ? (
              <EmptyState
                variant="error"
                title="Не удалось загрузить избранное"
                description={error ?? favoriteDigestsError ?? undefined}
                actionLabel="Повторить"
                onAction={handleRetry}
              />
            ) : !hasSavedItems ? (
              <EmptyState
                variant="favorites"
                actionLabel="Перейти в ленту"
                onAction={() => navigate('/feed')}
              />
            ) : (
              <div className="flex flex-col gap-3">
                {(error || favoriteDigestsError) && (
                  <InfoBanner
                    tone="danger"
                    description={
                      error
                        ? `Не удалось загрузить сохранённые статьи: ${error}`
                        : `Не удалось загрузить сохранённые дайджесты: ${favoriteDigestsError}`
                    }
                    action={
                      <Button
                        type="button"
                        variant="outline"
                        className="h-11 min-h-11 rounded-input border-border-danger bg-surface-elevated px-3.5 text-ui-medium text-status-danger shadow-none hover:bg-surface-danger"
                        onClick={handleRetry}
                      >
                        Повторить
                      </Button>
                    }
                  />
                )}
                {favoriteDigests.map((digest) => (
                  <SavedDigestCard
                    key={`digest-${digest.id}`}
                    digest={digest}
                    onOpen={(digestId) => navigate(`/digests/${digestId}`)}
                    onRemoveBookmark={() => {
                      void handleUnbookmarkDigest(digest);
                    }}
                  />
                ))}
                {favorites.map((fav) => {
                  const ref = getTargetRef(fav.card);
                  return (
                    <FeedCard
                      key={`fav-${fav.id}`}
                      item={fav.card}
                      bookmarked
                      reaction={reactionsByKey[ref.targetKey]}
                      onOpen={(itemId) =>
                        navigate(`/item/${itemId}`, {
                          state: { from: '/favorites' },
                        })
                      }
                      onToggleBookmark={() => {
                        void handleUnbookmarkArticle(fav);
                      }}
                      onReact={(reaction) => handleReactArticle(fav, reaction)}
                    />
                  );
                })}
              </div>
            )}
          </>
        )}

        {activeTab === 'folders' && (
          <div className="flex flex-col gap-2.5">
            {foldersError && folders.length > 0 && (
              <InfoBanner
                tone="danger"
                description={`Не удалось обновить папки: ${foldersError}`}
                action={
                  <Button
                    type="button"
                    variant="outline"
                    className="h-11 min-h-11 rounded-input border-border-danger bg-surface-elevated px-3.5 text-ui-medium text-status-danger shadow-none hover:bg-surface-danger"
                    onClick={handleRetry}
                  >
                    Повторить
                  </Button>
                }
              />
            )}

            {foldersLoading && folders.length === 0 ? (
              <FeedSkeleton count={3} />
            ) : foldersError && folders.length === 0 ? (
              <EmptyState
                variant="error"
                title="Не удалось загрузить папки"
                description={foldersError}
                actionLabel="Повторить"
                onAction={handleRetry}
              />
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => navigate('/favorites/folders/none')}
                  className="flex min-h-16 w-full items-center gap-3 rounded-card border border-border-default bg-surface-card px-4 py-3 text-left transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                >
                  <span
                    className="inline-flex size-10 shrink-0 items-center justify-center rounded-input border border-border-default bg-surface-elevated text-text-secondary"
                    aria-hidden="true"
                  >
                    <FolderOpen className="size-[18px]" strokeWidth={1.8} />
                  </span>
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="truncate text-body-semibold text-text-primary">
                      Без папки
                    </span>
                    <span className="truncate text-caption text-text-muted">
                      {pluralizeMaterials(withoutFolderCount)}
                    </span>
                  </div>
                  <ChevronRight
                    className="size-4 shrink-0 text-text-muted"
                    strokeWidth={1.8}
                    aria-hidden="true"
                  />
                </button>

                {folders.map((folder) => {
                  const count = folderCounts.get(folder.id) ?? 0;
                  return (
                    <div
                      key={folder.id}
                      className="flex min-h-16 w-full items-center gap-2 rounded-card border border-border-default bg-surface-card py-2 pr-2 pl-4 transition-colors hover:border-border-strong"
                    >
                      <button
                        type="button"
                        onClick={() => navigate(`/favorites/folders/${folder.id}`)}
                        className="flex min-h-11 min-w-0 flex-1 items-center gap-3 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                      >
                        <span
                          className="inline-flex size-10 shrink-0 items-center justify-center rounded-input border border-border-default bg-surface-elevated text-text-secondary"
                          aria-hidden="true"
                        >
                          <Folder className="size-[18px]" strokeWidth={1.8} />
                        </span>
                        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <span className="truncate text-body-semibold text-text-primary">
                            {folder.name}
                          </span>
                          <span className="truncate text-caption text-text-muted">
                            {folder.description
                              ? `${folder.description} · ${pluralizeMaterials(count)}`
                              : pluralizeMaterials(count)}
                          </span>
                        </div>
                      </button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="size-11 shrink-0 rounded-input text-text-secondary hover:bg-surface-subtle hover:text-text-primary"
                        aria-label={`Меню папки ${folder.name}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          setMenuFolder(folder);
                        }}
                      >
                        <MoreVertical className="size-[18px]" strokeWidth={1.8} />
                      </Button>
                    </div>
                  );
                })}

                {folders.length === 0 && (
                  <div className="pt-2">
                    <EmptyState
                      variant="folder"
                      title="Пользовательских папок пока нет"
                      description="Создавайте папки, чтобы раскладывать статьи и дайджесты по темам."
                      actionLabel="Создать папку"
                      onAction={openCreateFolder}
                    />
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </main>

      <BottomTabBar />

      <CreateFolderSheet
        open={createSheetOpen}
        mode={createSheetMode}
        initialName={createSheetMode === 'rename' ? editingFolder?.name : ''}
        initialDescription={
          createSheetMode === 'rename' ? editingFolder?.description : ''
        }
        saving={folderSaving}
        error={folderError}
        onClose={() => setCreateSheetOpen(false)}
        onSubmit={(payload) => {
          void handleSubmitFolder(payload);
        }}
      />

      <FolderMenuSheet
        open={menuFolder !== null}
        folderName={menuFolder?.name ?? ''}
        onClose={() => setMenuFolder(null)}
        onRename={() => {
          if (menuFolder) openRenameFolder(menuFolder);
        }}
        onDelete={() => {
          if (menuFolder) setDeleteTargetFolder(menuFolder);
        }}
      />

      <ConfirmDialog
        open={deleteTargetFolder !== null}
        title="Удалить папку?"
        description={`Папка будет удалена, а ${pluralizeMaterials(deleteFolderCount)} останутся в разделе «Без папки».`}
        confirmLabel="Удалить папку"
        cancelLabel="Отмена"
        variant="destructive"
        loading={deletingFolder}
        onConfirm={() => {
          void handleConfirmDeleteFolder();
        }}
        onCancel={() => setDeleteTargetFolder(null)}
      />
    </MobileShell>
  );
}
