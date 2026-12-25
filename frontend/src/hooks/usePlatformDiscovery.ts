import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, isAbortError } from '@/api/client';
import {
  fetchSourceCatalog,
  importTelegramFolder,
  searchSourceDiscovery,
} from '@/api/sourceDiscoveryApi';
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
  ImportCandidate,
  SourceCatalogCategory,
  SupportedPlatform,
  TelegramFolderResponse,
} from '@/types/api';
import { canonicalSourceKey } from '@/utils/sourceUrl';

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

export interface UsePlatformDiscoveryOptions {
  isGuest: boolean;
  userId?: number;
  activeSources: ActiveSourceRef[];
  maxActive: number;
  guestDetachMode?: 'remove' | 'disable';
  onGuestUpdated?: () => void;
  onSyncSuccess?: (message?: string) => void;
}

export function usePlatformDiscovery({
  isGuest,
  userId,
  activeSources,
  maxActive,
  guestDetachMode = 'remove',
  onGuestUpdated,
  onSyncSuccess,
}: UsePlatformDiscoveryOptions) {
  const dispatch = useAppDispatch();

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

  const catalogAbortRef = useRef<AbortController | null>(null);
  const searchAbortRef = useRef<AbortController | null>(null);
  const folderAbortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      catalogAbortRef.current?.abort();
      searchAbortRef.current?.abort();
      folderAbortRef.current?.abort();
    };
  }, []);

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
      setFolderResult(null);
      setFolderError(null);
      setError(null);
      setSearchNotice(null);
      void loadCatalog(platform);
    },
    [activeSources, loadCatalog],
  );

  const closePicker = useCallback(() => {
    catalogAbortRef.current?.abort();
    searchAbortRef.current?.abort();
    folderAbortRef.current?.abort();
    setOpenPlatform(null);
    setLoading(false);
    setError(null);
    setSearchNotice(null);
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
  }, [catalogItems, folderResult, openPlatform, searchItems, searchQuery]);

  const selectedIds = useMemo<string[]>(() => {
    return displayedCandidates
      .filter((candidate) => draftMap.has(getCandidateKey(candidate)))
      .map((candidate) => candidate.external_id);
  }, [displayedCandidates, draftMap]);

  const handleToggleCandidate = useCallback(
    (candidate: ImportCandidate, checked: boolean) => {
      const key = getCandidateKey(candidate);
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

    const detachSourceIds: number[] = [];
    for (const [key, src] of initialActiveKeys.entries()) {
      if (!draftMap.has(key)) {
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
    initialActiveKeys,
    isGuest,
    onGuestUpdated,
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
    handleSelectCategory,
    handleSearchQueryChange,
    handleRetry,
    handleToggleCandidate,
    handleLoadTelegramFolder,
    handleConfirm,
  };
}
