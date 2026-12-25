import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, Link2, Trash2 } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { GuestRegisterPromptDialog } from '@/components/GuestRegisterPromptDialog/GuestRegisterPromptDialog';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import {
  PlatformCardsGrid,
  PlatformSourcePicker,
} from '@/components/SourceDiscovery';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import {
  loadGuestState,
  updateGuestState,
  type GuestSource,
} from '@/guest/guestStorage';
import {
  countActiveByPlatform,
  usePlatformDiscovery,
  type ActiveSourceRef,
} from '@/hooks/usePlatformDiscovery';
import { AddSourceSheet } from '@/pages/SourcesPage/AddSourceSheet';
import { useAppDispatch, useAppSelector } from '@/store';
import { enterDemoMode, exitDemoMode } from '@/store/authSlice';
import {
  selectAuthMode,
  selectAuthSession,
  selectIsLiveGuest,
  selectSourcesItems,
  selectSourcesQuota,
} from '@/store/selectors';
import {
  deleteSourceThunk,
  loadSourceQuotaThunk,
  loadSourcesThunk,
} from '@/store/sourcesSlice';
import { showToast } from '@/store/uiSlice';
import type { SourceType, SupportedPlatform } from '@/types/api';

interface DisplaySourceItem {
  id: number;
  name: string;
  url: string;
  type: SourceType;
  enabled: boolean;
}

function isSupportedPlatform(type: SourceType): type is SupportedPlatform {
  return (
    type === 'telegram' ||
    type === 'youtube' ||
    type === 'habr' ||
    type === 'reddit'
  );
}

export function OnboardingSourcesPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const dispatch = useAppDispatch();
  const session = useAppSelector(selectAuthSession);
  const authMode = useAppSelector(selectAuthMode);
  const isLiveGuest = useAppSelector(selectIsLiveGuest);
  const authSources = useAppSelector(selectSourcesItems);
  const quota = useAppSelector(selectSourcesQuota);
  const isGuest = !session;
  const isUnregisteredGuest = isGuest || isLiveGuest;

  const [guestSources, setGuestSources] = useState<GuestSource[]>(() =>
    isGuest ? loadGuestState().sources : [],
  );
  const [addSheetOpen, setAddSheetOpen] = useState(false);
  const [guestPromptOpen, setGuestPromptOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const clearedDemoOnMountRef = useRef(false);

  useEffect(() => {
    if (clearedDemoOnMountRef.current) {
      return;
    }
    clearedDemoOnMountRef.current = true;
    if (authMode === 'demo') {
      dispatch(exitDemoMode());
      setGuestSources([]);
    }
  }, [authMode, dispatch]);

  useEffect(() => {
    if (isGuest || !session) {
      return;
    }
    const sourcesPromise = dispatch(loadSourcesThunk());
    const quotaPromise = dispatch(loadSourceQuotaThunk(session.userId));
    return () => {
      sourcesPromise.abort();
      quotaPromise.abort();
    };
  }, [dispatch, isGuest, session]);

  const items: DisplaySourceItem[] = useMemo(
    () =>
      isGuest
        ? guestSources.map((source) => ({
            id: source.id,
            name: source.name,
            url: source.url,
            type: source.type,
            enabled: source.enabled,
          }))
        : authSources.map((source) => ({
            id: source.source_id,
            name: source.name,
            url: source.canonical_url,
            type: source.type,
            enabled: source.enabled,
          })),
    [authSources, guestSources, isGuest],
  );

  const activeSources = useMemo<ActiveSourceRef[]>(
    () =>
      items
        .filter((item) => item.enabled && isSupportedPlatform(item.type))
        .map((item) => ({
          sourceId: item.id,
          platform: item.type as SupportedPlatform,
          canonicalUrl: item.url,
          title: item.name,
        })),
    [items],
  );

  const countsByPlatform = useMemo(
    () => countActiveByPlatform(activeSources),
    [activeSources],
  );

  const maxActive = quota.maxActive || 20;
  const activeCount = activeSources.length;

  const discovery = usePlatformDiscovery({
    isGuest,
    isUnregisteredGuest,
    userId: session?.userId,
    activeSources,
    maxActive,
    guestDetachMode: 'remove',
    onGuestUpdated: () => {
      setGuestSources(loadGuestState().sources);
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

  const handleRemove = async (itemId: number) => {
    setError(null);
    if (isGuest) {
      const nextState = updateGuestState((current) => ({
        ...current,
        sources: current.sources.filter((source) => source.id !== itemId),
      }));
      setGuestSources(nextState.sources);
      return;
    }

    const result = await dispatch(deleteSourceThunk(itemId));
    if (deleteSourceThunk.rejected.match(result) && !result.meta.aborted) {
      setError(result.payload ?? 'Не удалось удалить источник');
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Источники"
        onBack={() => navigate(isGuest ? '/' : '/register')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <div className="flex flex-col gap-2">
          <span className="text-caption-medium text-text-secondary">
            {isGuest ? 'Шаг 1 из 2' : 'Шаг 2 из 3'}
          </span>
          <div className="flex items-center gap-1.5" aria-hidden="true">
            {isGuest ? (
              <>
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-surface-muted" />
              </>
            ) : (
              <>
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-surface-muted" />
              </>
            )}
          </div>
        </div>

        <InfoBanner
          tone="success"
          className="items-center py-2.5"
          icon={<Check className="size-[18px]" strokeWidth={2} />}
          description="Выберите каналы и блоги на нужных платформах"
        />

        <PlatformCardsGrid
          countsByPlatform={countsByPlatform}
          activeCount={activeCount}
          maxActive={maxActive}
          quotaLabelPrefix="Выбрано"
          onSelectPlatform={discovery.openPicker}
          disabled={discovery.saving}
        />

        <button
          type="button"
          onClick={() => setAddSheetOpen(true)}
          className="inline-flex min-h-11 items-center justify-center gap-1.5 self-center rounded-button px-3 text-ui-medium text-text-secondary transition-colors hover:bg-surface-subtle hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
        >
          <Link2 className="size-4 shrink-0" strokeWidth={1.8} aria-hidden="true" />
          <span>Есть прямая ссылка? Добавить вручную</span>
        </button>

        {error && <InfoBanner tone="danger" description={error} />}

        <section
          className="flex flex-col gap-2"
          aria-label="Добавленные источники"
        >
          <div className="flex items-center justify-between">
            <h2 className="m-0 text-body-semibold text-text-primary">
              Выбранные источники
            </h2>
            <span className="text-caption text-text-muted tabular-nums">
              {items.length}
            </span>
          </div>

          {items.length === 0 ? (
            <p className="m-0 rounded-card border border-border-default bg-surface-card p-4 text-ui text-text-secondary">
              Пока ничего не выбрано. Нажмите на платформу выше, чтобы добавить
              хотя бы один источник.
            </p>
          ) : (
            <ul className="m-0 flex list-none flex-col gap-2 p-0">
              {items.map((item) => (
                <li
                  key={item.id}
                  className="flex items-center justify-between gap-2 rounded-card border border-border-default bg-surface-card px-3.5 py-2.5"
                >
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <SourceBadge
                        sourceType={item.type}
                        sourceName={item.name}
                        className="w-fit"
                      />
                      {!item.enabled && (
                        <span className="text-caption text-text-muted">
                          Отключён
                        </span>
                      )}
                    </div>
                    <span className="truncate text-caption text-text-muted">
                      {item.url}
                    </span>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => {
                      void handleRemove(item.id);
                    }}
                    aria-label={`Удалить источник ${item.name}`}
                    className="size-11 shrink-0 rounded-input text-text-secondary hover:bg-surface-danger hover:text-status-danger"
                  >
                    <Trash2 className="size-4" strokeWidth={1.8} />
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="mt-auto flex flex-col gap-2 pt-2 pb-1">
          <Button
            type="button"
            disabled={activeCount === 0 || discovery.saving}
            aria-disabled={activeCount === 0 || discovery.saving}
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed disabled:opacity-50"
            onClick={() => navigate('/onboarding/interests')}
          >
            Продолжить
          </Button>
          {isGuest && (
            <Button
              type="button"
              variant="outline"
              className="h-12 min-h-11 w-full rounded-button border-border-strong bg-surface-elevated px-6 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
              onClick={() => {
                dispatch(enterDemoMode());
                navigate('/feed', { replace: true });
              }}
            >
              Открыть демо без настройки
            </Button>
          )}
        </div>
      </main>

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
            void discovery.startOAuth(platform, '/onboarding/sources');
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
        onSuccess={() => {
          if (isGuest) {
            setGuestSources(loadGuestState().sources);
          }
          dispatch(showToast({ message: 'Источник добавлен', tone: 'success' }));
        }}
      />
    </MobileShell>
  );
}
