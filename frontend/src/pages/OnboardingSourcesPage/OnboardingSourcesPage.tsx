import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Check, Link2, Trash2 } from 'lucide-react';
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
  type LocalDiscoveryConfirmPayload,
} from '@/hooks/usePlatformDiscovery';
import {
  AddSourceSheet,
  type LocalSourceSavePayload,
  type LocalSourceSaveResult,
} from '@/pages/SourcesPage/AddSourceSheet';
import { useAppDispatch, useAppSelector } from '@/store';
import { enterDemoMode, exitDemoMode } from '@/store/authSlice';
import {
  addDraftSource,
  removeDraftSource,
} from '@/store/onboardingDraftSlice';
import {
  selectAuthMode,
  selectAuthSession,
  selectIsDeferredRegistrationActive,
  selectIsLiveGuest,
  selectOnboardingDraftSources,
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
  const isDeferredRegistration = useAppSelector(
    selectIsDeferredRegistrationActive,
  );
  const draftSources = useAppSelector(selectOnboardingDraftSources);
  const quota = useAppSelector(selectSourcesQuota);
  const isGuest = !session;
  const isGuestOnboarding = !session && !isDeferredRegistration;
  const isUnregisteredGuest = isGuest || isLiveGuest;

  const [guestSources, setGuestSources] = useState<GuestSource[]>(() =>
    isGuestOnboarding ? loadGuestState().sources : [],
  );
  const [addSheetOpen, setAddSheetOpen] = useState(false);
  const [guestPromptOpen, setGuestPromptOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [continueError, setContinueError] = useState<string | null>(null);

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
    if (!session) {
      return;
    }
    const sourcesPromise = dispatch(loadSourcesThunk());
    const quotaPromise = dispatch(loadSourceQuotaThunk(session.userId));
    return () => {
      sourcesPromise.abort();
      quotaPromise.abort();
    };
  }, [dispatch, session]);

  const items: DisplaySourceItem[] = useMemo(
    () =>
      isDeferredRegistration
        ? draftSources.map((source, index) => ({
            id: -(index + 1),
            name: source.name,
            url: source.url,
            type: source.type,
            enabled: true,
          }))
        : isGuestOnboarding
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
    [authSources, draftSources, guestSources, isDeferredRegistration, isGuestOnboarding],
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

  useEffect(() => {
    if (activeCount > 0 && continueError) {
      setContinueError(null);
    }
  }, [activeCount, continueError]);

  const handleDeferredDiscoveryConfirm = useCallback(
    ({ attach, detach }: LocalDiscoveryConfirmPayload) => {
      for (const src of detach) {
        dispatch(removeDraftSource(src.canonicalUrl));
      }
      for (const entry of attach) {
        dispatch(
          addDraftSource({
            type: entry.platform,
            url: entry.canonicalUrl,
            name: entry.title,
          }),
        );
      }
    },
    [dispatch],
  );

  const handleDeferredManualSave = useCallback(
    (payload: LocalSourceSavePayload): LocalSourceSaveResult => {
      const canonicalKey = payload.url.trim().toLowerCase();
      const duplicate = draftSources.some(
        (source) => source.url.trim().toLowerCase() === canonicalKey,
      );
      if (duplicate) {
        return { ok: false, error: 'Вы уже подписаны на этот источник' };
      }
      dispatch(
        addDraftSource({
          type: payload.type,
          url: payload.url,
          name: payload.name,
        }),
      );
      return { ok: true };
    },
    [dispatch, draftSources],
  );

  const discovery = usePlatformDiscovery({
    isGuest,
    isUnregisteredGuest,
    userId: session?.userId,
    activeSources,
    maxActive,
    guestDetachMode: 'remove',
    onLocalConfirm: isDeferredRegistration
      ? handleDeferredDiscoveryConfirm
      : undefined,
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

  const handleRemove = async (item: DisplaySourceItem) => {
    setError(null);
    if (isDeferredRegistration) {
      dispatch(removeDraftSource(item.url));
      return;
    }
    if (isGuestOnboarding) {
      const nextState = updateGuestState((current) => ({
        ...current,
        sources: current.sources.filter((source) => source.id !== item.id),
      }));
      setGuestSources(nextState.sources);
      return;
    }

    const result = await dispatch(deleteSourceThunk(item.id));
    if (deleteSourceThunk.rejected.match(result) && !result.meta.aborted) {
      setError(result.payload ?? 'Не удалось удалить источник');
    }
  };

  const handleContinue = () => {
    if (discovery.saving) {
      return;
    }
    if (activeCount === 0) {
      setContinueError('Добавьте хотя бы один источник, чтобы продолжить');
      const focusTarget =
        document.querySelector<HTMLButtonElement>(
          '[aria-label="Платформы источников"] button',
        ) ??
        document.getElementById('onboarding-manual-source-button');
      focusTarget?.focus();
      return;
    }
    setContinueError(null);
    navigate('/onboarding/interests');
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Источники"
        onBack={() => navigate(isGuestOnboarding ? '/' : '/register')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <div className="flex flex-col gap-2">
          <span className="text-caption-medium text-text-secondary">
            {isGuestOnboarding ? 'Шаг 1 из 2' : 'Шаг 2 из 3'}
          </span>
          <div className="flex items-center gap-1.5" aria-hidden="true">
            {isGuestOnboarding ? (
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

        <Button
          id="onboarding-manual-source-button"
          type="button"
          variant="secondaryAccent"
          onClick={() => setAddSheetOpen(true)}
          className="h-11 min-h-11 w-full rounded-button px-4 text-ui-medium"
        >
          <Link2 className="size-4 shrink-0" strokeWidth={1.8} aria-hidden="true" />
          <span>Есть прямая ссылка? Добавить вручную</span>
        </Button>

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
                      void handleRemove(item);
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
          {continueError && activeCount === 0 && (
            <span
              role="alert"
              className="inline-flex items-center gap-1.5 text-caption-medium text-status-danger"
            >
              <AlertCircle
                className="size-3.5 shrink-0"
                strokeWidth={2}
                aria-hidden="true"
              />
              <span>{continueError}</span>
            </span>
          )}
          <Button
            type="button"
            variant="primary"
            disabled={discovery.saving}
            aria-disabled={activeCount === 0 || discovery.saving}
            className="h-[52px] min-h-11 w-full rounded-button px-6 text-body-semibold disabled:opacity-50"
            onClick={handleContinue}
          >
            Продолжить
          </Button>
          {isGuestOnboarding && (
            <Button
              type="button"
              variant="neutral"
              className="h-12 min-h-11 w-full rounded-button px-6 text-body-semibold"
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
          capabilities={discovery.capabilities}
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
        onLocalSave={
          isDeferredRegistration ? handleDeferredManualSave : undefined
        }
        onSuccess={() => {
          if (isGuestOnboarding) {
            setGuestSources(loadGuestState().sources);
          }
          dispatch(showToast({ message: 'Источник добавлен', tone: 'success' }));
        }}
      />
    </MobileShell>
  );
}
