import { useEffect, useRef, useState } from 'react';
import { ChevronRight, Plus, Trash2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { RowSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import {
  deleteGuestSourceLink,
  getGuestSourceLinks,
} from '@/guest/guestSandboxHelpers';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  selectIsGuestMode,
  selectSourcesError,
  selectSourcesItems,
  selectSourcesLoading,
} from '@/store/selectors';
import {
  deleteSourceThunk,
  loadSourcesThunk,
  setSources,
} from '@/store/sourcesSlice';
import { showToast } from '@/store/uiSlice';
import type { SourceLinkResponse, SourceStatus } from '@/types/api';
import { formatRelativeTime } from '@/utils/formatTime';
import { AddSourceSheet } from './AddSourceSheet';

const PLATFORM_META: Record<string, { label: string; dotClass: string }> = {
  telegram: { label: 'Telegram', dotClass: 'bg-source-telegram' },
  habr: { label: 'Habr', dotClass: 'bg-source-habr' },
  reddit: { label: 'Reddit', dotClass: 'bg-source-reddit' },
  youtube: { label: 'YouTube', dotClass: 'bg-source-youtube' },
};

const STATUS_META: Record<
  SourceStatus,
  { label: string; className: string }
> = {
  active: {
    label: 'Активен',
    className: 'border-border-success bg-surface-success text-status-success',
  },
  syncing: {
    label: 'Синхронизация',
    className: 'border-border-warning bg-surface-warning text-status-warning',
  },
  error: {
    label: 'Ошибка',
    className: 'border-border-danger bg-surface-danger text-status-danger',
  },
  disabled: {
    label: 'Отключён',
    className: 'border-border-default bg-surface-subtle text-text-muted',
  },
};

function resolveSourceStatus(source: SourceLinkResponse): SourceStatus {
  if (!source.enabled) {
    return 'disabled';
  }
  return source.status ?? 'active';
}

export function SourcesPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsGuestMode);
  const sources = useAppSelector(selectSourcesItems);
  const loading = useAppSelector(selectSourcesLoading);
  const error = useAppSelector(selectSourcesError);

  const [addSheetOpen, setAddSheetOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<SourceLinkResponse | null>(
    null,
  );
  const [deleting, setDeleting] = useState(false);

  const sourcesReqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (isGuest) {
      dispatch(setSources(getGuestSourceLinks()));
      return;
    }

    sourcesReqRef.current = dispatch(loadSourcesThunk());
    return () => {
      sourcesReqRef.current?.abort();
    };
  }, [dispatch, isGuest]);

  const handleRetry = () => {
    sourcesReqRef.current?.abort();
    sourcesReqRef.current = dispatch(loadSourcesThunk());
  };

  const handleSourceAdded = () => {
    if (isGuest) {
      dispatch(setSources(getGuestSourceLinks()));
    }
    dispatch(showToast({ message: 'Источник добавлен', tone: 'success' }));
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    if (isGuest) {
      deleteGuestSourceLink(deleteTarget.source_id);
      dispatch(setSources(getGuestSourceLinks()));
      setDeleteTarget(null);
      dispatch(showToast({ message: 'Источник удалён', tone: 'info' }));
      return;
    }

    setDeleting(true);
    try {
      const result = await dispatch(deleteSourceThunk(deleteTarget.source_id));
      if (deleteSourceThunk.fulfilled.match(result)) {
        setDeleteTarget(null);
        dispatch(showToast({ message: 'Источник удалён', tone: 'info' }));
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось удалить источник',
            tone: 'error',
          }),
        );
      }
    } finally {
      setDeleting(false);
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Мои источники"
        onBack={() => navigate('/profile')}
        rightSlot={
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-11 shrink-0 rounded-input border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle"
            aria-label="Добавить источник"
            onClick={() => setAddSheetOpen(true)}
          >
            <Plus className="size-5" strokeWidth={1.9} />
          </Button>
        }
      />

      <main className="flex flex-1 flex-col gap-3 p-4">
        {loading && sources.length === 0 ? (
          <div className="flex flex-col gap-3">
            <RowSkeleton />
            <RowSkeleton />
            <RowSkeleton />
          </div>
        ) : error && sources.length === 0 ? (
          <EmptyState
            variant="error"
            title="Не удалось загрузить источники"
            description={error}
            actionLabel="Повторить"
            onAction={handleRetry}
          />
        ) : sources.length === 0 ? (
          <EmptyState
            variant="sources"
            actionLabel="Добавить источник"
            onAction={() => setAddSheetOpen(true)}
          />
        ) : (
          <div className="flex flex-col gap-2.5">
            {sources.map((source) => {
              const status = resolveSourceStatus(source);
              const statusMeta = STATUS_META[status];
              const platformMeta = PLATFORM_META[source.type] ?? {
                label: source.type,
                dotClass: 'bg-text-muted',
              };
              const isBroken = status === 'error';

              return (
                <div
                  key={source.source_id}
                  className={cn(
                    'flex min-h-16 w-full items-center gap-2 rounded-card border bg-surface-card py-2.5 pr-2 pl-4 transition-colors',
                    isBroken
                      ? 'border-border-danger'
                      : 'border-border-default hover:border-border-strong',
                  )}
                >
                  {isBroken ? (
                    <button
                      type="button"
                      onClick={() =>
                        navigate(`/sources/${source.source_id}/broken`)
                      }
                      className="flex min-h-11 min-w-0 flex-1 items-center gap-2 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                    >
                      <div className="flex min-w-0 flex-1 flex-col gap-1">
                        <span className="truncate text-body-semibold text-text-primary">
                          {source.name}
                        </span>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="inline-flex items-center gap-1 rounded-full border border-border-default bg-surface-elevated px-2 py-0.5 text-caption-medium text-text-secondary">
                            <span
                              className={cn(
                                'size-2 shrink-0 rounded-full',
                                platformMeta.dotClass,
                              )}
                              aria-hidden="true"
                            />
                            <span>{platformMeta.label}</span>
                          </span>
                          <span
                            className={cn(
                              'inline-flex items-center rounded-full border px-2 py-0.5 text-caption-medium',
                              statusMeta.className,
                            )}
                          >
                            {statusMeta.label}
                          </span>
                          <span className="text-caption text-text-muted">
                            {formatRelativeTime(
                              source.last_synced_at ?? source.created_at,
                            )}
                          </span>
                        </div>
                      </div>
                      <ChevronRight
                        className="size-4 shrink-0 text-status-danger"
                        strokeWidth={1.8}
                        aria-hidden="true"
                      />
                    </button>
                  ) : (
                    <div className="flex min-w-0 flex-1 flex-col gap-1">
                      <span className="truncate text-body-semibold text-text-primary">
                        {source.name}
                      </span>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="inline-flex items-center gap-1 rounded-full border border-border-default bg-surface-elevated px-2 py-0.5 text-caption-medium text-text-secondary">
                          <span
                            className={cn(
                              'size-2 shrink-0 rounded-full',
                              platformMeta.dotClass,
                            )}
                            aria-hidden="true"
                          />
                          <span>{platformMeta.label}</span>
                        </span>
                        <span
                          className={cn(
                            'inline-flex items-center rounded-full border px-2 py-0.5 text-caption-medium',
                            statusMeta.className,
                          )}
                        >
                          {statusMeta.label}
                        </span>
                        <span className="text-caption text-text-muted">
                          {formatRelativeTime(
                            source.last_synced_at ?? source.created_at,
                          )}
                        </span>
                      </div>
                    </div>
                  )}

                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="size-11 shrink-0 rounded-input text-text-muted hover:bg-surface-danger hover:text-status-danger"
                    aria-label={`Удалить источник ${source.name}`}
                    onClick={() => setDeleteTarget(source)}
                  >
                    <Trash2 className="size-[18px]" strokeWidth={1.8} />
                  </Button>
                </div>
              );
            })}
          </div>
        )}
      </main>

      <AddSourceSheet
        open={addSheetOpen}
        onClose={() => setAddSheetOpen(false)}
        isGuest={isGuest}
        onSuccess={handleSourceAdded}
      />

      <ConfirmDialog
        open={deleteTarget !== null}
        title="Удалить источник?"
        description={`Источник «${deleteTarget?.name ?? ''}» будет отключён и удалён из вашего списка.`}
        confirmLabel="Удалить"
        cancelLabel="Отмена"
        variant="destructive"
        loading={deleting}
        onConfirm={() => {
          void handleConfirmDelete();
        }}
        onCancel={() => setDeleteTarget(null)}
      />
    </MobileShell>
  );
}
