import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, isAbortError } from '@/api/client';
import {
  fetchSourceCatalog,
  importTelegramFolder,
  searchSourceDiscovery,
} from '@/api/sourceDiscoveryApi';
import {
  cancelTelegramImport,
  deleteImportSession,
  fetchImportSession,
  fetchSourceImportCapabilities,
  startOAuthImport,
  startTelegramImport,
  verifyTelegramImportCode,
  verifyTelegramImportPassword,
} from '@/api/sourceImportApi';
import {
  addGuestSourceLink,
  findGuestSourceDuplicate,
  updateGuestSourceLink,
} from '@/guest/guestSandboxHelpers';
import { updateGuestState } from '@/guest/guestStorage';
import { useAppDispatch } from '@/store';
import {
  batchSyncSourcesThunk,
  loadSourcesThunk,
} from '@/store/sourcesSlice';
import { showToast } from '@/store/uiSlice';
import type {
  AccountImportPlatform,
  ImportCandidate,
  ImportSessionResponse,
  OAuthReturnTo,
  SourceCatalogCategory,
  SourceImportCapabilities,
  SupportedPlatform,
  TelegramFolderResponse,
  TelegramImportVerifyCodeRequest,
  TelegramImportVerifyPasswordRequest,
} from '@/types/api';
import { canonicalSourceKey } from '@/utils/sourceUrl';

const GUEST_CAPABILITIES: SourceImportCapabilities = {
  youtube_oauth: false,
  reddit_oauth: false,
  telegram_mtproto: false,
};

export interface ImportSessionState {
  importSessionId: string;
  platform: SupportedPlatform;
  candidates: ImportCandidate[];
  skippedCount: number;
  truncated: boolean;
  expiresInSeconds: number;
  expiresAt: number;
}

export interface ActiveSourceRef {
  sourceId: number;
  platform: SupportedPlatform;
  canonicalUrl: string;
  externalId?: string | null;
  title: string;
}

interface DraftSelectionEntry {
  key: string;
  platform: SupportedPlatform;
  canonicalUrl: string;
  title: string;
  existingSourceId: number | null;
  candidateToken?: string;
}

function getCandidateKey(candidate: ImportCandidate): string {
  return canonicalSourceKey(candidate.platform, candidate.canonical_url);
}

function getSourceRefKey(source: ActiveSourceRef): string {
  return canonicalSourceKey(source.platform, source.canonicalUrl);
}

function isSupportedPlatform(value: string): value is SupportedPlatform {
  return (
    value === 'telegram' ||
    value === 'youtube' ||
    value === 'habr' ||
    value === 'reddit'
  );
}

function getValidImportSession(
  sessions: Partial<Record<SupportedPlatform, ImportSessionState>>,
  platform: SupportedPlatform | null,
): ImportSessionState | null {
  if (!platform) return null;
  const session = sessions[platform] ?? null;
  if (!session || session.expiresAt <= Date.now()) {
    return null;
  }
  return session;
}

export function countActiveByPlatform(
  sources: ActiveSourceRef[],
): Partial<Record<SupportedPlatform, number>> {
  const counts: Partial<Record<SupportedPlatform, number>> = {};
  for (const src of sources) {
    if (isSupportedPlatform(src.platform)) {
      counts[src.platform] = (counts[src.platform] ?? 0) + 1;
    }
  }
  return counts;
}

export interface LocalDiscoveryConfirmPayload {
  attach: Array<{
    platform: SupportedPlatform;
    canonicalUrl: string;
    title: string;
  }>;
  detach: ActiveSourceRef[];
}

export interface UsePlatformDiscoveryOptions {
  isGuest: boolean;
  isUnregisteredGuest?: boolean;
  userId?: number;
  activeSources: ActiveSourceRef[];
  maxActive: number;
  guestDetachMode?: 'remove' | 'disable';
  onLocalConfirm?: (payload: LocalDiscoveryConfirmPayload) => void;
  onGuestUpdated?: () => void;
  onSyncSuccess?: (message?: string) => void;
}

export function usePlatformDiscovery({
  isGuest,
  isUnregisteredGuest,
  userId,
  activeSources,
  maxActive,
  guestDetachMode = 'remove',
  onLocalConfirm,
  onGuestUpdated,
  onSyncSuccess,
}: UsePlatformDiscoveryOptions) {
  const dispatch = useAppDispatch();
  const isAccountImportGuest = isUnregisteredGuest ?? isGuest;

  const [openPlatform, setOpenPlatform] = useState<SupportedPlatform | null>(
    null,
  );
  const [categories, setCategories] = useState<SourceCatalogCategory[]>([]);
  const [activeCategory, setActiveCategory] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [catalogItems, setCatalogItems] = useState<ImportCandidate[]>([]);
  const [searchItems, setSearchItems] = useState<ImportCandidate[]>([]);
  const [folderResult, setFolderResult] =
    useState<TelegramFolderResponse | null>(null);
  const [folderLoading, setFolderLoading] = useState(false);
  const [folderError, setFolderError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [searchNotice, setSearchNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [draftMap, setDraftMap] = useState<Map<string, DraftSelectionEntry>>(
    () => new Map(),
  );
  const [initialActiveKeys, setInitialActiveKeys] = useState<
    Map<string, ActiveSourceRef>
  >(() => new Map());
  const [capabilities, setCapabilities] = useState<SourceImportCapabilities>(
    GUEST_CAPABILITIES,
  );
  const [importSessionsByPlatform, setImportSessionsByPlatform] = useState<
    Partial<Record<SupportedPlatform, ImportSessionState>>
  >({});
  const importSession = useMemo<ImportSessionState | null>(
    () => getValidImportSession(importSessionsByPlatform, openPlatform),
    [importSessionsByPlatform, openPlatform],
  );
  const [importSessionLoading, setImportSessionLoading] = useState(false);
  const [oauthStarting, setOauthStarting] = useState(false);

  const catalogAbortRef = useRef<AbortController | null>(null);
  const searchAbortRef = useRef<AbortController | null>(null);
  const folderAbortRef = useRef<AbortController | null>(null);
  const importSessionAbortRef = useRef<AbortController | null>(null);
  const activeSourcesRef = useRef<ActiveSourceRef[]>(activeSources);
  const userTouchedKeysRef = useRef<Set<string>>(new Set());
  const mountedRef = useRef(true);

  useEffect(() => {
    activeSourcesRef.current = activeSources;
  }, [activeSources]);

  useEffect(() => {
    if (!openPlatform || saving) {
      return;
    }

    setInitialActiveKeys((prev) => {
      if (
        prev.size === activeSources.length &&
        activeSources.every((src) => {
          const existing = prev.get(getSourceRefKey(src));
          return existing !== undefined && existing.sourceId === src.sourceId;
        })
      ) {
        return prev;
      }
      const next = new Map<string, ActiveSourceRef>();
      for (const src of activeSources) {
        next.set(getSourceRefKey(src), src);
      }
      return next;
    });

    setDraftMap((prev) => {
      let changed = false;
      const next = new Map(prev);
      for (const src of activeSources) {
        const key = getSourceRefKey(src);
        if (!next.has(key) && !userTouchedKeysRef.current.has(key)) {
          next.set(key, {
            key,
            platform: src.platform,
            canonicalUrl: src.canonicalUrl,
            title: src.title,
            existingSourceId: src.sourceId,
          });
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [activeSources, openPlatform, saving]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      catalogAbortRef.current?.abort();
      searchAbortRef.current?.abort();
      folderAbortRef.current?.abort();
      importSessionAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    importSessionAbortRef.current?.abort();
    setImportSessionsByPlatform((prev) =>
      Object.keys(prev).length === 0 ? prev : {},
    );
    setImportSessionLoading(false);
  }, [isAccountImportGuest, userId]);

  useEffect(() => {
    const controller = new AbortController();
    void fetchSourceImportCapabilities(controller.signal)
      .then((res) => {
        if (!mountedRef.current || controller.signal.aborted) return;
        setCapabilities(res);
      })
      .catch((err: unknown) => {
        if (isAbortError(err) || !mountedRef.current) return;
        setCapabilities(GUEST_CAPABILITIES);
      });

    return () => {
      controller.abort();
    };
  }, [isAccountImportGuest, userId]);

  const loadCatalog = useCallback(
    async (platform: SupportedPlatform, category?: string) => {
      catalogAbortRef.current?.abort();
      const controller = new AbortController();
      catalogAbortRef.current = controller;

      setLoading(true);
      setError(null);
      try {
        const res = await fetchSourceCatalog(
          platform,
          category,
          controller.signal,
        );
        if (!mountedRef.current || controller.signal.aborted) return;
        setCategories(res.categories);
        setCatalogItems(res.items);
      } catch (err: unknown) {
        if (isAbortError(err) || !mountedRef.current) return;
        setError(
          err instanceof ApiError
            ? err.detail
            : 'Не удалось загрузить каталог источников',
        );
      } finally {
        if (catalogAbortRef.current === controller) {
          catalogAbortRef.current = null;
        }
        if (mountedRef.current && !controller.signal.aborted) {
          setLoading(false);
        }
      }
    },
    [],
  );

  const runSearch = useCallback(
    async (platform: SupportedPlatform, query: string) => {
      const trimmed = query.trim();
      searchAbortRef.current?.abort();
      if (!trimmed) {
        setSearchItems([]);
        setSearchNotice(null);
        return;
      }

      const controller = new AbortController();
      searchAbortRef.current = controller;
      setLoading(true);
      setError(null);
      setSearchNotice(null);
      try {
        const res = await searchSourceDiscovery(
          platform,
          trimmed,
          undefined,
          controller.signal,
        );
        if (!mountedRef.current || controller.signal.aborted) return;
        setSearchItems(res.items);
        setSearchNotice(res.degraded && res.message ? res.message : null);
      } catch (err: unknown) {
        if (isAbortError(err) || !mountedRef.current) return;
        setError(
          err instanceof ApiError
            ? err.detail
            : 'Не удалось выполнить поиск источников',
        );
      } finally {
        if (searchAbortRef.current === controller) {
          searchAbortRef.current = null;
        }
        if (mountedRef.current && !controller.signal.aborted) {
          setLoading(false);
        }
      }
    },
    [],
  );

  const openPicker = useCallback(
    (platform: SupportedPlatform) => {
      catalogAbortRef.current?.abort();
      searchAbortRef.current?.abort();
      folderAbortRef.current?.abort();
      importSessionAbortRef.current?.abort();
      userTouchedKeysRef.current = new Set();
      const nextInitial = new Map<string, ActiveSourceRef>();
      const nextDraft = new Map<string, DraftSelectionEntry>();
      for (const src of activeSources) {
        const key = getSourceRefKey(src);
        nextInitial.set(key, src);
        nextDraft.set(key, {
          key,
          platform: src.platform,
          canonicalUrl: src.canonicalUrl,
          title: src.title,
          existingSourceId: src.sourceId,
        });
      }
      setInitialActiveKeys(nextInitial);
      setDraftMap(nextDraft);
      setOpenPlatform(platform);
      setCategories([]);
      setActiveCategory(null);
      setSearchQuery('');
      setCatalogItems([]);
      setSearchItems([]);
      const cachedSession = importSessionsByPlatform[platform] ?? null;
      const hasValidSession =
        cachedSession !== null && cachedSession.expiresAt > Date.now();
      if (cachedSession && !hasValidSession) {
        setImportSessionsByPlatform((prev) => {
          if (!prev[platform]) return prev;
          const next = { ...prev };
          delete next[platform];
          return next;
        });
      }
      setFolderResult(null);
      setFolderError(null);
      setImportSessionLoading(false);
      setError(null);
      setSearchNotice(null);
      if (hasValidSession) {
        setLoading(false);
      } else {
        void loadCatalog(platform);
      }
    },
    [activeSources, importSessionsByPlatform, loadCatalog],
  );

  const closePicker = useCallback(() => {
    catalogAbortRef.current?.abort();
    searchAbortRef.current?.abort();
    folderAbortRef.current?.abort();
    importSessionAbortRef.current?.abort();
    userTouchedKeysRef.current = new Set();
    setOpenPlatform(null);
    setImportSessionLoading(false);
    setLoading(false);
    setError(null);
    setSearchNotice(null);
  }, []);

  const hydrateImportSession = useCallback(
    async (importSessionId: string, platform: SupportedPlatform) => {
      catalogAbortRef.current?.abort();
      searchAbortRef.current?.abort();
      folderAbortRef.current?.abort();
      importSessionAbortRef.current?.abort();
      userTouchedKeysRef.current = new Set();

      const nextInitial = new Map<string, ActiveSourceRef>();
      const nextDraft = new Map<string, DraftSelectionEntry>();
      for (const src of activeSourcesRef.current) {
        const key = getSourceRefKey(src);
        nextInitial.set(key, src);
        nextDraft.set(key, {
          key,
          platform: src.platform,
          canonicalUrl: src.canonicalUrl,
          title: src.title,
          existingSourceId: src.sourceId,
        });
      }

      setInitialActiveKeys(nextInitial);
      setDraftMap(nextDraft);
      setOpenPlatform(platform);
      setCategories([]);
      setActiveCategory(null);
      setSearchQuery('');
      setCatalogItems([]);
      setSearchItems([]);
      setFolderResult(null);
      setFolderError(null);
      setError(null);
      setSearchNotice(null);
      setImportSessionsByPlatform((prev) => {
        if (!prev[platform]) return prev;
        const next = { ...prev };
        delete next[platform];
        return next;
      });
      setImportSessionLoading(true);

      const controller = new AbortController();
      importSessionAbortRef.current = controller;

      try {
        const res = await fetchImportSession(
          importSessionId,
          controller.signal,
        );
        if (!mountedRef.current || controller.signal.aborted) return;
        const resolvedPlatform = isSupportedPlatform(res.platform)
          ? res.platform
          : platform;
        setOpenPlatform(resolvedPlatform);
        setImportSessionsByPlatform((prev) => ({
          ...prev,
          [resolvedPlatform]: {
            importSessionId,
            platform: resolvedPlatform,
            candidates: res.candidates,
            skippedCount: res.skipped_count,
            truncated: Boolean(res.truncated),
            expiresInSeconds: res.expires_in_seconds,
            expiresAt: Date.now() + res.expires_in_seconds * 1000,
          },
        }));
      } catch (err: unknown) {
        if (isAbortError(err) || !mountedRef.current) return;
        const message =
          err instanceof ApiError
            ? err.detail
            : 'Не удалось загрузить список ваших подписок';
        setError(message);
        dispatch(showToast({ message, tone: 'error' }));
        void loadCatalog(platform);
      } finally {
        if (importSessionAbortRef.current === controller) {
          importSessionAbortRef.current = null;
        }
        if (mountedRef.current && !controller.signal.aborted) {
          setImportSessionLoading(false);
        }
      }
    },
    [dispatch, loadCatalog],
  );

  const clearImportSession = useCallback(() => {
    const activeSessionId = importSession?.importSessionId;
    importSessionAbortRef.current?.abort();
    if (openPlatform) {
      setImportSessionsByPlatform((prev) => {
        if (!prev[openPlatform]) return prev;
        const next = { ...prev };
        delete next[openPlatform];
        return next;
      });
    }
    setImportSessionLoading(false);
    setSearchQuery('');
    setError(null);
    if (activeSessionId) {
      void deleteImportSession(activeSessionId).catch(() => {
        // Best-effort cleanup of import session.
      });
    }
    if (openPlatform) {
      void loadCatalog(openPlatform, activeCategory ?? undefined);
    }
  }, [activeCategory, importSession?.importSessionId, loadCatalog, openPlatform]);

  const startOAuth = useCallback(
    async (platform: AccountImportPlatform, returnTo: OAuthReturnTo) => {
      if (oauthStarting) return;
      setOauthStarting(true);
      setError(null);
      try {
        try {
          window.sessionStorage.setItem('upivo_oauth_return_to', returnTo);
        } catch {
          // Storage may be unavailable in restricted contexts.
        }
        const res = await startOAuthImport(platform, { return_to: returnTo });
        window.location.assign(res.authorize_url);
      } catch (err: unknown) {
        if (!mountedRef.current) return;
        setOauthStarting(false);
        const message =
          err instanceof ApiError
            ? err.detail
            : 'Не удалось начать подключение аккаунта';
        setError(message);
        dispatch(showToast({ message, tone: 'error' }));
      }
    },
    [dispatch, oauthStarting],
  );

  const handleTelegramImportCompleted = useCallback(
    (importSessionId: string) => {
      void hydrateImportSession(importSessionId, 'telegram');
    },
    [hydrateImportSession],
  );

  const handleTelegramAccountStart = useCallback((phone: string) => {
    return startTelegramImport({ phone });
  }, []);

  const handleTelegramAccountVerifyCode = useCallback(
    (payload: TelegramImportVerifyCodeRequest) => {
      return verifyTelegramImportCode(payload);
    },
    [],
  );

  const handleTelegramAccountVerifyPassword = useCallback(
    (payload: TelegramImportVerifyPasswordRequest) => {
      return verifyTelegramImportPassword(payload);
    },
    [],
  );

  const handleTelegramAccountCancel = useCallback((handshakeId: string) => {
    return cancelTelegramImport({ handshake_id: handshakeId });
  }, []);

  const handleSelectCategory = useCallback(
    (slug: string) => {
      if (!openPlatform) return;
      const nextSlug = activeCategory === slug ? null : slug;
      setActiveCategory(nextSlug);
      setFolderResult(null);
      setFolderError(null);
      setSearchNotice(null);
      void loadCatalog(openPlatform, nextSlug ?? undefined);
    },
    [activeCategory, loadCatalog, openPlatform],
  );

  const handleSearchQueryChange = useCallback(
    (query: string) => {
      setSearchQuery(query);
      if (!openPlatform) return;
      if (query.trim().length === 0) {
        searchAbortRef.current?.abort();
        setSearchItems([]);
        setError(null);
        setSearchNotice(null);
        return;
      }
      void runSearch(openPlatform, query);
    },
    [openPlatform, runSearch],
  );

  const handleRetry = useCallback(() => {
    if (!openPlatform) return;
    if (searchQuery.trim().length > 0) {
      void runSearch(openPlatform, searchQuery);
    } else {
      void loadCatalog(openPlatform, activeCategory ?? undefined);
    }
  }, [activeCategory, loadCatalog, openPlatform, runSearch, searchQuery]);

  const handleLoadTelegramFolder = useCallback(async (url: string) => {
    folderAbortRef.current?.abort();
    const controller = new AbortController();
    folderAbortRef.current = controller;

    setFolderLoading(true);
    setFolderError(null);
    try {
      const res = await importTelegramFolder({ url }, controller.signal);
      if (!mountedRef.current || controller.signal.aborted) return;
      setFolderResult(res);
    } catch (err: unknown) {
      if (isAbortError(err) || !mountedRef.current) return;
      setFolderError(
        err instanceof ApiError
          ? err.detail
          : 'Не удалось загрузить папку Telegram',
      );
    } finally {
      if (folderAbortRef.current === controller) {
        folderAbortRef.current = null;
      }
      if (mountedRef.current && !controller.signal.aborted) {
        setFolderLoading(false);
      }
    }
  }, []);

  const displayedCandidates = useMemo<ImportCandidate[]>(() => {
    if (importSession) {
      return importSession.candidates;
    }
    if (searchQuery.trim().length > 0) {
      return searchItems;
    }
    if (openPlatform === 'telegram' && folderResult) {
      const folderKeys = new Set(folderResult.candidates.map(getCandidateKey));
      const rest = catalogItems.filter(
        (item) => !folderKeys.has(getCandidateKey(item)),
      );
      return [...folderResult.candidates, ...rest];
    }
    return catalogItems;
  }, [catalogItems, folderResult, importSession, openPlatform, searchItems, searchQuery]);

  const importSessionResponse = useMemo<ImportSessionResponse | null>(() => {
    if (!importSession) {
      return null;
    }
    return {
      platform: importSession.platform,
      candidates: importSession.candidates,
      skipped_count: importSession.skippedCount,
      expires_in_seconds: importSession.expiresInSeconds,
      truncated: importSession.truncated,
    };
  }, [importSession]);

  const selectedIds = useMemo<string[]>(() => {
    const ids = new Set<string>();
    for (const candidate of displayedCandidates) {
      if (draftMap.has(getCandidateKey(candidate))) {
        ids.add(candidate.external_id);
      }
    }
    if (openPlatform === 'telegram' && folderResult) {
      for (const candidate of folderResult.candidates) {
        if (draftMap.has(getCandidateKey(candidate))) {
          ids.add(candidate.external_id);
        }
      }
    }
    return Array.from(ids);
  }, [displayedCandidates, draftMap, folderResult, openPlatform]);

  const handleToggleCandidate = useCallback(
    (candidate: ImportCandidate, checked: boolean) => {
      const key = getCandidateKey(candidate);
      userTouchedKeysRef.current.add(key);
      setDraftMap((prev) => {
        const next = new Map(prev);
        if (checked) {
          if (!next.has(key) && next.size >= maxActive) {
            return prev;
          }
          next.set(key, {
            key,
            platform: candidate.platform,
            canonicalUrl: candidate.canonical_url,
            title: candidate.title,
            existingSourceId: candidate.existing_source_id,
            candidateToken: candidate.candidate_token,
          });
        } else {
          next.delete(key);
        }
        return next;
      });
    },
    [maxActive],
  );

  const handleConfirm = useCallback(async () => {
    if (!openPlatform || saving) return;

    const detachSources: ActiveSourceRef[] = [];
    const detachSourceIds: number[] = [];
    for (const [key, src] of initialActiveKeys.entries()) {
      if (!draftMap.has(key)) {
        detachSources.push(src);
        detachSourceIds.push(src.sourceId);
      }
    }

    const toAttach: DraftSelectionEntry[] = [];
    for (const [key, entry] of draftMap.entries()) {
      if (!initialActiveKeys.has(key)) {
        toAttach.push(entry);
      }
    }

    if (detachSourceIds.length === 0 && toAttach.length === 0) {
      closePicker();
      return;
    }

    if (onLocalConfirm) {
      onLocalConfirm({
        attach: toAttach.map((entry) => ({
          platform: entry.platform,
          canonicalUrl: entry.canonicalUrl,
          title: entry.title,
        })),
        detach: detachSources,
      });
      onSyncSuccess?.(
        toAttach.length > 0 ? 'Источники обновлены' : 'Изменения сохранены',
      );
      closePicker();
      return;
    }

    if (isGuest) {
      if (detachSourceIds.length > 0) {
        if (guestDetachMode === 'remove') {
          const removeSet = new Set(detachSourceIds);
          updateGuestState((current) => ({
            ...current,
            sources: current.sources.filter((src) => !removeSet.has(src.id)),
          }));
        } else {
          for (const sourceId of detachSourceIds) {
            updateGuestSourceLink(sourceId, { enabled: false });
          }
        }
      }

      for (const entry of toAttach) {
        const duplicate = findGuestSourceDuplicate(
          entry.platform,
          entry.canonicalUrl,
        );
        if (duplicate) {
          if (!duplicate.enabled) {
            updateGuestSourceLink(duplicate.source_id, {
              enabled: true,
              name: entry.title,
            });
          }
        } else {
          addGuestSourceLink(entry.platform, entry.canonicalUrl, entry.title);
        }
      }

      onGuestUpdated?.();
      onSyncSuccess?.(
        toAttach.length > 0 ? 'Источники обновлены' : 'Изменения сохранены',
      );
      closePicker();
      return;
    }

    if (!userId) {
      setError('Требуется авторизация');
      return;
    }

    const attachTokens = toAttach
      .map((entry) => entry.candidateToken)
      .filter((token): token is string => Boolean(token));

    setSaving(true);
    setError(null);
    try {
      const result = await dispatch(
        batchSyncSourcesThunk({
          userId,
          attachTokens,
          detachSourceIds,
        }),
      );
      if (batchSyncSourcesThunk.fulfilled.match(result)) {
        const activeSessionId = importSession?.importSessionId;
        if (activeSessionId) {
          void deleteImportSession(activeSessionId).catch(() => {
            // Best-effort cleanup after successful save.
          });
          setImportSessionsByPlatform((prev) => {
            if (!prev[openPlatform]) return prev;
            const next = { ...prev };
            delete next[openPlatform];
            return next;
          });
        }
        void dispatch(loadSourcesThunk());
        const msg =
          attachTokens.length > 0
            ? 'Источники обновлены'
            : 'Изменения сохранены';
        dispatch(showToast({ message: msg, tone: 'success' }));
        onSyncSuccess?.(msg);
        closePicker();
      } else if (!result.meta.aborted) {
        setError(
          result.payload?.message ?? 'Не удалось сохранить выбор источников',
        );
      }
    } finally {
      if (mountedRef.current) {
        setSaving(false);
      }
    }
  }, [
    closePicker,
    dispatch,
    draftMap,
    guestDetachMode,
    importSession?.importSessionId,
    initialActiveKeys,
    isGuest,
    onGuestUpdated,
    onLocalConfirm,
    onSyncSuccess,
    openPlatform,
    saving,
    userId,
  ]);

  return {
    openPlatform,
    openPicker,
    closePicker,
    categories,
    activeCategory,
    searchQuery,
    displayedCandidates,
    selectedIds,
    totalSelectedCount: draftMap.size,
    loading,
    saving,
    error,
    searchNotice,
    folderResult,
    folderLoading,
    folderError,
    capabilities,
    importSession,
    importSessionResponse,
    importSessionLoading,
    oauthStarting,
    startOAuth,
    hydrateImportSession,
    clearImportSession,
    handleTelegramImportCompleted,
    handleTelegramAccountStart,
    handleTelegramAccountVerifyCode,
    handleTelegramAccountVerifyPassword,
    handleTelegramAccountCancel,
    handleSelectCategory,
    handleSearchQueryChange,
    handleRetry,
    handleToggleCandidate,
    handleLoadTelegramFolder,
    handleConfirm,
  };
}
