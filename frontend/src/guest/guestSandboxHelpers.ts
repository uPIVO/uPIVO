import type {
  DigestDetailResponse,
  DigestListItem,
  DigestSettingsResponse,
  FavoriteItemResponse,
  FolderResponse,
  InterestResponse,
  SourceLinkResponse,
  SupportedPlatform,
} from '@/types/api';
import { canonicalSourceKey } from '@/utils/sourceUrl';
import { DEMO_DIGEST_DETAILS, DEMO_DIGESTS_LIST, DEMO_FEED_ITEMS } from './demoData';
import {
  loadGuestState,
  nextGuestNegativeId,
  updateGuestState,
  type GuestDigestSettings,
  type GuestSandboxState,
} from './guestStorage';

function toDigestListItem(detail: DigestDetailResponse): DigestListItem {
  return {
    id: detail.id,
    user_id: detail.user_id,
    type: detail.type,
    title: detail.title,
    display_title: detail.display_title,
    topic: detail.topic,
    preview: detail.summary_text,
    teaser: detail.summary_text,
    reading_time_minutes: detail.reading_time_minutes,
    period_start: detail.period_start,
    period_end: detail.period_end,
    items_count: detail.items_count,
    is_favorite: detail.is_favorite,
    folder_id: detail.folder_id ?? null,
    created_at: detail.created_at,
  };
}

export function getGuestDigestSettingsResponse(
  state: GuestSandboxState = loadGuestState(),
): DigestSettingsResponse {
  return {
    user_id: 0,
    period_hours: state.digestSettings.periodHours,
    max_items: state.digestSettings.maxItems,
    default_type: state.digestSettings.defaultType,
    schedule_time: state.digestSettings.scheduleTime,
    source_ids: state.digestSettings.sourceIds,
    updated_at: null,
  };
}

export function saveGuestDigestSettings(
  patch: Partial<GuestDigestSettings>,
): DigestSettingsResponse {
  const next = updateGuestState((current) => ({
    ...current,
    digestSettings: {
      ...current.digestSettings,
      ...patch,
    },
  }));
  return getGuestDigestSettingsResponse(next);
}

export function getGuestDigestsList(
  state: GuestSandboxState = loadGuestState(),
): DigestListItem[] {
  const deletedSet = new Set(state.deletedDigestIds);
  const digestBookmarks = new Map<number, number | null>();
  for (const bookmark of state.bookmarks) {
    if (bookmark.targetType === 'digest') {
      digestBookmarks.set(bookmark.targetId, bookmark.folderId);
    }
  }

  return DEMO_DIGESTS_LIST.filter((item) => !deletedSet.has(item.id)).map(
    (item) => {
      const isFavorite = digestBookmarks.has(item.id);
      return {
        ...item,
        is_favorite: isFavorite,
        folder_id: isFavorite ? (digestBookmarks.get(item.id) ?? null) : null,
      };
    },
  );
}

export function getGuestDigestDetail(
  digestId: number,
  state: GuestSandboxState = loadGuestState(),
): DigestDetailResponse | null {
  if (state.deletedDigestIds.includes(digestId)) {
    return null;
  }
  const base = DEMO_DIGEST_DETAILS[digestId];
  if (!base) {
    return null;
  }
  const bookmark = state.bookmarks.find(
    (b) => b.targetType === 'digest' && b.targetId === digestId,
  );
  return {
    ...base,
    is_favorite: Boolean(bookmark),
    folder_id: bookmark ? bookmark.folderId : null,
  };
}

export function deleteGuestDigest(digestId: number): void {
  updateGuestState((current) => ({
    ...current,
    deletedDigestIds: current.deletedDigestIds.includes(digestId)
      ? current.deletedDigestIds
      : [...current.deletedDigestIds, digestId],
    bookmarks: current.bookmarks.filter(
      (b) => !(b.targetType === 'digest' && b.targetId === digestId),
    ),
  }));
}

export function toggleGuestDigestFavorite(
  digestId: number,
  isFavorite: boolean,
  folderId: number | null,
): { previousFavorite: boolean; previousFolderId: number | null } {
  let previousFavorite = false;
  let previousFolderId: number | null = null;
  updateGuestState((current) => {
    const existing = current.bookmarks.find(
      (b) => b.targetType === 'digest' && b.targetId === digestId,
    );
    previousFavorite = Boolean(existing);
    previousFolderId = existing ? existing.folderId : null;

    const remaining = current.bookmarks.filter(
      (b) => !(b.targetType === 'digest' && b.targetId === digestId),
    );
    if (!isFavorite) {
      return { ...current, bookmarks: remaining };
    }
    return {
      ...current,
      bookmarks: [
        {
          targetType: 'digest',
          targetId: digestId,
          folderId,
          createdAt: new Date().toISOString(),
        },
        ...remaining,
      ],
    };
  });
  return { previousFavorite, previousFolderId };
}

export function getGuestFoldersList(
  state: GuestSandboxState = loadGuestState(),
): FolderResponse[] {
  const folderItemIds = new Map<number, number[]>();
  for (const bookmark of state.bookmarks) {
    if (bookmark.folderId !== null) {
      const list = folderItemIds.get(bookmark.folderId) ?? [];
      list.push(bookmark.targetId);
      folderItemIds.set(bookmark.folderId, list);
    }
  }
  return state.folders.map((folder) => ({
    id: folder.id,
    user_id: 0,
    name: folder.name,
    description: folder.description,
    parent_id: null,
    feed_item_ids: folderItemIds.get(folder.id) ?? [],
    created_at: '',
    updated_at: null,
  }));
}

export function createGuestFolder(
  name: string,
  description: string | null,
): FolderResponse {
  const trimmedName = name.trim();
  const trimmedDesc = description?.trim() || null;
  let created: FolderResponse | null = null;
  updateGuestState((current) => {
    const id = nextGuestNegativeId(current.folders);
    created = {
      id,
      user_id: 0,
      name: trimmedName,
      description: trimmedDesc,
      parent_id: null,
      feed_item_ids: [],
      created_at: new Date().toISOString(),
      updated_at: null,
    };
    return {
      ...current,
      folders: [...current.folders, { id, name: trimmedName, description: trimmedDesc }],
    };
  });
  if (!created) {
    throw new Error('Failed to create guest folder');
  }
  return created;
}

export function renameGuestFolder(
  folderId: number,
  name: string,
  description: string | null,
): FolderResponse {
  const trimmedName = name.trim();
  const trimmedDesc = description?.trim() || null;
  let updated: FolderResponse | null = null;
  updateGuestState((current) => {
    const folders = current.folders.map((folder) =>
      folder.id === folderId
        ? { ...folder, name: trimmedName, description: trimmedDesc }
        : folder,
    );
    const ids = current.bookmarks
      .filter((b) => b.folderId === folderId)
      .map((b) => b.targetId);
    updated = {
      id: folderId,
      user_id: 0,
      name: trimmedName,
      description: trimmedDesc,
      parent_id: null,
      feed_item_ids: ids,
      created_at: '',
      updated_at: new Date().toISOString(),
    };
    return { ...current, folders };
  });
  if (!updated) {
    throw new Error('Failed to rename guest folder');
  }
  return updated;
}

export function deleteGuestFolder(folderId: number): void {
  updateGuestState((current) => ({
    ...current,
    folders: current.folders.filter((f) => f.id !== folderId),
    bookmarks: current.bookmarks.map((b) =>
      b.folderId === folderId ? { ...b, folderId: null } : b,
    ),
  }));
}

export function getGuestFavoritesList(
  state: GuestSandboxState = loadGuestState(),
): FavoriteItemResponse[] {
  const folderById = new Map(state.folders.map((f) => [f.id, f.name]));
  const result: FavoriteItemResponse[] = [];
  let syntheticId = -1;

  for (const bookmark of state.bookmarks) {
    if (bookmark.targetType === 'digest') {
      continue;
    }
    const card = DEMO_FEED_ITEMS.find((item) =>
      bookmark.targetType === 'cluster'
        ? item.is_cluster && item.cluster_id === bookmark.targetId
        : !item.is_cluster && item.id === bookmark.targetId,
    );
    if (!card) {
      continue;
    }
    result.push({
      id: syntheticId--,
      user_id: 0,
      target_type: bookmark.targetType,
      target_id: bookmark.targetId,
      feed_item_id: bookmark.targetType === 'feed_item' ? card.id : null,
      cluster_id: bookmark.targetType === 'cluster' ? card.cluster_id : null,
      folder_id: bookmark.folderId,
      folder_name:
        bookmark.folderId !== null
          ? (folderById.get(bookmark.folderId) ?? null)
          : null,
      note: null,
      created_at: bookmark.createdAt,
      card,
    });
  }

  return result;
}

export function getGuestFavoriteDigests(
  state: GuestSandboxState = loadGuestState(),
): DigestListItem[] {
  return getGuestDigestsList(state).filter((item) => item.is_favorite);
}

export function getGuestSourceLinks(
  state: GuestSandboxState = loadGuestState(),
): SourceLinkResponse[] {
  return state.sources.map((src) => ({
    id: src.id,
    user_id: 0,
    source_id: src.id,
    enabled: src.enabled,
    type: src.type,
    name: src.name,
    canonical_url: src.url,
    external_id: null,
    created_at: src.createdAt,
    status: src.enabled ? 'active' : 'disabled',
    last_synced_at: src.createdAt,
    error_reason: null,
  }));
}

export function findGuestSourceDuplicate(
  type: SupportedPlatform,
  url: string,
  state: GuestSandboxState = loadGuestState(),
): SourceLinkResponse | null {
  const targetKey = canonicalSourceKey(type, url);
  const existing = state.sources.find(
    (s) => canonicalSourceKey(s.type, s.url) === targetKey,
  );
  if (!existing) {
    return null;
  }
  return {
    id: existing.id,
    user_id: 0,
    source_id: existing.id,
    enabled: existing.enabled,
    type: existing.type,
    name: existing.name,
    canonical_url: existing.url,
    external_id: null,
    created_at: existing.createdAt,
    status: existing.enabled ? 'active' : 'disabled',
    last_synced_at: existing.createdAt,
    error_reason: null,
  };
}

export function addGuestSourceLink(
  type: SupportedPlatform,
  url: string,
  name: string,
): SourceLinkResponse {
  let created: SourceLinkResponse | null = null;
  const targetKey = canonicalSourceKey(type, url);
  updateGuestState((current) => {
    const existing = current.sources.find(
      (s) => canonicalSourceKey(s.type, s.url) === targetKey,
    );
    if (existing) {
      created = {
        id: existing.id,
        user_id: 0,
        source_id: existing.id,
        enabled: existing.enabled,
        type: existing.type,
        name: existing.name,
        canonical_url: existing.url,
        external_id: null,
        created_at: existing.createdAt,
        status: existing.enabled ? 'active' : 'disabled',
        last_synced_at: existing.createdAt,
        error_reason: null,
      };
      return current;
    }
    const id = nextGuestNegativeId(current.sources);
    const createdAt = new Date().toISOString();
    const record = {
      id,
      type,
      url,
      name: name.trim() || url,
      enabled: true,
      status: 'active' as const,
      createdAt,
    };
    created = {
      id,
      user_id: 0,
      source_id: id,
      enabled: true,
      type,
      name: record.name,
      canonical_url: url,
      external_id: null,
      created_at: createdAt,
      status: 'active',
      last_synced_at: createdAt,
      error_reason: null,
    };
    return {
      ...current,
      sources: [record, ...current.sources],
    };
  });
  if (!created) {
    throw new Error('Failed to add guest source');
  }
  return created;
}

export function updateGuestSourceLink(
  sourceId: number,
  patch: {
    enabled?: boolean;
    type?: SupportedPlatform;
    url?: string;
    name?: string;
  },
): SourceLinkResponse | null {
  let updated: SourceLinkResponse | null = null;
  updateGuestState((current) => {
    const sources = current.sources.map((src) => {
      if (src.id !== sourceId) {
        return src;
      }
      const next = {
        ...src,
        enabled: patch.enabled ?? src.enabled,
        type: patch.type ?? src.type,
        url: patch.url ?? src.url,
        name: patch.name?.trim() || src.name,
      };
      updated = {
        id: next.id,
        user_id: 0,
        source_id: next.id,
        enabled: next.enabled,
        type: next.type,
        name: next.name,
        canonical_url: next.url,
        external_id: null,
        created_at: next.createdAt,
        status: next.enabled ? 'active' : 'disabled',
        last_synced_at: next.createdAt,
        error_reason: null,
      };
      return next;
    });
    return { ...current, sources };
  });
  return updated;
}

export function deleteGuestSourceLink(sourceId: number): void {
  updateGuestState((current) => ({
    ...current,
    sources: current.sources.filter((src) => src.id !== sourceId),
    digestSettings: {
      ...current.digestSettings,
      sourceIds: current.digestSettings.sourceIds
        ? current.digestSettings.sourceIds.filter((id) => id !== sourceId)
        : null,
    },
  }));
}

export function getGuestInterestResponses(
  state: GuestSandboxState = loadGuestState(),
): InterestResponse[] {
  return state.interests.map((item) => ({
    id: item.id,
    user_id: 0,
    text: item.text,
    created_at: '',
    updated_at: null,
  }));
}

export function replaceGuestInterests(texts: string[]): InterestResponse[] {
  const cleaned: string[] = [];
  const seen = new Set<string>();
  for (const raw of texts) {
    const trimmed = raw.trim();
    const key = trimmed.toLowerCase();
    if (trimmed && !seen.has(key)) {
      seen.add(key);
      cleaned.push(trimmed);
    }
  }
  const items = cleaned.map((text, index) => ({
    id: -(index + 1),
    text,
  }));
  updateGuestState((current) => ({
    ...current,
    interests: items,
  }));
  return items.map((item) => ({
    id: item.id,
    user_id: 0,
    text: item.text,
    created_at: '',
    updated_at: null,
  }));
}

export function getGuestDigestListItemFromDetail(
  detail: DigestDetailResponse,
): DigestListItem {
  return toDigestListItem(detail);
}
