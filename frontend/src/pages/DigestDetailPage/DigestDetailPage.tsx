import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Bookmark,
  ChevronRight,
  MoreVertical,
  Settings,
  Share2,
  Trash2,
} from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { MoreMenuRow } from '@/components/ListRow/ListRow';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import {
  FolderPickerSheet,
  ShareExportSheet,
  type FolderPickerOption,
} from '@/components/overlays';
import { SafeMarkdownText } from '@/components/SafeMarkdownText/SafeMarkdownText';
import { DetailSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import {
  deleteGuestDigest,
  getGuestDigestDetail,
  getGuestFoldersList,
  toggleGuestDigestFavorite,
} from '@/guest/guestSandboxHelpers';
import { useCreateFolderAction } from '@/hooks/useCreateFolderAction';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  deleteDigestThunk,
  loadDigestDetailThunk,
  removeDigestLocal,
  setActiveDigest,
  toggleDigestFavoriteThunk,
  updateDigestFavoriteLocal,
} from '@/store/digestsSlice';
import { loadFoldersThunk, setFolders } from '@/store/favoritesSlice';
import {
  selectDigestDetailById,
  selectDigestsError,
  selectDigestsLoading,
  selectFavoritesFolders,
  selectFolderCounts,
  selectFolderCountsReady,
  selectIsDemoMode,
} from '@/store/selectors';
import { registerUndoCallback, showToast } from '@/store/uiSlice';
import {
  buildDigestMarkdown,
  buildDigestMarkdownFilename,
} from '@/utils/digestMarkdown';
import {
  getSafeExternalUrl,
  pluralizePublicationsBy,
  pluralizeSources,
} from '@/utils/formatDomain';
import { formatReadingTimeMeta } from '@/utils/formatTime';

export function DigestDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const digestId = Number(id);
  const validId = Number.isInteger(digestId) && digestId > 0;

  const isGuest = useAppSelector(selectIsDemoMode);
  const digest = useAppSelector((state) =>
    validId ? selectDigestDetailById(state, digestId) : undefined,
  );
  const loading = useAppSelector(selectDigestsLoading);
  const error = useAppSelector(selectDigestsError);
  const folders = useAppSelector(selectFavoritesFolders);
  const folderCounts = useAppSelector(selectFolderCounts);
  const folderCountsReady = useAppSelector(selectFolderCountsReady);

  const [shareOpen, setShareOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [savingFolder, setSavingFolder] = useState(false);
  const [removingBookmark, setRemovingBookmark] = useState(false);
  const [guestNotFound, setGuestNotFound] = useState(false);

  const detailReqRef = useRef<{ abort: () => void } | null>(null);
  const foldersReqRef = useRef<{ abort: () => void } | null>(null);
  const bookmarkBusyRef = useRef(false);
  const handleCreateFolder = useCreateFolderAction(isGuest);

  useEffect(() => {
    if (!validId) {
      return;
    }

    if (isGuest) {
      const guestDetail = getGuestDigestDetail(digestId);
      if (guestDetail) {
        setGuestNotFound(false);
        dispatch(setActiveDigest(guestDetail));
        dispatch(setFolders(getGuestFoldersList()));
      } else {
        setGuestNotFound(true);
      }
      return;
    }

    detailReqRef.current = dispatch(loadDigestDetailThunk(digestId));
    foldersReqRef.current = dispatch(loadFoldersThunk());

    return () => {
      detailReqRef.current?.abort();
      foldersReqRef.current?.abort();
    };
  }, [dispatch, isGuest, digestId, validId]);

  const folderOptions = useMemo<FolderPickerOption[]>(() => {
    if (isGuest) {
      return folders.map((folder) => ({
        id: folder.id,
        name: folder.name,
        count: folder.feed_item_ids.length,
      }));
    }
    return folders.map((folder) => ({
      id: folder.id,
      name: folder.name,
      count: folderCountsReady ? (folderCounts.get(folder.id) ?? 0) : undefined,
    }));
  }, [isGuest, folders, folderCounts, folderCountsReady]);

  const uniqueSourcesCount = useMemo(() => {
    if (!digest) return 0;
    const ids = new Set(digest.items.map((item) => item.source.id));
    return ids.size;
  }, [digest]);

  const markdownContent = useMemo(
    () => (digest ? buildDigestMarkdown(digest) : ''),
    [digest],
  );

  const handleConfirmDelete = async () => {
    if (!digest) return;
    if (isGuest) {
      deleteGuestDigest(digest.id);
      dispatch(removeDigestLocal(digest.id));
      setDeleteOpen(false);
      dispatch(showToast({ message: 'Дайджест удалён', tone: 'info' }));
      navigate('/digests', { replace: true });
      return;
    }

    setDeleting(true);
    try {
      const result = await dispatch(deleteDigestThunk(digest.id));
      if (deleteDigestThunk.fulfilled.match(result)) {
        setDeleteOpen(false);
        dispatch(showToast({ message: 'Дайджест удалён', tone: 'info' }));
        navigate('/digests', { replace: true });
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось удалить дайджест',
            tone: 'error',
          }),
        );
      }
    } finally {
      setDeleting(false);
    }
  };

  const handleToggleBookmark = () => {
    if (!digest) return;
    setPickerOpen(true);
  };

  const handleSelectFolder = async (
    folderId: number | null,
    folderNameOverride?: string,
  ) => {
    if (!digest || bookmarkBusyRef.current) return;
    const isEdit = digest.is_favorite;
    const previousFolderId = digest.folder_id ?? null;

    if (isEdit && folderId === previousFolderId) {
      setPickerOpen(false);
      return;
    }

    const folderName =
      folderId === null
        ? 'Без папки'
        : (folderNameOverride?.trim() ||
          folders.find((f) => f.id === folderId)?.name ||
          'выбранную папку');

    if (isGuest) {
      toggleGuestDigestFavorite(digest.id, true, folderId);
      dispatch(
        updateDigestFavoriteLocal({
          id: digest.id,
          isFavorite: true,
          folderId,
        }),
      );
      dispatch(setFolders(getGuestFoldersList()));
      setPickerOpen(false);
      if (isEdit) {
        const undoKey = registerUndoCallback(() => {
          toggleGuestDigestFavorite(digest.id, true, previousFolderId);
          dispatch(
            updateDigestFavoriteLocal({
              id: digest.id,
              isFavorite: true,
              folderId: previousFolderId,
            }),
          );
          dispatch(setFolders(getGuestFoldersList()));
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
                ? 'Дайджест сохранён в избранное'
                : `Сохранено в «${folderName}»`,
            tone: 'success',
          }),
        );
      }
      return;
    }

    bookmarkBusyRef.current = true;
    setSavingFolder(true);
    try {
      const result = await dispatch(
        toggleDigestFavoriteThunk({
          digestId: digest.id,
          body: { is_favorite: true, folder_id: folderId },
        }),
      );
      if (toggleDigestFavoriteThunk.fulfilled.match(result)) {
        setPickerOpen(false);
        if (isEdit) {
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
                  ? 'Дайджест сохранён в избранное'
                  : `Сохранено в «${folderName}»`,
              tone: 'success',
            }),
          );
        }
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось сохранить дайджест',
            tone: 'error',
          }),
        );
      }
    } finally {
      bookmarkBusyRef.current = false;
      setSavingFolder(false);
    }
  };

  const handleRemoveBookmark = async () => {
    if (!digest || !digest.is_favorite || bookmarkBusyRef.current) {
      return;
    }
    const previousFolderId = digest.folder_id ?? null;

    if (isGuest) {
      toggleGuestDigestFavorite(digest.id, false, null);
      dispatch(
        updateDigestFavoriteLocal({
          id: digest.id,
          isFavorite: false,
          folderId: null,
        }),
      );
      dispatch(setFolders(getGuestFoldersList()));
      setPickerOpen(false);
      const undoKey = registerUndoCallback(() => {
        toggleGuestDigestFavorite(digest.id, true, previousFolderId);
        dispatch(
          updateDigestFavoriteLocal({
            id: digest.id,
            isFavorite: true,
            folderId: previousFolderId,
          }),
        );
        dispatch(setFolders(getGuestFoldersList()));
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

    bookmarkBusyRef.current = true;
    setRemovingBookmark(true);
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
              message: result.payload ?? 'Не удалось обновить избранное',
              tone: 'error',
            }),
          );
        }
        return;
      }

      setPickerOpen(false);
      const undoKey = registerUndoCallback(() => {
        dispatch(
          updateDigestFavoriteLocal({
            id: digest.id,
            isFavorite: true,
            folderId: previousFolderId,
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
      bookmarkBusyRef.current = false;
      setRemovingBookmark(false);
    }
  };

  const notFound = !validId || guestNotFound || (!loading && error && !digest);

  if (!digest && loading && !guestNotFound) {
    return (
      <MobileShell>
        <TopBar
          variant="back"
          title="Дайджест"
          onBack={() => navigate('/digests')}
        />
        <main className="flex flex-1 flex-col gap-4 p-4">
          <DetailSkeleton />
        </main>
      </MobileShell>
    );
  }

  if (notFound || !digest) {
    return (
      <MobileShell>
        <TopBar
          variant="back"
          title="Дайджест"
          onBack={() => navigate('/digests')}
        />
        <main className="flex flex-1 flex-col justify-center p-4">
          <EmptyState
            variant="error"
            title="Дайджест не найден"
            description="Возможно, выпуск был удалён или истёк срок хранения."
            actionLabel="К дайджестам"
            onAction={() => navigate('/digests')}
          />
        </main>
      </MobileShell>
    );
  }

  const displayTitle =
    digest.display_title?.trim() || digest.title?.trim() || 'Дайджест';
  const shareUrl = `${window.location.origin}/digests/${digest.id}`;

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Дайджест"
        onBack={() => navigate('/digests')}
        rightSlot={
          <>
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-11 shrink-0 rounded-input border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle"
              aria-label="Поделиться"
              onClick={() => setShareOpen(true)}
            >
              <Share2 className="size-[18px]" strokeWidth={1.8} />
            </Button>
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-11 shrink-0 rounded-input border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle"
              aria-label="Меню дайджеста"
              onClick={() => setMenuOpen(true)}
            >
              <MoreVertical className="size-[18px]" strokeWidth={1.8} />
            </Button>
          </>
        }
      />

      <main className="flex flex-1 flex-col gap-5 p-4 pb-8">
        <div className="flex flex-col gap-2">
          <span className="inline-flex w-fit items-center rounded-full border border-action-primary-border bg-action-primary-soft px-3 py-1 text-caption-medium text-action-primary">
            {digest.type === 'topic' && digest.topic
              ? `По теме: ${digest.topic}`
              : 'Общий дайджест'}
          </span>
          <h1 className="m-0 text-h1 text-text-primary">{displayTitle}</h1>
          <span className="text-caption text-text-muted">
            {formatReadingTimeMeta(
              digest.reading_time_minutes,
              digest.created_at,
            )}
          </span>
        </div>

        {digest.summary_text && (
          <div className="text-[length:var(--reading-font-size)] leading-[1.55] text-text-secondary">
            <SafeMarkdownText text={digest.summary_text} />
          </div>
        )}

        {digest.main_story && (
          <Card className="gap-2.5 rounded-card border-action-primary-border bg-action-primary-soft p-4 shadow-none">
            <span className="text-caption-medium text-action-primary">
              Главное
            </span>
            <h2 className="m-0 text-h3 text-text-primary">
              {digest.main_story.title}
            </h2>
            <div className="text-[length:var(--reading-font-size)] leading-[1.5] text-text-secondary">
              <SafeMarkdownText text={digest.main_story.body} />
            </div>
            {digest.main_story.sources.length > 0 && (
              <div className="flex flex-wrap gap-2 pt-1">
                {digest.main_story.sources.map((src) => {
                  const safeUrl = getSafeExternalUrl(src.url);
                  if (digest.main_story?.item_id) {
                    return (
                      <button
                        key={`${src.name}-${src.url}`}
                        type="button"
                        onClick={() =>
                          navigate(
                            `/item/${digest.main_story?.item_id}/source_reader`,
                          )
                        }
                        className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-full border border-action-primary-border bg-surface-elevated px-3 text-caption-medium text-text-primary hover:bg-surface-subtle"
                      >
                        {src.name}
                      </button>
                    );
                  }
                  return safeUrl ? (
                    <a
                      key={`${src.name}-${src.url}`}
                      href={safeUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-full border border-action-primary-border bg-surface-elevated px-3 text-caption-medium text-text-primary hover:bg-surface-subtle"
                    >
                      {src.name}
                    </a>
                  ) : (
                    <span
                      key={`${src.name}-${src.url}`}
                      className="inline-flex min-h-8 items-center rounded-full border border-action-primary-border bg-surface-elevated px-2.5 text-caption-medium text-text-secondary"
                    >
                      {src.name}
                    </span>
                  );
                })}
              </div>
            )}
          </Card>
        )}

        {digest.other_stories.length > 0 && (
          <section className="flex flex-col gap-3" aria-label="Другие сюжеты">
            {digest.other_stories.map((story) => (
              <Card
                key={`${story.order}-${story.title}`}
                className="gap-2 rounded-card border-border-default bg-surface-card p-4 shadow-card"
              >
                <h2 className="m-0 text-h3 text-text-primary">{story.title}</h2>
                <div className="text-[length:var(--reading-font-size)] leading-[1.5] text-text-secondary">
                  <SafeMarkdownText text={story.body} />
                </div>
                {story.sources.length > 0 && (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {story.sources.map((src) => {
                      const safeUrl = getSafeExternalUrl(src.url);
                      if (story.item_id) {
                        return (
                          <button
                            key={`${src.name}-${src.url}`}
                            type="button"
                            onClick={() =>
                              navigate(`/item/${story.item_id}/source_reader`)
                            }
                            className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-full border border-border-default bg-surface-elevated px-3 text-caption-medium text-text-secondary hover:border-border-strong hover:text-text-primary"
                          >
                            {src.name}
                          </button>
                        );
                      }
                      return safeUrl ? (
                        <a
                          key={`${src.name}-${src.url}`}
                          href={safeUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-full border border-border-default bg-surface-elevated px-3 text-caption-medium text-text-secondary hover:border-border-strong hover:text-text-primary"
                        >
                          {src.name}
                        </a>
                      ) : (
                        <span
                          key={`${src.name}-${src.url}`}
                          className="inline-flex min-h-8 items-center rounded-full border border-border-default bg-surface-elevated px-2.5 text-caption-medium text-text-secondary"
                        >
                          {src.name}
                        </span>
                      );
                    })}
                  </div>
                )}
              </Card>
            ))}
          </section>
        )}

        <p className="m-0 text-ui text-text-muted">
          Собран {pluralizePublicationsBy(digest.items_count)} из{' '}
          {pluralizeSources(uniqueSourcesCount || 1)}
        </p>

        {digest.items.length > 0 && (
          <section className="flex flex-col gap-2" aria-label="Источники">
            <h2 className="m-0 text-h3 text-text-primary">Источники</h2>
            <div className="flex flex-col gap-2">
              {digest.items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => navigate(`/item/${item.id}/source_reader`)}
                  className="flex min-h-14 w-full items-center justify-between gap-3 rounded-card border border-border-default bg-surface-card px-4 py-3 text-left transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                >
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="truncate text-body-medium text-text-primary">
                      {item.title?.trim() || 'Без названия'}
                    </span>
                    <span className="truncate text-caption text-text-muted">
                      {item.source.name}
                    </span>
                  </div>
                  <ChevronRight
                    className="size-4 shrink-0 text-text-muted"
                    strokeWidth={1.8}
                    aria-hidden="true"
                  />
                </button>
              ))}
            </div>
          </section>
        )}

        <div className="pt-2">
          <Button
            type="button"
            className={cn(
              'h-[52px] min-h-11 w-full rounded-button px-6 text-body-semibold',
              digest.is_favorite
                ? 'border border-accent-favorite bg-accent-favorite-soft text-accent-favorite-text hover:bg-accent-favorite-soft/80'
                : 'bg-action-primary text-text-on-action hover:bg-action-primary-pressed',
            )}
            onClick={handleToggleBookmark}
          >
            <Bookmark
              className="size-[18px]"
              strokeWidth={1.9}
              fill={digest.is_favorite ? 'currentColor' : 'none'}
              aria-hidden="true"
            />
            <span>
              {digest.is_favorite ? 'В избранном' : 'Сохранить в Избранное'}
            </span>
          </Button>
        </div>
      </main>

      <ShareExportSheet
        open={shareOpen}
        onClose={() => setShareOpen(false)}
        title={displayTitle}
        shareUrl={shareUrl}
        markdownContent={markdownContent}
        markdownFilename={buildDigestMarkdownFilename(digest)}
        onCopied={() =>
          dispatch(showToast({ message: 'Ссылка скопирована', tone: 'success' }))
        }
        onExported={() =>
          dispatch(showToast({ message: 'Файл Markdown сохранён', tone: 'success' }))
        }
        onCopyError={() =>
          dispatch(
            showToast({
              message: 'Не удалось скопировать ссылку',
              tone: 'error',
            }),
          )
        }
      />

      <BottomSheet
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        title="Меню дайджеста"
        subtitle={displayTitle}
      >
        <div className="flex flex-col gap-2">
          <MoreMenuRow
            title="Настроить дайджест"
            subtitle="Период, тип, источники и время"
            leftIcon={<Settings className="size-[18px]" strokeWidth={1.8} />}
            showChevron
            onClick={() => {
              setMenuOpen(false);
              navigate('/digests/settings');
            }}
          />
          <MoreMenuRow
            title="Удалить"
            subtitle="Убрать выпуск из истории и избранного"
            leftIcon={<Trash2 className="size-[18px]" strokeWidth={1.8} />}
            destructive
            onClick={() => {
              setMenuOpen(false);
              setDeleteOpen(true);
            }}
          />
        </div>
      </BottomSheet>

      <ConfirmDialog
        open={deleteOpen}
        title="Удалить дайджест?"
        description="Выпуск будет удалён из истории и избранного без возможности восстановления."
        confirmLabel="Удалить"
        cancelLabel="Отмена"
        variant="destructive"
        loading={deleting}
        onConfirm={() => {
          void handleConfirmDelete();
        }}
        onCancel={() => setDeleteOpen(false)}
      />

      <FolderPickerSheet
        open={pickerOpen}
        onClose={() => {
          if (!bookmarkBusyRef.current && !savingFolder && !removingBookmark) {
            setPickerOpen(false);
          }
        }}
        folders={folderOptions}
        selectedFolderId={digest.folder_id ?? null}
        title={digest.is_favorite ? 'В избранном' : 'Выбор папки'}
        subtitle={
          digest.is_favorite
            ? 'Выберите папку или уберите материал из избранного'
            : 'Выберите папку для сохранения материала'
        }
        saving={savingFolder}
        removing={removingBookmark}
        onSelect={(folderId, folderName) =>
          handleSelectFolder(folderId, folderName)
        }
        onCreateFolder={handleCreateFolder}
        onRemove={
          digest.is_favorite
            ? () => {
                void handleRemoveBookmark();
              }
            : undefined
        }
      />
    </MobileShell>
  );
}
