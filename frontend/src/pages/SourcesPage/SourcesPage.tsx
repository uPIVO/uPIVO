import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronRight, Link2, Plus, RotateCcw, Trash2 } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { GuestRegisterPromptDialog } from '@/components/GuestRegisterPromptDialog/GuestRegisterPromptDialog';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { RowSkeleton } from '@/components/Skeleton/Skeleton';
import {
  PlatformCardsGrid,
  PlatformSourcePicker,
} from '@/components/SourceDiscovery';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import {
  deleteGuestSourceLink,
  getGuestSourceLinks,
  updateGuestSourceLink,
} from '@/guest/guestSandboxHelpers';
import {
  countActiveByPlatform,
  usePlatformDiscovery,
  type ActiveSourceRef,
} from '@/hooks/usePlatformDiscovery';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  selectAuthSession,
  selectIsDemoMode,
  selectIsLiveGuest,
  selectSourcesError,
  selectSourcesItems,
  selectSourcesLoading,
  selectSourcesQuota,
} from '@/store/selectors';
import {
  deleteSourceThunk,
  loadSourceQuotaThunk,
  loadSourcesThunk,
  setSources,
  updateSourceThunk,
} from '@/store/sourcesSlice';
import { showToast } from '@/store/uiSlice';
import {
  SOURCE_CONFLICT_CODES,
  type SourceLinkResponse,
  type SourceStatus,
  type SourceType,
  type SupportedPlatform,
} from '@/types/api';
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

function isSupportedPlatform(type: SourceType): type is SupportedPlatform {
  return (
    type === 'telegram' ||
    type === 'youtube' ||
    type === 'habr' ||
    type === 'reddit'
  );
}

export function SourcesPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const dispatch = useAppDispatch();

  const session = useAppSelector(selectAuthSession);
  const isGuest = useAppSelector(selectIsDemoMode);
  const isLiveGuest = useAppSelector(selectIsLiveGuest);
  const isUnregisteredGuest = isGuest || isLiveGuest;
  const sources = useAppSelector(selectSourcesItems);
  const quota = useAppSelector(selectSourcesQuota);
  const loading = useAppSelector(selectSourcesLoading);
  const error = useAppSelector(selectSourcesError);

  const [platformSheetOpen, setPlatformSheetOpen] = useState(false);
  const [addSheetOpen, setAddSheetOpen] = useState(false);
  const [guestPromptOpen, setGuestPromptOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<SourceLinkResponse | null>(
    null,
  );
  const [deleting, setDeleting] = useState(false);
  const [enablingId, setEnablingId] = useState<number | null>(null);

  const sourcesReqRef = useRef<{ abort: () => void } | null>(null);
  const quotaReqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (isGuest) {
      dispatch(setSources(getGuestSourceLinks()));
      return;
    }

    sourcesReqRef.current = dispatch(loadSourcesThunk());
    if (session?.userId) {
      quotaReqRef.current = dispatch(loadSourceQuotaThunk(session.userId));
    }
    return () => {
      sourcesReqRef.current?.abort();
      quotaReqRef.current?.abort();
    };
  }, [dispatch, isGuest, session?.userId]);

  const activeSources = useMemo<ActiveSourceRef[]>(
    () =>
      sources
        .filter((src) => src.enabled && isSupportedPlatform(src.type))
        .map((src) => ({
          sourceId: src.source_id,
          platform: src.type as SupportedPlatform,
          canonicalUrl: src.canonical_url,
          externalId: src.external_id,
          title: src.name,
        })),
    [sources],
  );

  const countsByPlatform = useMemo(
    () => countActiveByPlatform(activeSources),
    [activeSources],
  );

  const maxActive = quota.maxActive || 20;
  const activeCount = isGuest ? activeSources.length : quota.activeCount;
  const safeMax = Math.max(1, maxActive);
  const progressPct = Math.min(100, Math.max(0, (activeCount / safeMax) * 100));
  const isOverLimit = activeCount > maxActive;

  const discovery = usePlatformDiscovery({
    isGuest,
    isUnregisteredGuest,
    userId: session?.userId,
    activeSources,
    maxActive,
    guestDetachMode: 'disable',
    onGuestUpdated: () => {
      dispatch(setSources(getGuestSourceLinks()));
    },
    onSyncSuccess: (message) => {
      if (isGuest && message) {
        dispatch(showToast({ message, tone: 'success' }));
      }
    },
  });

  const handledQueryRef = useRef<string | null>(null);

  useEffect(() => {
    const oauthCancelled = searchParams.get('oauth_cancelled');
    const importSessionId = searchParams.get('import_session');
    const rawPlatform = searchParams.get('platform');

    if (!oauthCancelled && !importSessionId) {
      return;
    }

    const queryKey = `${oauthCancelled ?? ''}|${importSessionId ?? ''}|${rawPlatform ?? ''}`;
    if (handledQueryRef.current === queryKey) {
      return;
    }
    handledQueryRef.current = queryKey;

    const nextParams = new URLSearchParams(searchParams);
    nextParams.delete('oauth_cancelled');
    nextParams.delete('import_session');
    nextParams.delete('platform');
    setSearchParams(nextParams, { replace: true });

    if (oauthCancelled === '1') {
      dispatch(
        showToast({
          message:
            'Подключение отменено. Вы можете выбрать каналы через поиск или подборки.',
          tone: 'info',
        }),
      );
      return;
    }

    if (importSessionId) {
      const targetPlatform: SupportedPlatform =
        rawPlatform === 'telegram' ||
        rawPlatform === 'youtube' ||
        rawPlatform === 'habr' ||
        rawPlatform === 'reddit'
          ? rawPlatform
          : 'youtube';
      void discovery.hydrateImportSession(importSessionId, targetPlatform);
    }
  }, [discovery, dispatch, searchParams, setSearchParams]);

  const handleRetry = () => {
    sourcesReqRef.current?.abort();
    sourcesReqRef.current = dispatch(loadSourcesThunk());
    if (session?.userId) {
      quotaReqRef.current?.abort();
      quotaReqRef.current = dispatch(loadSourceQuotaThunk(session.userId));
    }
  };

  const handleOpenAddFlow = () => {
    setPlatformSheetOpen(true);
  };

  const handleSelectPlatformFromSheet = (platform: SupportedPlatform) => {
    setPlatformSheetOpen(false);
    discovery.openPicker(platform);
  };

  const handleSourceAdded = () => {
    if (isGuest) {
      dispatch(setSources(getGuestSourceLinks()));
    }
    dispatch(showToast({ message: 'Источник добавлен', tone: 'success' }));
  };

  const handleEnableSource = async (source: SourceLinkResponse) => {
    if (isGuest) {
      if (activeSources.length >= maxActive) {
        dispatch(
          showToast({
            message: `Достигнут лимит ${maxActive} активных источников. Отключите лишний источник, чтобы включить этот.`,
            tone: 'error',
          }),
        );
        return;
      }
      updateGuestSourceLink(source.source_id, { enabled: true });
      dispatch(setSources(getGuestSourceLinks()));
      dispatch(showToast({ message: 'Источник включён', tone: 'success' }));
      return;
    }

    setEnablingId(source.source_id);
    try {
      const result = await dispatch(
        updateSourceThunk({
          sourceId: source.source_id,
          payload: { enabled: true },
        }),
      );
      if (updateSourceThunk.fulfilled.match(result)) {
        dispatch(showToast({ message: 'Источник включён', tone: 'success' }));
      } else if (!result.meta.aborted) {
        const payload = result.payload;
        const message =
          payload?.status === 409 &&
          payload.code === SOURCE_CONFLICT_CODES.QUOTA_EXCEEDED
            ? payload.message ||
              `Достигнут лимит ${maxActive} активных источников. Отключите один из них, чтобы включить этот.`
            : payload?.message ?? 'Не удалось включить источник';
        dispatch(showToast({ message, tone: 'error' }));
      }
    } finally {
      setEnablingId(null);
    }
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
            onClick={handleOpenAddFlow}
          >
            <Plus className="size-5" strokeWidth={1.9} />
          </Button>
        }
      />

      <main className="flex flex-1 flex-col gap-3 p-4">
        <section
          aria-label="Квота активных источников"
          className="flex flex-col gap-2 rounded-card border border-border-default bg-surface-card px-3.5 py-2.5"
        >
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-ui-semibold text-text-primary tabular-nums">
              Активно {activeCount} / {maxActive}
            </span>
            <span
              className={cn(
                'text-caption-medium tabular-nums',
                isOverLimit ? 'text-status-danger' : 'text-text-muted',
              )}
            >
              {activeCount >= maxActive
                ? 'Лимит достигнут'
                : `Свободно: ${Math.max(0, maxActive - activeCount)}`}
            </span>
          </div>
          <div
            role="progressbar"
            aria-label={`Активно ${activeCount} из ${maxActive} источников`}
            aria-valuemin={0}
            aria-valuemax={maxActive}
            aria-valuenow={Math.min(activeCount, maxActive)}
            className="h-1.5 w-full overflow-hidden rounded-full bg-surface-muted"
          >
            <div
              className={cn(
                'h-full rounded-full transition-[width] duration-200 ease-out motion-reduce:transition-none',
                isOverLimit ? 'bg-status-danger' : 'bg-action-primary',
              )}
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </section>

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
            onAction={handleOpenAddFlow}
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
              const isDisabled = status === 'disabled';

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

                  {isDisabled && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      disabled={enablingId === source.source_id}
                      className="size-11 shrink-0 rounded-input text-text-secondary hover:bg-surface-success hover:text-status-success"
                      aria-label={`Включить источник ${source.name}`}
                      onClick={() => {
                        void handleEnableSource(source);
                      }}
                    >
                      <RotateCcw className="size-[18px]" strokeWidth={1.8} />
                    </Button>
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

      <BottomSheet
        open={platformSheetOpen}
        onClose={() => setPlatformSheetOpen(false)}
        title="Добавить источник"
        subtitle="Выберите платформу или вставьте ссылку вручную"
        footer={
          <Button
            type="button"
            variant="outline"
            className="h-12 min-h-11 w-full gap-2 rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
            onClick={() => {
              setPlatformSheetOpen(false);
              setAddSheetOpen(true);
            }}
          >
            <Link2 className="size-4 shrink-0" strokeWidth={1.8} aria-hidden="true" />
            <span>Добавить по ссылке</span>
          </Button>
        }
      >
        <PlatformCardsGrid
          countsByPlatform={countsByPlatform}
          activeCount={activeCount}
          maxActive={maxActive}
          quotaLabelPrefix="Активно"
          onSelectPlatform={handleSelectPlatformFromSheet}
        />
      </BottomSheet>

      {discovery.openPlatform !== null && (
        <PlatformSourcePicker
          open
          platform={discovery.openPlatform}
          onClose={discovery.closePicker}
          onConfirm={() => {
            void discovery.handleConfirm();
          }}
          categories={discovery.categories}
          activeCategory={discovery.activeCategory}
          onSelectCategory={discovery.handleSelectCategory}
          searchQuery={discovery.searchQuery}
          onSearchQueryChange={discovery.handleSearchQueryChange}
          candidates={discovery.displayedCandidates}
          selectedIds={discovery.selectedIds}
          onToggleCandidate={discovery.handleToggleCandidate}
          totalSelectedCount={discovery.totalSelectedCount}
          maxActive={maxActive}
          loading={discovery.loading || discovery.saving}
          error={discovery.error}
          noticeMessage={discovery.searchNotice}
          onRetry={discovery.handleRetry}
          isGuest={isUnregisteredGuest}
          onRequestAuth={() => {
            if (isUnregisteredGuest) {
              setGuestPromptOpen(true);
            } else {
              navigate('/login');
            }
          }}
          onLoadTelegramFolder={
            isUnregisteredGuest ? undefined : discovery.handleLoadTelegramFolder
          }
          telegramFolderLoading={discovery.folderLoading}
          telegramFolderError={discovery.folderError}
          telegramFolderResult={discovery.folderResult}
          capabilities={isUnregisteredGuest ? null : discovery.capabilities}
          oauthStarting={discovery.oauthStarting}
          onStartOAuth={(platform) => {
            void discovery.startOAuth(platform, '/sources');
          }}
          onTelegramAccountStart={discovery.handleTelegramAccountStart}
          onTelegramAccountVerifyCode={discovery.handleTelegramAccountVerifyCode}
          onTelegramAccountVerifyPassword={
            discovery.handleTelegramAccountVerifyPassword
          }
          onTelegramAccountCancel={discovery.handleTelegramAccountCancel}
          onTelegramAccountCompleted={(result) => {
            discovery.handleTelegramImportCompleted(result.import_session_id);
          }}
          importSession={discovery.importSessionResponse}
          importSessionLoading={discovery.importSessionLoading}
          onClearImportSession={discovery.clearImportSession}
        />
      )}

      <GuestRegisterPromptDialog
        open={guestPromptOpen}
        onClose={() => setGuestPromptOpen(false)}
        onRegister={() => {
          setGuestPromptOpen(false);
          navigate('/register');
        }}
        title="Нужен аккаунт Upivo"
        description="Чтобы загрузить подписки из вашего аккаунта, сначала создайте аккаунт Upivo — это займёт 20 секунд."
        registerLabel="Создать аккаунт"
        cancelLabel="Позже"
      />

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
