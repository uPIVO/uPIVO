import { useEffect, useMemo, useRef, useState } from 'react';
import { CalendarClock, ChevronRight, Clock, Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { BookmarkButton } from '@/components/BookmarkButton/BookmarkButton';
import { BottomTabBar } from '@/components/BottomTabBar/BottomTabBar';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import {
  FolderPickerSheet,
  type FolderPickerOption,
} from '@/components/overlays';
import { SegmentedControl } from '@/components/SegmentedControl/SegmentedControl';
import { FeedSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import {
  getGuestDigestsList,
  getGuestDigestSettingsResponse,
  getGuestFoldersList,
  toggleGuestDigestFavorite,
} from '@/guest/guestSandboxHelpers';
import { loadGuestState } from '@/guest/guestStorage';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  loadDigestsThunk,
  loadDigestSettingsThunk,
  setDigests,
  setDigestSettings,
  toggleDigestFavoriteThunk,
  updateDigestFavoriteLocal,
} from '@/store/digestsSlice';
import { loadFoldersThunk, setFolders } from '@/store/favoritesSlice';
import {
  selectDigestsError,
  selectDigestsItems,
  selectDigestsLoading,
  selectDigestSettings,
  selectFavoritesFolders,
  selectFolderCounts,
  selectFolderCountsReady,
  selectIsGuestMode,
} from '@/store/selectors';
import { registerUndoCallback, showToast } from '@/store/uiSlice';
import type { DigestListItem } from '@/types/api';
import { getDigestRetentionLabel } from '@/utils/digestMarkdown';
import { formatRelativeTime } from '@/utils/formatTime';

type PeriodFilter = 'today' | 'week';
type TypeFilter = 'all' | 'general' | 'topic';

const PERIOD_OPTIONS = [
  { value: 'today', label: 'Сегодня' },
  { value: 'week', label: 'За неделю' },
] as const;

const TYPE_FILTERS: ReadonlyArray<{ value: TypeFilter; label: string }> = [
  { value: 'all', label: 'Все' },
  { value: 'general', label: 'Общие' },
  { value: 'topic', label: 'По темам' },
];

export function DigestsPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsGuestMode);
  const digests = useAppSelector(selectDigestsItems);
  const loading = useAppSelector(selectDigestsLoading);
  const error = useAppSelector(selectDigestsError);
  const settings = useAppSelector(selectDigestSettings);
  const folders = useAppSelector(selectFavoritesFolders);
  const folderCounts = useAppSelector(selectFolderCounts);
  const folderCountsReady = useAppSelector(selectFolderCountsReady);

  const [period, setPeriod] = useState<PeriodFilter>('today');
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all');
  const [pickerDigestId, setPickerDigestId] = useState<number | null>(null);
  const [pickerSelectedFolderId, setPickerSelectedFolderId] = useState<
    number | null
  >(null);
  const [savingFolder, setSavingFolder] = useState(false);

  const digestsReqRef = useRef<{ abort: () => void } | null>(null);
  const settingsReqRef = useRef<{ abort: () => void } | null>(null);
  const foldersReqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (isGuest) {
      dispatch(setDigests(getGuestDigestsList()));
      dispatch(setDigestSettings(getGuestDigestSettingsResponse()));
      dispatch(setFolders(getGuestFoldersList()));
      return;
    }

    digestsReqRef.current = dispatch(loadDigestsThunk());
    settingsReqRef.current = dispatch(loadDigestSettingsThunk());
    foldersReqRef.current = dispatch(loadFoldersThunk());

    return () => {
      digestsReqRef.current?.abort();
      settingsReqRef.current?.abort();
      foldersReqRef.current?.abort();
    };
  }, [dispatch, isGuest]);

  const scheduleTime = settings?.schedule_time ?? '20:00';

  const folderOptions = useMemo<FolderPickerOption[]>(() => {
    if (isGuest) {
      const counts = new Map<number, number>();
      for (const bookmark of loadGuestState().bookmarks) {
        if (bookmark.folderId !== null) {
          counts.set(bookmark.folderId, (counts.get(bookmark.folderId) ?? 0) + 1);
        }
      }
      return folders.map((folder) => ({
        id: folder.id,
        name: folder.name,
        count: counts.get(folder.id) ?? 0,
      }));
    }
    return folders.map((folder) => ({
      id: folder.id,
      name: folder.name,
      count: folderCountsReady ? (folderCounts.get(folder.id) ?? 0) : undefined,
    }));
  }, [isGuest, folders, folderCounts, folderCountsReady]);

  const filteredDigests = useMemo(() => {
    const nowMs = Date.now();
    const maxAgeMs =
      period === 'today' ? 24 * 60 * 60 * 1000 : 7 * 24 * 60 * 60 * 1000;

    return digests.filter((item) => {
      if (typeFilter !== 'all' && item.type !== typeFilter) {
        return false;
      }
      const createdMs = new Date(item.created_at).getTime();
      if (!Number.isNaN(createdMs) && nowMs - createdMs > maxAgeMs) {
        return false;
      }
      return true;
    });
  }, [digests, period, typeFilter]);

  const handleRetry = () => {
    digestsReqRef.current?.abort();
    digestsReqRef.current = dispatch(loadDigestsThunk());
  };

  const handleToggleBookmark = async (item: DigestListItem) => {
    if (item.is_favorite) {
      const prevFolderId = item.folder_id ?? null;
      dispatch(
        updateDigestFavoriteLocal({
          id: item.id,
          isFavorite: false,
          folderId: null,
        }),
      );

      if (isGuest) {
        toggleGuestDigestFavorite(item.id, false, null);
        const undoKey = registerUndoCallback(() => {
          toggleGuestDigestFavorite(item.id, true, prevFolderId);
          dispatch(
            updateDigestFavoriteLocal({
              id: item.id,
              isFavorite: true,
              folderId: prevFolderId,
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
          digestId: item.id,
          body: { is_favorite: false, folder_id: null },
        }),
      );
      if (toggleDigestFavoriteThunk.rejected.match(result)) {
        if (!result.meta.aborted) {
          dispatch(
            updateDigestFavoriteLocal({
              id: item.id,
              isFavorite: true,
              folderId: prevFolderId,
            }),
          );
          dispatch(
            showToast({
              message: result.payload ?? 'Не удалось обновить избранное',
              tone: 'error',
            }),
          );
        }
        return;
      }

      const undoKey = registerUndoCallback(() => {
        dispatch(
          updateDigestFavoriteLocal({
            id: item.id,
            isFavorite: true,
            folderId: prevFolderId,
          }),
        );
        void dispatch(
          toggleDigestFavoriteThunk({
            digestId: item.id,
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
      return;
    }

    setPickerDigestId(item.id);
    setPickerSelectedFolderId(item.folder_id ?? null);
  };

  const handleSelectFolder = async (folderId: number | null) => {
    if (pickerDigestId === null) {
      return;
    }
    const targetId = pickerDigestId;
    const folderName =
      folderId === null
        ? 'Без папки'
        : (folders.find((f) => f.id === folderId)?.name ?? 'выбранную папку');

    if (isGuest) {
      toggleGuestDigestFavorite(targetId, true, folderId);
      dispatch(
        updateDigestFavoriteLocal({
          id: targetId,
          isFavorite: true,
          folderId,
        }),
      );
      setPickerDigestId(null);
      dispatch(
        showToast({
          message:
            folderId === null
              ? 'Дайджест сохранён в избранное'
              : `Сохранено в «${folderName}»`,
          tone: 'success',
        }),
      );
      return;
    }

    setSavingFolder(true);
    try {
      const result = await dispatch(
        toggleDigestFavoriteThunk({
          digestId: targetId,
          body: { is_favorite: true, folder_id: folderId },
        }),
      );
      if (toggleDigestFavoriteThunk.fulfilled.match(result)) {
        setPickerDigestId(null);
        dispatch(
          showToast({
            message:
              folderId === null
                ? 'Дайджест сохранён в избранное'
                : `Сохранено в «${folderName}»`,
            tone: 'success',
          }),
        );
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось сохранить дайджест',
            tone: 'error',
          }),
        );
      }
    } finally {
      setSavingFolder(false);
    }
  };

  return (
    <MobileShell>
      <TopBar variant="main" title="Дайджесты" />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <SegmentedControl
          ariaLabel="Период выпусков"
          options={PERIOD_OPTIONS}
          value={period}
          onChange={setPeriod}
        />

        <div
          role="group"
          aria-label="Тип дайджеста"
          className="flex flex-wrap gap-2"
        >
          {TYPE_FILTERS.map((chip) => {
            const active = typeFilter === chip.value;
            return (
              <button
                key={chip.value}
                type="button"
                aria-pressed={active}
                onClick={() => setTypeFilter(chip.value)}
                className={cn(
                  'inline-flex min-h-11 items-center rounded-full border px-4 text-ui-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
                  active
                    ? 'border-action-primary bg-action-primary-soft text-action-primary'
                    : 'border-border-default bg-surface-elevated text-text-secondary hover:border-border-strong hover:text-text-primary',
                )}
              >
                {chip.label}
              </button>
            );
          })}
        </div>

        <Card className="gap-3 rounded-card border-action-primary-border bg-action-primary-soft p-4 shadow-none">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <span className="inline-flex items-center gap-1.5 text-caption-medium text-action-primary">
                <CalendarClock className="size-4" strokeWidth={1.9} aria-hidden="true" />
                <span>По расписанию</span>
              </span>
              <button
                type="button"
                onClick={() => navigate('/digests/settings')}
                className="flex min-h-11 w-full items-center justify-between gap-2 rounded-input border border-action-primary-border bg-surface-elevated px-3.5 py-2 text-left transition-colors hover:bg-surface-card focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
              >
                <span className="flex min-w-0 flex-col">
                  <span className="text-body-semibold text-text-primary">
                    Каждый день, {scheduleTime}
                  </span>
                  <span className="text-caption text-text-muted">
                    Настроить период, тип и источники
                  </span>
                </span>
                <ChevronRight
                  className="size-4 shrink-0 text-text-muted"
                  strokeWidth={1.8}
                  aria-hidden="true"
                />
              </button>
            </div>
          </div>

          <Button
            type="button"
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-5 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            onClick={() => navigate('/digests/create')}
          >
            <Sparkles className="size-[18px]" strokeWidth={1.9} aria-hidden="true" />
            <span>Собрать дайджест сейчас</span>
          </Button>
        </Card>

        {isGuest && (
          <InfoBanner
            tone="primary"
            title="Гостевой режим"
            description="Вы видите два примера дайджестов — их можно читать и сохранять в локальные папки. Сборка новых выпусков по вашим источникам доступна после создания аккаунта."
          />
        )}

        <InfoBanner
          tone="info"
          icon={<Clock className="size-[18px]" strokeWidth={1.9} />}
          description="Обычные дайджесты хранятся 3 дня и затем удаляются автоматически. Сохраните выпуск флажком, чтобы оставить его в избранном."
        />

        <section className="flex flex-col gap-3" aria-label="Прошлые выпуски">
          <h2 className="m-0 text-h3 text-text-primary">Прошлые выпуски</h2>

          {loading && digests.length === 0 ? (
            <FeedSkeleton count={3} />
          ) : error && digests.length === 0 ? (
            <EmptyState
              variant="error"
              title="Не удалось загрузить дайджесты"
              description={error}
              actionLabel="Повторить"
              onAction={handleRetry}
            />
          ) : filteredDigests.length === 0 ? (
            <EmptyState
              variant="digests"
              title={
                digests.length === 0
                  ? 'Дайджестов пока нет'
                  : 'За выбранный период выпусков нет'
              }
              description={
                digests.length === 0
                  ? 'Соберите первый общий или тематический дайджест по своим источникам.'
                  : 'Переключите период на «За неделю» или соберите новый выпуск.'
              }
              actionLabel={
                period === 'today' && digests.length > 0
                  ? 'Показать за неделю'
                  : 'Собрать дайджест'
              }
              onAction={() => {
                if (period === 'today' && digests.length > 0) {
                  setPeriod('week');
                } else {
                  navigate('/digests/create');
                }
              }}
            />
          ) : (
            <div className="flex flex-col gap-3">
              {filteredDigests.map((item) => {
                const displayTitle =
                  item.display_title?.trim() || item.title?.trim() || 'Дайджест';
                const retentionLabel = getDigestRetentionLabel(
                  item.created_at,
                  item.is_favorite,
                );
                return (
                  <article key={item.id}>
                    <Card
                      role="button"
                      tabIndex={0}
                      onClick={() => navigate(`/digests/${item.id}`)}
                      onKeyDown={(event) => {
                        if (event.target !== event.currentTarget) return;
                        if (event.key === 'Enter' || event.key === ' ') {
                          event.preventDefault();
                          navigate(`/digests/${item.id}`);
                        }
                      }}
                      className="cursor-pointer gap-2.5 rounded-card border-border-default bg-surface-card p-4 shadow-card transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
                          <span className="inline-flex items-center rounded-full border border-border-default bg-surface-elevated px-2.5 py-0.5 text-caption-medium text-text-secondary">
                            {item.type === 'topic' && item.topic
                              ? item.topic
                              : 'Общий'}
                          </span>
                          <span
                            className={cn(
                              'inline-flex items-center rounded-full border px-2.5 py-0.5 text-caption-medium',
                              item.is_favorite
                                ? 'border-accent-favorite bg-accent-favorite-soft text-accent-favorite-text'
                                : 'border-border-default bg-surface-subtle text-text-muted',
                            )}
                          >
                            {retentionLabel}
                          </span>
                        </div>
                        <BookmarkButton
                          active={item.is_favorite}
                          onToggle={() => {
                            void handleToggleBookmark(item);
                          }}
                        />
                      </div>

                      <h3 className="m-0 line-clamp-2 text-h3 text-text-primary">
                        {displayTitle}
                      </h3>

                      {(item.teaser || item.preview) && (
                        <p className="m-0 line-clamp-2 text-body text-text-secondary">
                          {item.teaser || item.preview}
                        </p>
                      )}

                      <div className="flex items-center justify-between gap-2 pt-0.5 text-caption text-text-muted">
                        <span>
                          {Math.max(1, item.reading_time_minutes)} мин чтения
                        </span>
                        <span>{formatRelativeTime(item.created_at)}</span>
                      </div>
                    </Card>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </main>

      <BottomTabBar />

      <FolderPickerSheet
        open={pickerDigestId !== null}
        onClose={() => setPickerDigestId(null)}
        folders={folderOptions}
        selectedFolderId={pickerSelectedFolderId}
        saving={savingFolder}
        onSelect={(folderId) => {
          void handleSelectFolder(folderId);
        }}
      />
    </MobileShell>
  );
}
