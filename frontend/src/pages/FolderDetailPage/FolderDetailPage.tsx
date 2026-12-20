import { useEffect, useMemo, useRef, useState } from 'react';
import { MoreVertical } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { FeedCard } from '@/components/FeedCard/FeedCard';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { SearchBar } from '@/components/SearchBar/SearchBar';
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
  selectFavoriteDigestsByFolder,
  selectFavoriteDigestsError,
  selectFavoriteDigestsLoading,
  selectFavoritesByFolder,
  selectFavoritesError,
  selectFavoritesFolders,
  selectFavoritesLoading,
  selectFoldersError,
  selectFoldersLoaded,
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
} from '@/types/api';
import { pluralizeMaterials } from '@/utils/formatDomain';
import { CreateFolderSheet } from '../FavoritesPage/CreateFolderSheet';
import { FolderMenuSheet } from '../FavoritesPage/FolderMenuSheet';
import { SavedDigestCard } from '../FavoritesPage/SavedDigestCard';

type FolderFilter = 'all' | 'articles' | 'digests';

const FILTER_OPTIONS = [
  { value: 'all', label: 'Все' },
  { value: 'articles', label: 'Статьи' },
  { value: 'digests', label: 'Дайджесты' },
] as const;

export function FolderDetailPage() {
  const { folderId } = useParams<{ folderId: string }>();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const isNoneFolder = folderId === 'none';
  const parsedFolderId = isNoneFolder ? null : Number(folderId);
  const validFolderParam =
    isNoneFolder ||
    (parsedFolderId !== null &&
      Number.isInteger(parsedFolderId) &&
      parsedFolderId !== 0);

  const isGuest = useAppSelector(selectIsGuestMode);
  const folders = useAppSelector(selectFavoritesFolders);
  const foldersLoading = useAppSelector(selectFoldersLoading);
  const foldersError = useAppSelector(selectFoldersError);
  const foldersLoaded = useAppSelector(selectFoldersLoaded);
  const folderFavorites = useAppSelector((state) =>
    selectFavoritesByFolder(state, isNoneFolder ? null : parsedFolderId),
  );
  const folderDigests = useAppSelector((state) =>
    selectFavoriteDigestsByFolder(state, isNoneFolder ? null : parsedFolderId),
  );
  const loading = useAppSelector(selectFavoritesLoading);
  const favoritesError = useAppSelector(selectFavoritesError);
  const favoriteDigestsLoading = useAppSelector(selectFavoriteDigestsLoading);
  const favoriteDigestsError = useAppSelector(selectFavoriteDigestsError);
  const reactionsByKey = useAppSelector(selectReactionsByKey);

  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<FolderFilter>('all');
  const [menuOpen, setMenuOpen] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [renameError, setRenameError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const favReqRef = useRef<{ abort: () => void } | null>(null);
  const foldersReqRef = useRef<{ abort: () => void } | null>(null);
  const digestsReqRef = useRef<{ abort: () => void } | null>(null);
  const reactionsReqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (!validFolderParam) {
      return;
    }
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
  }, [dispatch, isGuest, validFolderParam]);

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

  const currentFolder = useMemo(
    () =>
      isNoneFolder
        ? null
        : (folders.find((f) => f.id === parsedFolderId) ?? null),
    [isNoneFolder, folders, parsedFolderId],
  );

  const folderTitle = isNoneFolder
    ? 'Без папки'
    : (currentFolder?.name ?? 'Папка');

  const normalizedQuery = query.trim().toLowerCase();

  const visibleArticles = useMemo(() => {
    if (filter === 'digests') return [];
    if (!normalizedQuery) return folderFavorites;
    return folderFavorites.filter((fav) => {
      const haystack = [
        fav.card.title,
        fav.card.summary,
        fav.card.source.name,
      ]
        .join(' ')
        .toLowerCase();
      return haystack.includes(normalizedQuery);
    });
  }, [filter, folderFavorites, normalizedQuery]);

  const visibleDigests = useMemo(() => {
    if (filter === 'articles') return [];
    if (!normalizedQuery) return folderDigests;
    return folderDigests.filter((digest) => {
      const haystack = [
        digest.display_title,
        digest.title,
        digest.topic ?? '',
        digest.teaser,
        digest.preview,
      ]
        .join(' ')
        .toLowerCase();
      return haystack.includes(normalizedQuery);
    });
  }, [filter, folderDigests, normalizedQuery]);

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

  const handleRename = async (payload: {
    name: string;
    description: string | null;
  }) => {
    if (!currentFolder) return;
    setRenameError(null);

    if (isGuest) {
      renameGuestFolder(currentFolder.id, payload.name, payload.description);
      dispatch(setFolders(getGuestFoldersList()));
      setRenameOpen(false);
      dispatch(showToast({ message: 'Папка переименована', tone: 'success' }));
      return;
    }

    setRenaming(true);
    try {
      const result = await dispatch(
        renameFolderThunk({
          folderId: currentFolder.id,
          payload: {
            name: payload.name,
            description: payload.description,
          },
        }),
      );
      if (renameFolderThunk.fulfilled.match(result)) {
        setRenameOpen(false);
        dispatch(
          showToast({ message: 'Папка переименована', tone: 'success' }),
        );
      } else if (!result.meta.aborted) {
        setRenameError(result.payload ?? 'Не удалось обновить папку');
      }
    } finally {
      setRenaming(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!currentFolder) return;

    if (isGuest) {
      deleteGuestFolder(currentFolder.id);
      dispatch(removeFolderLocal(currentFolder.id));
      setDeleteOpen(false);
      dispatch(
        showToast({
          message: 'Папка удалена — материалы оставлены в «Без папки»',
          tone: 'info',
        }),
      );
      navigate('/favorites?tab=folders', { replace: true });
      return;
    }

    setDeleting(true);
    try {
      const result = await dispatch(deleteFolderThunk(currentFolder.id));
      if (deleteFolderThunk.fulfilled.match(result)) {
        setDeleteOpen(false);
        dispatch(
          showToast({
            message: 'Папка удалена — материалы оставлены в «Без папки»',
            tone: 'info',
          }),
        );
        navigate('/favorites?tab=folders', { replace: true });
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось удалить папку',
            tone: 'error',
          }),
        );
      }
    } finally {
      setDeleting(false);
    }
  };

  const totalCount = folderFavorites.length + folderDigests.length;
  const hasVisibleItems =
    visibleArticles.length > 0 || visibleDigests.length > 0;
  const anyError = favoritesError ?? favoriteDigestsError ?? foldersError;
  const isFolderNotFound =
    !validFolderParam ||
    (!isNoneFolder &&
      !currentFolder &&
      !foldersLoading &&
      foldersLoaded &&
      !foldersError);

  if (isFolderNotFound) {
    return (
      <MobileShell>
        <TopBar
          variant="back"
          title="Папка"
          onBack={() => navigate('/favorites?tab=folders')}
        />
        <main className="flex flex-1 flex-col justify-center p-4">
          <EmptyState
            variant="error"
            title="Папка не найдена"
            description="Возможно, папка была удалена или ссылка некорректна."
            actionLabel="К папкам"
            onAction={() => navigate('/favorites?tab=folders')}
          />
        </main>
      </MobileShell>
    );
  }

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title={folderTitle}
        onBack={() => navigate('/favorites?tab=folders')}
        rightSlot={
          !isNoneFolder && currentFolder ? (
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-11 shrink-0 rounded-input border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle"
              aria-label="Меню папки"
              onClick={() => setMenuOpen(true)}
            >
              <MoreVertical className="size-[18px]" strokeWidth={1.8} />
            </Button>
          ) : undefined
        }
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <SearchBar
          value={query}
          onChange={setQuery}
          placeholder="Поиск в папке"
          ariaLabel="Поиск в папке"
        />

        <SegmentedControl
          ariaLabel="Фильтр содержимого папки"
          options={FILTER_OPTIONS}
          value={filter}
          onChange={setFilter}
        />

        {(loading || favoriteDigestsLoading || foldersLoading) && totalCount === 0 ? (
          <FeedSkeleton count={3} />
        ) : anyError && totalCount === 0 ? (
          <EmptyState
            variant="error"
            title="Не удалось загрузить содержимое папки"
            description={anyError}
            actionLabel="Повторить"
            onAction={handleRetry}
          />
        ) : !hasVisibleItems ? (
          <EmptyState
            variant={normalizedQuery ? 'search' : 'folder'}
            title={
              normalizedQuery
                ? 'Ничего не найдено'
                : 'В\u00A0папке пока нет материалов'
            }
            description={
              normalizedQuery
                ? 'Попробуйте другой поисковый запрос или переключите вкладку.'
                : 'Сохраняйте статьи и дайджесты в эту папку через флажок.'
            }
            actionLabel={
              normalizedQuery ? 'Сбросить поиск' : 'К списку избранного'
            }
            onAction={() => {
              if (normalizedQuery) {
                setQuery('');
              } else {
                navigate('/favorites');
              }
            }}
          />
        ) : (
          <div className="flex flex-col gap-3">
            {anyError && (
              <InfoBanner
                tone="danger"
                description={`Не удалось загрузить часть данных: ${anyError}`}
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
            {visibleDigests.map((digest) => (
              <SavedDigestCard
                key={`digest-${digest.id}`}
                digest={digest}
                onOpen={(digestId) => navigate(`/digests/${digestId}`)}
                onRemoveBookmark={() => {
                  void handleUnbookmarkDigest(digest);
                }}
              />
            ))}
            {visibleArticles.map((fav) => {
              const ref = getTargetRef(fav.card);
              return (
                <FeedCard
                  key={`fav-${fav.id}`}
                  item={fav.card}
                  bookmarked
                  reaction={reactionsByKey[ref.targetKey]}
                  onOpen={(itemId) =>
                    navigate(`/item/${itemId}`, {
                      state: {
                        from: `/favorites/folders/${folderId ?? 'none'}`,
                      },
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
      </main>

      {currentFolder && (
        <>
          <FolderMenuSheet
            open={menuOpen}
            folderName={currentFolder.name}
            onClose={() => setMenuOpen(false)}
            onRename={() => {
              setRenameError(null);
              setRenameOpen(true);
            }}
            onDelete={() => setDeleteOpen(true)}
          />

          <CreateFolderSheet
            open={renameOpen}
            mode="rename"
            initialName={currentFolder.name}
            initialDescription={currentFolder.description}
            saving={renaming}
            error={renameError}
            onClose={() => setRenameOpen(false)}
            onSubmit={(payload) => {
              void handleRename(payload);
            }}
          />

          <ConfirmDialog
            open={deleteOpen}
            title="Удалить папку?"
            description={`Папка будет удалена, а ${pluralizeMaterials(totalCount)} останутся в разделе «Без папки».`}
            confirmLabel="Удалить папку"
            cancelLabel="Отмена"
            variant="destructive"
            loading={deleting}
            onConfirm={() => {
              void handleConfirmDelete();
            }}
            onCancel={() => setDeleteOpen(false)}
          />
        </>
      )}
    </MobileShell>
  );
}
