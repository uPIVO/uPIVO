import { useEffect, useMemo, useRef, useState } from 'react';
import { Clock, Sparkle } from 'lucide-react';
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

const PERIOD_OPTIONS = [
  { value: 'today', label: 'Сегодня' },
  { value: 'week', label: 'За неделю' },
] as const;

const SCHEDULE_TIME_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;

function getScheduleLabels(scheduleTime: string): {
  title: string;
  meta: string;
} {
  const match = SCHEDULE_TIME_RE.exec(scheduleTime.trim());
  if (!match) {
    return {
      title: `Выпуск настроен на ${scheduleTime}`,
      meta: `По расписанию, ${scheduleTime}`,
    };
  }
  const hour = Number(match[1]);
  const editionName =
    hour < 12
      ? 'Утренний выпуск'
      : hour <= 16
        ? 'Дневной выпуск'
        : 'Вечерний выпуск';
  return {
    title: `${editionName} настроен на ${scheduleTime}`,
    meta: `Сегодня, ${scheduleTime}`,
  };
}

function pluralizePublications(count: number): string {
  const abs = Math.abs(count);
  const mod10 = abs % 10;
  const mod100 = abs % 100;
  if (mod10 === 1 && mod100 !== 11) {
    return `${count} публикация`;
  }
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) {
    return `${count} публикации`;
  }
  return `${count} публикаций`;
}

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
  const scheduleLabels = getScheduleLabels(scheduleTime);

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
      const createdMs = new Date(item.created_at).getTime();
      if (!Number.isNaN(createdMs) && nowMs - createdMs > maxAgeMs) {
        return false;
      }
      return true;
    });
  }, [digests, period]);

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

        <Card
          role="button"
          tabIndex={0}
          onClick={() => navigate('/digests/settings')}
          onKeyDown={(event) => {
            if (event.target !== event.currentTarget) return;
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault();
              navigate('/digests/settings');
            }
          }}
          className="cursor-pointer gap-3 rounded-card border-border-default bg-surface-card p-4 shadow-none transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1 rounded-[6px] border border-accent-secondary-border bg-accent-secondary-soft px-2 py-0.5 text-caption-medium text-accent-secondary">
              <Sparkle className="size-3" strokeWidth={1.8} aria-hidden="true" />
              <span>По расписанию</span>
            </span>
            <span className="text-caption text-text-secondary">
              {scheduleLabels.meta}
            </span>
          </div>
          <h2 className="m-0 text-h2 text-text-primary">
            {scheduleLabels.title}
          </h2>
          <p className="m-0 text-body text-text-secondary">
            Можно собрать внеочередной дайджест прямо сейчас по всем активным
            каналам.
          </p>
        </Card>

        <Button
          type="button"
          className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-5 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
          onClick={() =>
            navigate('/digests/create', {
              state: { period_hours: period === 'week' ? 168 : 24 },
            })
          }
        >
          Собрать дайджест сейчас
        </Button>

        {isGuest && (
          <InfoBanner
            tone="primary"
            title="Гостевой режим"
            description="Вы видите два примера дайджестов — их можно читать и сохранять в локальные папки. Сборка новых выпусков по вашим источникам доступна после создания аккаунта."
          />
        )}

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
                  navigate('/digests/create', {
                    state: { period_hours: period === 'week' ? 168 : 24 },
                  });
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
                      className="cursor-pointer flex-row items-start justify-between gap-2 rounded-card border-border-default bg-surface-card p-4 shadow-card transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                    >
                      <div className="flex min-w-0 flex-1 flex-col gap-1">
                        <h3 className="m-0 line-clamp-2 text-body-semibold text-text-primary">
                          {displayTitle}
                        </h3>
                        <p className="m-0 text-caption text-text-secondary">
                          {formatRelativeTime(item.created_at)},{' '}
                          {pluralizePublications(item.items_count)},{' '}
                          {Math.max(1, item.reading_time_minutes)} мин чтения
                        </p>
                        {!item.is_favorite && (
                          <span className="inline-flex items-center gap-1 pt-0.5 text-caption-medium text-text-muted">
                            <Clock
                              className="size-3 shrink-0"
                              strokeWidth={1.8}
                              aria-hidden="true"
                            />
                            <span>{retentionLabel}</span>
                          </span>
                        )}
                      </div>
                      <BookmarkButton
                        bare
                        active={item.is_favorite}
                        onToggle={() => {
                          void handleToggleBookmark(item);
                        }}
                      />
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
