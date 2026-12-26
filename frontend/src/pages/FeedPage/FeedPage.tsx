import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react';
import { ArrowUp, Filter, Loader2, RefreshCw, WifiOff, X } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { subscribeFeedStream } from '@/api/feedApi';
import { BottomTabBar } from '@/components/BottomTabBar/BottomTabBar';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { FeedCard } from '@/components/FeedCard/FeedCard';
import { GuestRegisterPromptDialog } from '@/components/GuestRegisterPromptDialog/GuestRegisterPromptDialog';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import {
  FilterSheet,
  FolderPickerSheet,
  type FilterSourceOption,
} from '@/components/overlays';
import { SearchBar } from '@/components/SearchBar/SearchBar';
import { FeedSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { DEMO_FEED_DETAILS, DEMO_FEED_ITEMS } from '@/guest/demoData';
import {
  filterGuestFeedItems,
  getGuestFeedHydration,
  getGuestFilterSources,
  setGuestReaction,
} from '@/guest/guestFeedHelpers';
import { useBookmarkFlow } from '@/hooks/useBookmarkFlow';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  flushPendingNewItems,
  hideItem,
  hydrateGuestFeed,
  loadFeedPage,
  mergeCardReady,
  queuePendingCard,
  resetFeedFilters,
  restoreHiddenItem,
  selectFeedPendingNewCount,
  selectFeedStreamStatus,
  setFeedFilters,
  setFeedQuery,
  setReactionKey,
  setScrollY,
  setStreamStatus,
  toggleReaction,
} from '@/store/feedSlice';
import {
  fetchInterestsRecalculationStatusThunk,
} from '@/store/interestsSlice';
import {
  applyManualRunStreamProgress,
  clearManualRunError,
  fetchManualRunStatusThunk,
  markManualRunSeen,
  selectIsManualRunActive,
  selectManualRunError,
  selectManualRunLastSeenMap,
  selectManualRunStatus,
  selectManualRunTriggering,
  triggerManualRunThunk,
} from '@/store/manualRunSlice';
import {
  applyInitialRunStreamProgress,
  clearOnboardingError,
  dismissInitialRunBanner,
  fetchInitialRunStatusThunk,
  retryInitialRunThunk,
} from '@/store/onboardingSlice';
import {
  selectActiveFeedFiltersCount,
  selectAuthSession,
  selectCanUseManualRun,
  selectFeedCardItems,
  selectFeedError,
  selectFeedHasMore,
  selectFeedIsBackgroundSyncing,
  selectFeedOfflineCached,
  selectFeedQuery,
  selectFeedScrollY,
  selectFeedSourceIds,
  selectFeedSourceTypes,
  selectFeedStatus,
  selectFeedTotal,
  selectInitialRun,
  selectInitialRunDismissKey,
  selectInterestsRecalculation,
  selectIsDemoMode,
  selectIsGuestUnrestricted,
  selectIsInitialRunActive,
  selectIsInitialRunBannerDismissed,
  selectIsInterestsRecalculating,
  selectIsLiveGuest,
  selectOnboardingError,
  selectOnboardingRetrying,
  selectSourcesItems,
} from '@/store/selectors';
import { loadSourcesThunk } from '@/store/sourcesSlice';
import { showToast } from '@/store/uiSlice';
import {
  SUPPORTED_PLATFORMS,
  type FeedbackType,
  type InitialRunStatusResponse,
  type SourceType,
  type SupportedPlatform,
  type TargetType,
} from '@/types/api';
import { formatFoundPublications } from '@/utils/formatDomain';

const PLATFORM_LABELS: Record<SupportedPlatform, string> = {
  telegram: 'Telegram',
  habr: 'Habr',
  reddit: 'Reddit',
  youtube: 'YouTube',
};

function isSupportedPlatform(value: SourceType): value is SupportedPlatform {
  return (SUPPORTED_PLATFORMS as readonly string[]).includes(value);
}

const SEARCH_DEBOUNCE_MS = 300;
const INITIAL_RUN_POLL_INTERVAL_MS = 3000;
const MANUAL_RUN_POLL_INTERVAL_MS = 3000;
const INTERESTS_RECALC_POLL_INTERVAL_MS = 2000;
const AUTO_INSERT_SCROLL_THRESHOLD_PX = 120;
const STREAM_FILTER_REFRESH_DEBOUNCE_MS = 300;
const STREAM_RECONNECT_DELAYS_MS = [3000, 6000, 12000] as const;
const STREAM_FALLBACK_POLL_INTERVAL_MS = 3000;

function formatLocalTimeHHMM(isoString: string | null | undefined): string | null {
  if (!isoString) {
    return null;
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  return date.toLocaleTimeString('ru-RU', {
    hour: '2-digit',
    minute: '2-digit',
  });
}

function getInitialRunFallbackMessage(run: InitialRunStatusResponse): string {
  switch (run.status) {
    case 'queued':
      if (run.reason_code === 'waiting_for_lock') {
        return 'Сейчас выполняется другое обновление — ваша синхронизация начнётся сразу после него.';
      }
      return 'Ставим первичную синхронизацию в очередь — скоро в ленте появятся материалы.';
    case 'running':
      return 'Собираем свежие публикации и готовим короткие выжимки по вашим источникам.';
    case 'completed':
      return 'Первичная синхронизация завершена — лента обновлена по вашим источникам.';
    case 'completed_with_warnings':
      return 'Основные материалы уже в ленте, но часть данных обновить не удалось.';
    case 'failed':
      return 'Во время первичной синхронизации произошла ошибка. Попробуйте ещё раз.';
    case 'not_started':
    case 'skipped':
      return '';
  }
}

export function FeedPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsDemoMode);
  const isLiveGuest = useAppSelector(selectIsLiveGuest);
  const isGuestUnrestricted = useAppSelector(selectIsGuestUnrestricted);
  const canUseManualRun = useAppSelector(selectCanUseManualRun);
  const authSession = useAppSelector(selectAuthSession);
  const cardItems = useAppSelector(selectFeedCardItems);
  const total = useAppSelector(selectFeedTotal);
  const status = useAppSelector(selectFeedStatus);
  const isBackgroundSyncing = useAppSelector(selectFeedIsBackgroundSyncing);
  const error = useAppSelector(selectFeedError);
  const hasMore = useAppSelector(selectFeedHasMore);
  const scrollY = useAppSelector(selectFeedScrollY);
  const query = useAppSelector(selectFeedQuery);
  const sourceTypes = useAppSelector(selectFeedSourceTypes);
  const sourceIds = useAppSelector(selectFeedSourceIds);
  const activeFiltersCount = useAppSelector(selectActiveFeedFiltersCount);
  const offlineCached = useAppSelector(selectFeedOfflineCached);
  const authSources = useAppSelector(selectSourcesItems);
  const initialRun = useAppSelector(selectInitialRun);
  const isInitialRunActive = useAppSelector(selectIsInitialRunActive);
  const initialRunDismissKey = useAppSelector(selectInitialRunDismissKey);
  const isInitialRunBannerDismissed = useAppSelector(
    selectIsInitialRunBannerDismissed,
  );
  const onboardingRetrying = useAppSelector(selectOnboardingRetrying);
  const onboardingError = useAppSelector(selectOnboardingError);
  const manualRunStatus = useAppSelector(selectManualRunStatus);
  const isManualRunActive = useAppSelector(selectIsManualRunActive);
  const manualRunTriggering = useAppSelector(selectManualRunTriggering);
  const manualRunError = useAppSelector(selectManualRunError);
  const manualRunLastSeenMap = useAppSelector(selectManualRunLastSeenMap);
  const pendingNewCount = useAppSelector(selectFeedPendingNewCount);
  const streamStatus = useAppSelector(selectFeedStreamStatus);
  const interestsRecalculation = useAppSelector(selectInterestsRecalculation);
  const isInterestsRecalculating = useAppSelector(selectIsInterestsRecalculating);

  const [searchInput, setSearchInput] = useState(query);
  const [filterOpen, setFilterOpen] = useState(false);
  const [visibleTerminalManualRunId, setVisibleTerminalManualRunId] = useState<
    number | null
  >(null);
  const [showManualRunTriggerErrorBanner, setShowManualRunTriggerErrorBanner] =
    useState(false);
  const [registerPromptOpen, setRegisterPromptOpen] = useState(false);

  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const activeLoadRef = useRef<{ abort: () => void } | null>(null);
  const sourcesLoadRef = useRef<{ abort: () => void } | null>(null);
  const initialRunLoadRef = useRef<{ abort: () => void } | null>(null);
  const manualRunLoadRef = useRef<{ abort: () => void } | null>(null);
  const interestsRecalcLoadRef = useRef<{ abort: () => void } | null>(null);
  const isMountedRef = useRef(true);
  const prevIsInitialRunActiveRef = useRef(false);
  const prevIsManualRunActiveRef = useRef(false);
  const prevIsInterestsRecalculatingRef = useRef(isInterestsRecalculating);
  const sseReloadedInitialRunGenRef = useRef<number | null>(null);
  const sseReloadedManualRunIdRef = useRef<number | null>(null);
  const surfacedManualRunIdRef = useRef<number | null>(null);
  const lastAutoUnlockDeadlineRef = useRef<string | null>(null);
  const debounceTimerRef = useRef<number | null>(null);
  const scrollRestoredRef = useRef(false);
  const itemsLengthRef = useRef(0);
  const isSearchOrFilteredRef = useRef(false);
  const reloadAuthFeedRef = useRef<() => void>(() => {});
  const canUseManualRunRef = useRef(canUseManualRun);
  const startManualRunStatusFetchRef = useRef<(force: boolean) => void>(() => {});

  const bookmarkFlow = useBookmarkFlow(isGuest);

  const selectedPlatforms = useMemo<SupportedPlatform[]>(
    () => sourceTypes.filter(isSupportedPlatform),
    [sourceTypes],
  );

  const filterSources = useMemo<FilterSourceOption[]>(() => {
    if (isGuest) {
      return getGuestFilterSources();
    }
    return authSources.map((src) => ({
      id: src.source_id,
      name: src.name,
      type: src.type,
    }));
  }, [isGuest, authSources]);

  const sourcesById = useMemo(() => {
    const map = new Map<number, FilterSourceOption>();
    for (const src of filterSources) {
      map.set(src.id, src);
    }
    return map;
  }, [filterSources]);

  // Keep local search input synced if filters are reset externally
  useEffect(() => {
    setSearchInput(query);
  }, [query]);

  // Hydrate guest sandbox or load authenticated feed on mount
  useEffect(() => {
    if (isGuest) {
      if (status === 'idle') {
        const hydration = getGuestFeedHydration();
        dispatch(
          hydrateGuestFeed({
            items: DEMO_FEED_ITEMS,
            detailsById: DEMO_FEED_DETAILS,
            bookmarkedKeys: hydration.bookmarkedKeys,
            reactionsByKey: hydration.reactionsByKey,
            hiddenIds: hydration.hiddenIds,
          }),
        );
      }
      return;
    }

    if (status === 'idle') {
      activeLoadRef.current = dispatch(loadFeedPage({ reset: true }));
    }
  }, [isGuest, status, dispatch]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const startManualRunStatusFetch = useCallback(
    (force: boolean) => {
      if (!isMountedRef.current || !canUseManualRun) {
        return;
      }
      if (force) {
        manualRunLoadRef.current?.abort();
        manualRunLoadRef.current = null;
      } else if (manualRunLoadRef.current !== null) {
        return;
      }

      const req = dispatch(fetchManualRunStatusThunk());
      manualRunLoadRef.current = req;
      void req.finally(() => {
        if (manualRunLoadRef.current === req) {
          manualRunLoadRef.current = null;
        }
      });
    },
    [dispatch, canUseManualRun],
  );

  useEffect(() => {
    return () => {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
      }
      activeLoadRef.current?.abort();
      activeLoadRef.current = null;
      sourcesLoadRef.current?.abort();
      sourcesLoadRef.current = null;
      initialRunLoadRef.current?.abort();
      initialRunLoadRef.current = null;
      manualRunLoadRef.current?.abort();
      manualRunLoadRef.current = null;
      interestsRecalcLoadRef.current?.abort();
      interestsRecalcLoadRef.current = null;
    };
  }, []);

  // Hydrate interests recalculation status on authenticated mount
  useEffect(() => {
    if (isGuest || !authSession) {
      return;
    }

    const req = dispatch(fetchInterestsRecalculationStatusThunk());
    interestsRecalcLoadRef.current = req;
    return () => {
      req.abort();
      if (interestsRecalcLoadRef.current === req) {
        interestsRecalcLoadRef.current = null;
      }
    };
  }, [isGuest, authSession, dispatch]);

  // Poll interests recalculation status every 2s while queued/running
  useEffect(() => {
    if (isGuest || !authSession || !isInterestsRecalculating) {
      return;
    }

    const poll = () => {
      if (document.visibilityState === 'hidden') {
        return;
      }
      interestsRecalcLoadRef.current?.abort();
      interestsRecalcLoadRef.current = dispatch(
        fetchInterestsRecalculationStatusThunk(),
      );
    };

    const intervalId = window.setInterval(
      poll,
      INTERESTS_RECALC_POLL_INTERVAL_MS,
    );

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        poll();
      }
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [isGuest, authSession, isInterestsRecalculating, dispatch]);

  // Hydrate initial-run status on authenticated mount (0 requests for guest)
  useEffect(() => {
    if (isGuest || !authSession) {
      return;
    }

    const req = dispatch(fetchInitialRunStatusThunk());
    initialRunLoadRef.current = req;
    return () => {
      req.abort();
      if (initialRunLoadRef.current === req) {
        initialRunLoadRef.current = null;
      }
    };
  }, [isGuest, authSession, dispatch]);

  // Visibility-aware 3s polling strictly while initial run is active and SSE is not connected
  useEffect(() => {
    if (
      isGuest ||
      !authSession ||
      !isInitialRunActive ||
      streamStatus === 'connected'
    ) {
      return;
    }

    const poll = () => {
      if (document.visibilityState === 'hidden') {
        return;
      }
      initialRunLoadRef.current = dispatch(fetchInitialRunStatusThunk());
    };

    const intervalId = window.setInterval(poll, INITIAL_RUN_POLL_INTERVAL_MS);

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        poll();
      }
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [isGuest, authSession, isInitialRunActive, streamStatus, dispatch]);

  // Hydrate manual-run status on mount when user can run manual refresh
  useEffect(() => {
    if (!canUseManualRun) {
      return;
    }

    const req = dispatch(fetchManualRunStatusThunk());
    manualRunLoadRef.current = req;
    void req.finally(() => {
      if (manualRunLoadRef.current === req) {
        manualRunLoadRef.current = null;
      }
    });
    return () => {
      req.abort();
      if (manualRunLoadRef.current === req) {
        manualRunLoadRef.current = null;
      }
    };
  }, [canUseManualRun, dispatch]);

  // Visibility-aware 3s polling strictly while manual run is active and SSE is not connected
  useEffect(() => {
    if (
      !canUseManualRun ||
      !isManualRunActive ||
      streamStatus === 'connected'
    ) {
      return;
    }

    const poll = () => {
      if (document.visibilityState === 'hidden') {
        return;
      }
      startManualRunStatusFetch(false);
    };

    const intervalId = window.setInterval(poll, MANUAL_RUN_POLL_INTERVAL_MS);

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        poll();
      }
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [
    canUseManualRun,
    isManualRunActive,
    streamStatus,
    startManualRunStatusFetch,
  ]);

  const hasValidManualRunStatus =
    manualRunStatus !== null &&
    !Array.isArray(manualRunStatus) &&
    typeof manualRunStatus.can_run === 'boolean';
  const validManualRunStatus = hasValidManualRunStatus ? manualRunStatus : null;
  const manualLastRun = validManualRunStatus?.last_run ?? null;

  // Auto-unlock timer when cooldown or UTC daily quota deadline passes
  useEffect(() => {
    if (!canUseManualRun || !validManualRunStatus) {
      return;
    }

    const deadlineIso =
      validManualRunStatus.block_reason === 'cooldown'
        ? validManualRunStatus.cooldown_until
        : validManualRunStatus.block_reason === 'daily_limit'
          ? validManualRunStatus.daily_quota_resets_at
          : null;

    if (!deadlineIso) {
      lastAutoUnlockDeadlineRef.current = null;
      return;
    }

    const deadlineMs = Date.parse(deadlineIso);
    if (Number.isNaN(deadlineMs)) {
      return;
    }

    if (lastAutoUnlockDeadlineRef.current === deadlineIso) {
      return;
    }

    const delayMs = Math.max(0, deadlineMs - Date.now() + 250);
    const timerId = window.setTimeout(() => {
      lastAutoUnlockDeadlineRef.current = deadlineIso;
      startManualRunStatusFetch(true);
    }, delayMs);

    return () => {
      window.clearTimeout(timerId);
    };
  }, [canUseManualRun, validManualRunStatus, startManualRunStatusFetch]);

  useLayoutEffect(() => {
    if (scrollRestoredRef.current) {
      return;
    }
    if (scrollY > 0 && cardItems.length > 0) {
      scrollRestoredRef.current = true;
      window.scrollTo({ top: scrollY, left: 0, behavior: 'instant' });
      dispatch(setScrollY(0));
    }
  }, [scrollY, cardItems.length, dispatch]);

  const reloadAuthFeed = useCallback(() => {
    activeLoadRef.current?.abort();
    activeLoadRef.current = dispatch(loadFeedPage({ reset: true }));
  }, [dispatch]);

  const syncFilteredAuthFeed = useCallback(() => {
    activeLoadRef.current?.abort();
    activeLoadRef.current = dispatch(
      loadFeedPage({ reset: true, backgroundFilterSync: true }),
    );
  }, [dispatch]);

  // Reload feed & notify when interests recalculation transitions active -> terminal
  useEffect(() => {
    const wasRecalculating = prevIsInterestsRecalculatingRef.current;
    prevIsInterestsRecalculatingRef.current = isInterestsRecalculating;

    if (isGuest || !authSession || !wasRecalculating || isInterestsRecalculating) {
      return;
    }

    reloadAuthFeed();

    const recalcStatus = interestsRecalculation?.status;
    if (recalcStatus === 'completed') {
      dispatch(
        showToast({
          message: 'Лента обновлена под новые интересы',
          tone: 'success',
        }),
      );
    } else if (recalcStatus === 'completed_with_warnings') {
      dispatch(
        showToast({
          message:
            interestsRecalculation?.message ??
            'Лента обновлена частично — часть публикаций не удалось переоценить',
          tone: 'info',
        }),
      );
    } else if (recalcStatus === 'failed') {
      dispatch(
        showToast({
          message:
            interestsRecalculation?.message ??
            'Не удалось пересчитать релевантность — попробуйте позже',
          tone: 'error',
        }),
      );
    } else if (recalcStatus === 'rate_limited') {
      dispatch(
        showToast({
          message:
            interestsRecalculation?.message ??
            'Пересчёт временно ограничен — попробуйте чуть позже',
          tone: 'info',
        }),
      );
    }
  }, [
    isGuest,
    authSession,
    isInterestsRecalculating,
    interestsRecalculation,
    reloadAuthFeed,
    dispatch,
  ]);

  const isAnyRunActive = isInitialRunActive || isManualRunActive;
  const isSearchActive = query.trim().length > 0;
  const hasActiveFilters = activeFiltersCount > 0;
  const isSearchOrFiltered = isSearchActive || hasActiveFilters;

  useEffect(() => {
    itemsLengthRef.current = cardItems.length;
  }, [cardItems.length]);

  useEffect(() => {
    isSearchOrFilteredRef.current = isSearchOrFiltered;
  }, [isSearchOrFiltered]);

  useEffect(() => {
    reloadAuthFeedRef.current = reloadAuthFeed;
  }, [reloadAuthFeed]);

  useEffect(() => {
    canUseManualRunRef.current = canUseManualRun;
  }, [canUseManualRun]);

  useEffect(() => {
    startManualRunStatusFetchRef.current = startManualRunStatusFetch;
  }, [startManualRunStatusFetch]);

  // SSE incremental feed stream while onboarding or manual run is active
  useEffect(() => {
    if (isGuest || !authSession || !isAnyRunActive) {
      dispatch(setStreamStatus('idle'));
      return;
    }

    let disposed = false;
    let terminalReceived = false;
    let reconnectAttempt = 0;
    let reconnectTimerId: number | null = null;
    let filterRefreshTimerId: number | null = null;
    let closeStream: (() => void) | null = null;

    const clearTimers = () => {
      if (reconnectTimerId !== null) {
        window.clearTimeout(reconnectTimerId);
        reconnectTimerId = null;
      }
      if (filterRefreshTimerId !== null) {
        window.clearTimeout(filterRefreshTimerId);
        filterRefreshTimerId = null;
      }
    };

    const openStream = () => {
      if (disposed || terminalReceived) {
        return;
      }
      closeStream?.();
      closeStream = null;

      if (typeof EventSource === 'undefined') {
        dispatch(setStreamStatus('fallback_polling'));
        return;
      }

      if (reconnectAttempt === 0) {
        dispatch(setStreamStatus('connecting'));
      }
      closeStream = subscribeFeedStream({
        onOpen: () => {
          if (disposed || terminalReceived) {
            return;
          }
          reconnectAttempt = 0;
          dispatch(setStreamStatus('connected'));
        },
        onCardReady: (event) => {
          if (disposed || terminalReceived) {
            return;
          }
          if (isSearchOrFilteredRef.current) {
            if (filterRefreshTimerId !== null) {
              window.clearTimeout(filterRefreshTimerId);
            }
            filterRefreshTimerId = window.setTimeout(() => {
              filterRefreshTimerId = null;
              if (!disposed) {
                reloadAuthFeedRef.current();
              }
            }, STREAM_FILTER_REFRESH_DEBOUNCE_MS);
            return;
          }

          if (
            itemsLengthRef.current === 0 ||
            window.scrollY <= AUTO_INSERT_SCROLL_THRESHOLD_PX
          ) {
            itemsLengthRef.current += 1;
            dispatch(mergeCardReady(event.card));
          } else {
            dispatch(queuePendingCard(event.card));
          }
        },
        onRunStatus: (event) => {
          if (disposed || terminalReceived) {
            return;
          }
          if (event.is_active) {
            if (event.run_kind === 'onboarding') {
              dispatch(
                applyInitialRunStreamProgress({
                  generation: event.generation,
                  status: event.status,
                  sources_total: event.sources_total,
                  sources_processed: event.sources_processed,
                  sources_failed: event.sources_failed,
                  items_collected: event.items_collected,
                  items_analyzed: event.items_analyzed,
                  items_reused: event.items_reused,
                }),
              );
            } else if (
              event.status === 'queued' ||
              event.status === 'running'
            ) {
              dispatch(
                applyManualRunStreamProgress({
                  run_id: event.run_id,
                  status: event.status,
                  sources_total: event.sources_total,
                  sources_processed: event.sources_processed,
                  sources_failed: event.sources_failed,
                  items_collected: event.items_collected,
                  items_analyzed: event.items_analyzed,
                  items_reused: event.items_reused,
                }),
              );
            }
            return;
          }
          terminalReceived = true;
          clearTimers();
          closeStream?.();
          closeStream = null;
          dispatch(setStreamStatus('idle'));

          if (event.run_kind === 'onboarding') {
            sseReloadedInitialRunGenRef.current = event.generation;
            initialRunLoadRef.current?.abort();
            initialRunLoadRef.current = dispatch(fetchInitialRunStatusThunk());
          } else if (canUseManualRunRef.current) {
            sseReloadedManualRunIdRef.current = event.run_id;
            startManualRunStatusFetchRef.current(true);
          }
          reloadAuthFeedRef.current();
        },
        onError: () => {
          if (disposed || terminalReceived) {
            return;
          }
          closeStream?.();
          closeStream = null;
          dispatch(setStreamStatus('fallback_polling'));

          if (reconnectAttempt < STREAM_RECONNECT_DELAYS_MS.length) {
            const delayMs = STREAM_RECONNECT_DELAYS_MS[reconnectAttempt];
            reconnectAttempt += 1;
            if (reconnectTimerId !== null) {
              window.clearTimeout(reconnectTimerId);
            }
            reconnectTimerId = window.setTimeout(() => {
              reconnectTimerId = null;
              openStream();
            }, delayMs);
          }
        },
      });
    };

    openStream();

    return () => {
      disposed = true;
      clearTimers();
      closeStream?.();
      closeStream = null;
      dispatch(setStreamStatus('idle'));
    };
  }, [isGuest, authSession, isAnyRunActive, dispatch]);

  // Visibility-aware 3s feed polling fallback when SSE disconnects during active run
  useEffect(() => {
    if (
      isGuest ||
      !authSession ||
      !isAnyRunActive ||
      streamStatus !== 'fallback_polling'
    ) {
      return;
    }

    const pollFeed = () => {
      if (document.visibilityState === 'hidden') {
        return;
      }
      reloadAuthFeedRef.current();
    };

    const intervalId = window.setInterval(
      pollFeed,
      STREAM_FALLBACK_POLL_INTERVAL_MS,
    );

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        pollFeed();
      }
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [isGuest, authSession, isAnyRunActive, streamStatus]);

  const handleFlushPendingNewItems = () => {
    dispatch(flushPendingNewItems());
    const prefersReducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.scrollTo({
      top: 0,
      behavior: prefersReducedMotion ? 'auto' : 'smooth',
    });
  };

  // Refresh feed preserving active search/filters when initial run finishes
  useEffect(() => {
    const wasActive = prevIsInitialRunActiveRef.current;
    prevIsInitialRunActiveRef.current = isInitialRunActive;

    if (isGuest || !authSession) {
      return;
    }

    if (wasActive && !isInitialRunActive) {
      if (canUseManualRun) {
        startManualRunStatusFetch(true);
      }
      const alreadyReloadedViaSse =
        initialRun !== null &&
        sseReloadedInitialRunGenRef.current === initialRun.generation;
      if (alreadyReloadedViaSse) {
        sseReloadedInitialRunGenRef.current = null;
      } else if (
        initialRun &&
        (initialRun.status === 'completed' ||
          initialRun.status === 'completed_with_warnings' ||
          initialRun.status === 'failed')
      ) {
        reloadAuthFeed();
      }
    }
  }, [
    isGuest,
    canUseManualRun,
    authSession,
    isInitialRunActive,
    initialRun,
    reloadAuthFeed,
    startManualRunStatusFetch,
  ]);

  // Refresh feed on manual run active -> terminal transition preserving search/filters
  useEffect(() => {
    const wasActive = prevIsManualRunActiveRef.current;
    prevIsManualRunActiveRef.current = isManualRunActive;

    if (!canUseManualRun || !manualLastRun) {
      return;
    }

    if (wasActive && !isManualRunActive) {
      const alreadyReloadedViaSse =
        sseReloadedManualRunIdRef.current === manualLastRun.id;
      if (alreadyReloadedViaSse) {
        sseReloadedManualRunIdRef.current = null;
      } else if (
        manualLastRun.status === 'completed_with_warnings' ||
        (manualLastRun.status === 'completed' && manualLastRun.has_updates)
      ) {
        reloadAuthFeed();
      }
    }
  }, [canUseManualRun, isManualRunActive, manualLastRun, reloadAuthFeed]);

  // Surface each terminal manual run once per user (per-user localStorage marker)
  useEffect(() => {
    if (!canUseManualRun || !authSession || !manualLastRun || manualLastRun.is_active) {
      return;
    }

    const isTerminal =
      manualLastRun.status === 'completed' ||
      manualLastRun.status === 'completed_with_warnings' ||
      manualLastRun.status === 'failed';
    if (!isTerminal) {
      return;
    }

    const lastSeen = manualRunLastSeenMap[String(authSession.userId)] ?? 0;
    if (
      manualLastRun.id > lastSeen &&
      surfacedManualRunIdRef.current !== manualLastRun.id
    ) {
      surfacedManualRunIdRef.current = manualLastRun.id;
      setVisibleTerminalManualRunId(manualLastRun.id);
      dispatch(
        markManualRunSeen({
          userId: authSession.userId,
          runId: manualLastRun.id,
        }),
      );
    }
  }, [canUseManualRun, authSession, manualLastRun, manualRunLastSeenMap, dispatch]);

  const handleTriggerManualRun = () => {
    if (!canUseManualRun) {
      setRegisterPromptOpen(true);
      return;
    }
    setVisibleTerminalManualRunId(null);
    setShowManualRunTriggerErrorBanner(false);
    dispatch(clearManualRunError());
    void dispatch(triggerManualRunThunk()).then((action) => {
      if (
        !isMountedRef.current ||
        !triggerManualRunThunk.rejected.match(action) ||
        action.meta.aborted
      ) {
        return;
      }
      const payload = action.payload;
      if (payload?.status === 403 && authSession?.isGuest) {
        dispatch(clearManualRunError());
        setRegisterPromptOpen(true);
        return;
      }
      if (
        payload?.blockReason === 'active_run' &&
        payload.activeRunSource === 'manual'
      ) {
        startManualRunStatusFetch(true);
        return;
      }
      if (!payload?.blockReason) {
        setShowManualRunTriggerErrorBanner(true);
      }
    });
  };

  const handleDismissManualRunBanner = () => {
    setVisibleTerminalManualRunId(null);
  };

  const handleDismissManualRunError = () => {
    setShowManualRunTriggerErrorBanner(false);
    dispatch(clearManualRunError());
  };

  const handleRetryInitialRun = () => {
    dispatch(clearOnboardingError());
    void dispatch(retryInitialRunThunk());
  };

  const handleDismissInitialRunBanner = () => {
    if (initialRunDismissKey) {
      dispatch(dismissInitialRunBanner(initialRunDismissKey));
    }
  };

  const applyQuery = useCallback(
    (nextQuery: string) => {
      const normalized = nextQuery.trim();
      dispatch(setFeedQuery(normalized));
      if (!isGuest) {
        syncFilteredAuthFeed();
      }
    },
    [dispatch, isGuest, syncFilteredAuthFeed],
  );

  // Debounced live search
  useEffect(() => {
    if (searchInput.trim() === query.trim()) {
      return;
    }
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
    }
    debounceTimerRef.current = window.setTimeout(() => {
      debounceTimerRef.current = null;
      applyQuery(searchInput);
    }, SEARCH_DEBOUNCE_MS);
    return () => {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
    };
  }, [searchInput, query, applyQuery]);

  // Infinite scroll for authenticated feed
  useEffect(() => {
    if (isGuest) {
      return;
    }
    const node = sentinelRef.current;
    if (!node || !hasMore || status !== 'succeeded') {
      return;
    }
    if (typeof IntersectionObserver === 'undefined') {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          activeLoadRef.current = dispatch(loadFeedPage());
        }
      },
      { rootMargin: '200px' },
    );

    observer.observe(node);
    return () => observer.disconnect();
  }, [isGuest, hasMore, status, dispatch]);

  const handleOpenFilters = () => {
    if (!isGuest && authSources.length === 0) {
      sourcesLoadRef.current?.abort();
      sourcesLoadRef.current = dispatch(loadSourcesThunk());
    }
    setFilterOpen(true);
  };

  const handleApplyFilters = (filters: {
    sourceTypes: SupportedPlatform[];
    sourceIds: number[];
  }) => {
    dispatch(setFeedFilters(filters));
    if (!isGuest) {
      syncFilteredAuthFeed();
    }
  };

  const handleResetFilters = () => {
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    dispatch(setFeedFilters({ sourceTypes: [], sourceIds: [] }));
    if (!isGuest) {
      syncFilteredAuthFeed();
    }
  };

  const handleResetAll = () => {
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    setSearchInput('');
    dispatch(resetFeedFilters());
    if (!isGuest) {
      syncFilteredAuthFeed();
    }
  };

  const handleClearSearch = () => {
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    setSearchInput('');
    if (query) {
      applyQuery('');
    }
  };

  const handleRemovePlatform = (platform: SupportedPlatform) => {
    const next = selectedPlatforms.filter((item) => item !== platform);
    dispatch(setFeedFilters({ sourceTypes: next }));
    if (!isGuest) {
      syncFilteredAuthFeed();
    }
  };

  const handleRemoveSource = (sourceId: number) => {
    const next = sourceIds.filter((id) => id !== sourceId);
    dispatch(setFeedFilters({ sourceIds: next }));
    if (!isGuest) {
      syncFilteredAuthFeed();
    }
  };

  const handleSearchSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    if (searchInput.trim() !== query.trim()) {
      applyQuery(searchInput);
    }
  };

  const handleOpenItem = (itemId: number) => {
    dispatch(setScrollY(window.scrollY));
    navigate(`/item/${itemId}`, { state: { from: '/feed' } });
  };

  const handleReact = (
    targetType: TargetType,
    targetId: number,
    targetKey: string,
    currentReaction: FeedbackType | undefined,
    nextReaction: FeedbackType,
  ) => {
    const resolvedReaction =
      currentReaction === nextReaction ? undefined : nextReaction;

    if (isGuest) {
      setGuestReaction(targetType, targetId, resolvedReaction, true);
      dispatch(setReactionKey({ key: targetKey, reaction: resolvedReaction }));
      if (resolvedReaction === 'not_interested') {
        dispatch(hideItem(targetKey));
      } else {
        dispatch(restoreHiddenItem(targetKey));
      }
      return;
    }

    if (resolvedReaction === 'not_interested') {
      dispatch(hideItem(targetKey));
    } else {
      dispatch(restoreHiddenItem(targetKey));
    }

    void dispatch(
      toggleReaction({
        targetType,
        targetId,
        reaction: nextReaction,
      }),
    ).then((action) => {
      if (toggleReaction.rejected.match(action)) {
        if (resolvedReaction === 'not_interested') {
          dispatch(restoreHiddenItem(targetKey));
        }
      }
    });
  };

  const handleUndoHide = (
    targetType: TargetType,
    targetId: number,
    targetKey: string,
  ) => {
    if (isGuest) {
      setGuestReaction(targetType, targetId, undefined, true);
      dispatch(setReactionKey({ key: targetKey, reaction: undefined }));
      dispatch(restoreHiddenItem(targetKey));
      return;
    }

    dispatch(restoreHiddenItem(targetKey));
    void dispatch(
      toggleReaction({
        targetType,
        targetId,
        reaction: 'not_interested',
      }),
    );
  };

  const displayedItems = useMemo(() => {
    if (!isGuest) {
      return cardItems;
    }
    const matchingIds = new Set(
      filterGuestFeedItems(
        cardItems.map((entry) => entry.item),
        query,
        sourceTypes,
        sourceIds,
      ).map((item) => item.id),
    );
    return cardItems.filter((entry) => matchingIds.has(entry.item.id));
  }, [isGuest, cardItems, query, sourceTypes, sourceIds]);

  const visibleTotal = isGuest ? displayedItems.length : total;
  const showInterestsRecalcState =
    !isGuest && Boolean(authSession) && isInterestsRecalculating;
  const hasAuthInitialRun = !isGuest && Boolean(authSession) && initialRun !== null;
  const showInitialRunActiveBanner = hasAuthInitialRun && isInitialRunActive;
  const showInitialRunTerminalBanner =
    hasAuthInitialRun &&
    !isInitialRunActive &&
    !isInitialRunBannerDismissed &&
    (initialRun.status === 'completed' ||
      initialRun.status === 'completed_with_warnings' ||
      initialRun.status === 'failed');
  const showInitialRunSkeleton =
    showInitialRunActiveBanner &&
    displayedItems.length === 0 &&
    !isSearchOrFiltered;
  const showManualRunBanners = canUseManualRun;
  const showManualRunActiveBanner =
    showManualRunBanners && isManualRunActive && !showInitialRunActiveBanner;
  const showManualRunNoSourcesBanner =
    showManualRunBanners &&
    !showInitialRunActiveBanner &&
    !isManualRunActive &&
    validManualRunStatus?.block_reason === 'no_active_sources';
  const showManualRunTerminalBanner =
    showManualRunBanners &&
    !showInitialRunActiveBanner &&
    !isManualRunActive &&
    !showManualRunNoSourcesBanner &&
    manualLastRun !== null &&
    visibleTerminalManualRunId === manualLastRun.id;
  const showManualRunSkeleton =
    showManualRunActiveBanner &&
    displayedItems.length === 0 &&
    !isSearchOrFiltered;
  const isCompletedEmptyFeed =
    hasAuthInitialRun &&
    initialRun.status === 'completed' &&
    status === 'succeeded' &&
    displayedItems.length === 0 &&
    !isSearchOrFiltered;

  const isManualRunBlocked =
    isInitialRunActive ||
    (validManualRunStatus !== null && !validManualRunStatus.can_run);
  const isManualRunButtonDisabled = canUseManualRun
    ? manualRunTriggering || isManualRunActive || isManualRunBlocked
    : false;

  const manualRunStatusCaption = (() => {
    if (!canUseManualRun || manualRunTriggering) {
      return null;
    }
    if (
      isInitialRunActive ||
      (validManualRunStatus?.block_reason === 'active_run' &&
        validManualRunStatus.active_run_source === 'onboarding')
    ) {
      return 'Идёт первичная синхронизация';
    }
    if (isManualRunActive) {
      return null;
    }
    if (!validManualRunStatus) {
      return null;
    }
    switch (validManualRunStatus.block_reason) {
      case 'no_active_sources':
        return 'Нет активных источников';
      case 'cooldown': {
        const timeText = formatLocalTimeHHMM(validManualRunStatus.cooldown_until);
        return timeText
          ? `Доступно в ${timeText}`
          : 'Доступно позже';
      }
      case 'daily_limit': {
        const timeText = formatLocalTimeHHMM(
          validManualRunStatus.daily_quota_resets_at,
        );
        return timeText
          ? `Лимит на сегодня исчерпан (до ${timeText})`
          : 'Лимит на сегодня исчерпан';
      }
      case 'active_run':
        return 'Обновление уже выполняется';
      case null:
        if (isGuestUnrestricted) {
          return 'Ограничения на обновление выключены для демонстрации';
        }
        return `Осталось ${validManualRunStatus.daily_runs_remaining} из ${validManualRunStatus.daily_runs_limit} на сегодня`;
    }
  })();

  const renderManualRunBanner = () => {
    if (!showManualRunBanners) {
      return null;
    }
    if (showManualRunActiveBanner && manualLastRun) {
      return (
        <InfoBanner
          tone="primary"
          icon={<Loader2 className="size-[18px] animate-spin" strokeWidth={1.9} />}
          title="Обновление ленты"
          description={manualLastRun.message}
        />
      );
    }

    if (showManualRunNoSourcesBanner) {
      return (
        <InfoBanner
          tone="info"
          title="Нет активных источников"
          description="Добавьте или включите хотя бы один источник, чтобы обновить ленту."
          action={
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 px-4"
              onClick={() => navigate('/sources')}
            >
              Мои источники
            </Button>
          }
        />
      );
    }

    if (showManualRunTriggerErrorBanner && manualRunError) {
      return (
        <InfoBanner
          tone="danger"
          title="Не удалось обновить ленту"
          description={manualRunError}
          action={
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 border-border-danger bg-surface-elevated px-4 text-status-danger hover:bg-surface-danger"
              onClick={handleDismissManualRunError}
            >
              Скрыть
            </Button>
          }
        />
      );
    }

    if (!showManualRunTerminalBanner || !manualLastRun) {
      return null;
    }

    if (manualLastRun.status === 'completed' && manualLastRun.has_updates) {
      return (
        <InfoBanner
          tone="success"
          title="Лента обновлена"
          description={manualLastRun.message}
          action={
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 border-border-success bg-surface-elevated px-4 text-status-success hover:bg-surface-success"
              onClick={handleDismissManualRunBanner}
            >
              Скрыть
            </Button>
          }
        />
      );
    }

    if (manualLastRun.status === 'completed') {
      return (
        <InfoBanner
          tone="info"
          title="Новых публикаций нет"
          description={manualLastRun.message}
          action={
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 px-4"
              onClick={handleDismissManualRunBanner}
            >
              Скрыть
            </Button>
          }
        />
      );
    }

    if (manualLastRun.status === 'completed_with_warnings') {
      return (
        <InfoBanner
          tone="warning"
          title="Лента обновлена частично"
          description={manualLastRun.message}
          action={
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 border-border-warning bg-surface-elevated px-4 text-status-warning hover:bg-surface-warning"
              onClick={handleDismissManualRunBanner}
            >
              Скрыть
            </Button>
          }
        />
      );
    }

    if (manualLastRun.status === 'failed') {
      return (
        <InfoBanner
          tone="danger"
          title="Не удалось обновить ленту"
          description={manualLastRun.message}
          action={
            <div className="flex flex-wrap gap-2">
              {validManualRunStatus?.can_run && (
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  className="min-h-11 min-w-11 px-4"
                  disabled={manualRunTriggering}
                  onClick={handleTriggerManualRun}
                >
                  {manualRunTriggering ? 'Запускаем…' : 'Повторить'}
                </Button>
              )}
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="min-h-11 min-w-11 border-border-danger bg-surface-elevated px-4 text-status-danger hover:bg-surface-danger"
                onClick={handleDismissManualRunBanner}
              >
                Скрыть
              </Button>
            </div>
          }
        />
      );
    }

    return null;
  };

  const renderInitialRunBanner = () => {
    if (!initialRun || (!showInitialRunActiveBanner && !showInitialRunTerminalBanner)) {
      return null;
    }

    const descriptionText =
      initialRun.message && initialRun.message.trim().length > 0
        ? initialRun.message
        : getInitialRunFallbackMessage(initialRun);

    if (showInitialRunActiveBanner) {
      return (
        <InfoBanner
          tone="primary"
          icon={<Loader2 className="size-[18px] animate-spin" strokeWidth={1.9} />}
          title="Первичная синхронизация"
          description={descriptionText}
        />
      );
    }

    if (initialRun.status === 'completed') {
      return (
        <InfoBanner
          tone="success"
          title="Первичная синхронизация завершена"
          description={descriptionText}
          action={
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 border-border-success bg-surface-elevated px-4 text-status-success hover:bg-surface-success"
              onClick={handleDismissInitialRunBanner}
            >
              Скрыть
            </Button>
          }
        />
      );
    }

    if (initialRun.status === 'completed_with_warnings') {
      return (
        <InfoBanner
          tone="warning"
          title="Часть данных обновить не удалось"
          description={descriptionText}
          action={
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 border-border-warning bg-surface-elevated px-4 text-status-warning hover:bg-surface-warning"
              onClick={handleDismissInitialRunBanner}
            >
              Скрыть
            </Button>
          }
        />
      );
    }

    return (
      <InfoBanner
        tone="danger"
        title="Не удалось завершить первичную синхронизацию"
        description={
          <div className="flex flex-col gap-1">
            <span>{descriptionText}</span>
            {onboardingError && (
              <span className="text-caption">{onboardingError}</span>
            )}
          </div>
        }
        action={
          <div className="flex flex-wrap gap-2">
            {initialRun.can_retry && (
              <Button
                type="button"
                variant="destructive"
                size="sm"
                className="min-h-11 min-w-11 px-4"
                disabled={onboardingRetrying}
                onClick={handleRetryInitialRun}
              >
                {onboardingRetrying ? 'Запускаем…' : 'Повторить'}
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 border-border-danger bg-surface-elevated px-4 text-status-danger hover:bg-surface-danger"
              onClick={handleDismissInitialRunBanner}
            >
              Скрыть
            </Button>
          </div>
        }
      />
    );
  };

  return (
    <MobileShell>
      <TopBar
        variant="main"
        title={isSearchActive ? 'Поиск' : 'Лента'}
        rightSlot={
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="relative size-11 rounded-input border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle"
            onClick={handleOpenFilters}
            aria-label={
              activeFiltersCount > 0
                ? `Фильтры, активно: ${activeFiltersCount}`
                : 'Фильтры'
            }
          >
            <Filter className="size-5" strokeWidth={1.8} />
            {activeFiltersCount > 0 && (
              <span
                className="absolute -top-1 -right-1 inline-flex min-w-5 items-center justify-center rounded-full bg-action-primary px-1 text-micro font-semibold text-text-on-action"
                aria-hidden="true"
              >
                {activeFiltersCount}
              </span>
            )}
          </Button>
        }
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <form onSubmit={handleSearchSubmit} role="search">
          <SearchBar
            value={searchInput}
            onChange={setSearchInput}
            onClear={handleClearSearch}
            placeholder="Поиск по новостям и источникам"
            ariaLabel="Поиск по новостям и источникам"
          />
        </form>

        <div className="flex flex-nowrap items-center justify-between gap-2 min-w-0">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="min-h-11 min-w-11 shrink-0 whitespace-nowrap gap-2 px-3.5"
            disabled={isManualRunButtonDisabled}
            onClick={handleTriggerManualRun}
          >
            {canUseManualRun && (isManualRunActive || manualRunTriggering) ? (
              <Loader2
                className="size-4 animate-spin"
                strokeWidth={1.9}
                aria-hidden="true"
              />
            ) : (
              <RefreshCw
                className="size-4"
                strokeWidth={1.9}
                aria-hidden="true"
              />
            )}
            <span>
              {canUseManualRun && (isManualRunActive || manualRunTriggering)
                ? 'Обновляем ленту…'
                : 'Обновить ленту'}
            </span>
          </Button>
          {manualRunStatusCaption && (
            <span className="min-w-0 flex-1 text-right text-caption leading-tight text-text-muted">
              {manualRunStatusCaption}
            </span>
          )}
        </div>

        {hasActiveFilters && (
          <section
            aria-label="Активные фильтры"
            className="flex flex-col gap-2"
          >
            <div className="flex flex-wrap items-center gap-2">
              {selectedPlatforms.map((platform) => (
                <button
                  key={platform}
                  type="button"
                  onClick={() => handleRemovePlatform(platform)}
                  aria-label={`Убрать фильтр ${PLATFORM_LABELS[platform]}`}
                  className="inline-flex min-h-11 items-center gap-1.5 rounded-full border border-action-primary-border bg-action-primary-soft px-3.5 py-1 text-caption-medium text-action-primary transition-colors hover:bg-action-primary/10 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                >
                  <span>{PLATFORM_LABELS[platform]}</span>
                  <X className="size-3.5" strokeWidth={2} aria-hidden="true" />
                </button>
              ))}
              {sourceIds.map((id) => {
                const label = sourcesById.get(id)?.name ?? `Источник #${id}`;
                return (
                  <button
                    key={`src-${id}`}
                    type="button"
                    onClick={() => handleRemoveSource(id)}
                    aria-label={`Убрать фильтр ${label}`}
                    className="inline-flex min-h-11 items-center gap-1.5 rounded-full border border-border-default bg-surface-subtle px-3.5 py-1 text-caption-medium text-text-primary transition-colors hover:bg-surface-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                  >
                    <span className="max-w-[160px] truncate">{label}</span>
                    <X className="size-3.5" strokeWidth={2} aria-hidden="true" />
                  </button>
                );
              })}
              <button
                type="button"
                onClick={handleResetAll}
                className="inline-flex min-h-11 min-w-11 items-center justify-center px-2 text-caption-semibold text-action-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
              >
                Сбросить всё
              </button>
            </div>
          </section>
        )}

        {isSearchOrFiltered &&
          status === 'succeeded' &&
          displayedItems.length > 0 && (
            <p
              className="m-0 text-ui text-text-muted"
              role="status"
              aria-live="polite"
            >
              {formatFoundPublications(visibleTotal)}
            </p>
          )}

        {offlineCached && (
          <InfoBanner
            tone="warning"
            icon={<WifiOff className="size-[18px]" strokeWidth={1.9} />}
            description="Нет связи с сервером. Показаны сохранённые на устройстве новости."
          />
        )}

        {isGuest && (
          <InfoBanner
            tone="primary"
            title="Демо-режим"
            description="Показаны примеры публикаций. Добавьте свои источники, чтобы собрать живую ленту."
            action={
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  size="sm"
                  className="min-h-11 bg-action-primary px-4 text-text-on-action hover:bg-action-primary-pressed"
                  onClick={() => {
                    navigate('/onboarding/sources');
                  }}
                >
                  Настроить источники
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="min-h-11 border-border-default bg-surface-elevated px-4 text-text-primary hover:bg-surface-subtle"
                  onClick={() => navigate('/register')}
                >
                  Создать аккаунт
                </Button>
              </div>
            }
          />
        )}

        {renderInitialRunBanner()}

        {renderManualRunBanner()}

        {showInterestsRecalcState && (
          <InfoBanner
            tone="primary"
            icon={<Loader2 className="size-[18px] animate-spin" strokeWidth={1.9} />}
            title="Подстраиваем ленту под новые интересы…"
            description={
              interestsRecalculation?.total_units &&
              interestsRecalculation.total_units > 0
                ? `Пересчитано ${interestsRecalculation.processed_units} из ${interestsRecalculation.total_units} материалов.`
                : undefined
            }
          />
        )}

        {!isGuest &&
          !showInterestsRecalcState &&
          !isSearchOrFiltered &&
          pendingNewCount > 0 && (
          <div className="sticky top-2 z-20 flex justify-center">
            <Button
              type="button"
              size="sm"
              className="min-h-11 min-w-11 max-w-full rounded-full bg-action-primary px-4 text-ui-medium text-text-on-action shadow-card hover:bg-action-primary-pressed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
              onClick={handleFlushPendingNewItems}
              aria-live="polite"
            >
              <ArrowUp
                className="size-4 shrink-0"
                strokeWidth={2}
                aria-hidden="true"
              />
              <span className="truncate">{`Показать новые (${pendingNewCount})`}</span>
            </Button>
          </div>
        )}

        {(showInterestsRecalcState ||
          ((status === 'loading' ||
            isBackgroundSyncing ||
            showInitialRunSkeleton ||
            showManualRunSkeleton) &&
            displayedItems.length === 0)) && <FeedSkeleton count={4} />}

        {!showInterestsRecalcState &&
          status === 'failed' &&
          displayedItems.length === 0 && (
          <EmptyState
            variant="error"
            title="Не удалось загрузить ленту"
            description={
              error ?? 'Ошибка на сервере. Проверьте подключение и попробуйте снова.'
            }
            actionLabel="Повторить"
            onAction={reloadAuthFeed}
          />
        )}

        {!showInterestsRecalcState &&
          displayedItems.map(({ item, targetRef, bookmarked, reaction, hidden }) => (
          <FeedCard
            key={item.id}
            item={item}
            bookmarked={bookmarked}
            reaction={reaction}
            hidden={hidden}
            onOpen={handleOpenItem}
            onToggleBookmark={() =>
              void bookmarkFlow.handleToggleBookmark(
                targetRef.targetType,
                targetRef.targetId,
                bookmarked,
              )
            }
            onReact={(nextReaction) =>
              handleReact(
                targetRef.targetType,
                targetRef.targetId,
                targetRef.targetKey,
                reaction,
                nextReaction,
              )
            }
            onUndoHide={() =>
              handleUndoHide(
                targetRef.targetType,
                targetRef.targetId,
                targetRef.targetKey,
              )
            }
          />
        ))}

        {!showInterestsRecalcState && status === 'loadingMore' && (
          <div
            className="py-2 text-center text-ui text-text-muted"
            role="status"
          >
            Загружаем ещё…
          </div>
        )}

        {!showInterestsRecalcState &&
          !isGuest &&
          hasMore &&
          status === 'succeeded' && (
          <div ref={sentinelRef} className="h-px w-full" aria-hidden="true" />
        )}

        {!showInterestsRecalcState &&
          !isBackgroundSyncing &&
          status === 'succeeded' &&
          displayedItems.length === 0 &&
          isSearchOrFiltered && (
            <EmptyState
              variant="search"
              title="Ничего не найдено"
              description={
                isSearchActive
                  ? 'По вашему запросу публикаций не нашлось. Попробуйте другое слово или сбросьте поиск.'
                  : 'По выбранным фильтрам публикаций пока нет.'
              }
              actionLabel={
                isSearchActive && !hasActiveFilters
                  ? 'Сбросить поиск'
                  : 'Сбросить всё'
              }
              onAction={
                isSearchActive && !hasActiveFilters
                  ? handleClearSearch
                  : handleResetAll
              }
            />
          )}

        {!showInterestsRecalcState &&
          !isBackgroundSyncing &&
          status === 'succeeded' &&
          displayedItems.length === 0 &&
          !isSearchOrFiltered &&
          !showInitialRunActiveBanner &&
          !showManualRunActiveBanner && (
            <EmptyState
              variant="empty"
              title={isCompletedEmptyFeed ? 'Свежих публикаций пока нет' : undefined}
              description={
                isCompletedEmptyFeed
                  ? 'Мы проверили подключённые источники, но подходящих материалов пока не нашлось. Добавьте ещё источники или загляните позже.'
                  : undefined
              }
              actionLabel="Добавить источник"
              onAction={() => navigate('/sources')}
            />
          )}

        {!showInterestsRecalcState &&
          !isBackgroundSyncing &&
          status === 'succeeded' &&
          displayedItems.length > 0 &&
          (!hasMore || isGuest) &&
          !isSearchOrFiltered && (
            <EmptyState
              variant="end"
              actionLabel="Открыть дайджест"
              onAction={() => navigate('/digests')}
            />
          )}
      </main>

      <FilterSheet
        open={filterOpen}
        onClose={() => setFilterOpen(false)}
        selectedPlatforms={selectedPlatforms}
        selectedSourceIds={sourceIds}
        sources={filterSources}
        onApply={handleApplyFilters}
        onReset={handleResetFilters}
      />

      <FolderPickerSheet
        open={bookmarkFlow.pickerOpen}
        onClose={bookmarkFlow.closePicker}
        folders={bookmarkFlow.folders}
        selectedFolderId={bookmarkFlow.selectedFolderId}
        title={bookmarkFlow.isEditMode ? 'В избранном' : 'Выбор папки'}
        subtitle={
          bookmarkFlow.isEditMode
            ? 'Выберите папку или уберите материал из избранного'
            : 'Выберите папку для сохранения материала'
        }
        saving={bookmarkFlow.savingFolder}
        removing={bookmarkFlow.removingBookmark}
        loadingSelection={bookmarkFlow.loadingSelection}
        onSelect={(folderId, folderName) =>
          bookmarkFlow.handleSelectFolder(folderId, folderName)
        }
        onCreateFolder={bookmarkFlow.handleCreateFolder}
        onRemove={
          bookmarkFlow.isEditMode
            ? () => void bookmarkFlow.handleRemoveBookmark()
            : undefined
        }
      />

      <GuestRegisterPromptDialog
        open={registerPromptOpen}
        onClose={() => setRegisterPromptOpen(false)}
        onRegister={() => {
          setRegisterPromptOpen(false);
          navigate('/register');
        }}
        description={
          isLiveGuest
            ? 'Ручное обновление ленты доступно после регистрации. Ваши источники, интересы и избранное сохранятся.'
            : 'Зарегистрируйтесь, чтобы подключать свои источники и обновлять ленту в любой момент.'
        }
      />

      <BottomTabBar />
    </MobileShell>
  );
}
