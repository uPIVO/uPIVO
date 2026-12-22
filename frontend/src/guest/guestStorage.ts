import type {
  DigestType,
  FeedItemListItem,
  FeedbackType,
  SupportedPlatform,
  TargetType,
} from '@/types/api';

export const GUEST_STORAGE_KEY = 'upivo_guest_v1';
export const LIVE_GUEST_HINT_STORAGE_KEY = 'upivo_live_guest_hint_v1';
export const FONT_SIZE_STORAGE_KEY = 'upivo_font_size_px';
export const FEED_CACHE_STORAGE_KEY = 'upivo_feed_cache_v1';

export const DEFAULT_FONT_SIZE_PX = 16;
export const MIN_FONT_SIZE_PX = 14;
export const MAX_FONT_SIZE_PX = 20;

export interface GuestSource {
  id: number; // negative local IDs (-1, -2, ...)
  type: SupportedPlatform;
  url: string;
  name: string;
  enabled: boolean;
  status: 'active';
  createdAt: string;
}

export interface GuestInterest {
  id: number; // negative local IDs (-1, -2, ...)
  text: string;
}

export interface GuestFolder {
  id: number; // negative local IDs (-1, -2, ...)
  name: string;
  description: string | null;
}

export interface GuestBookmark {
  targetType: TargetType | 'digest';
  targetId: number;
  folderId: number | null;
  createdAt: string;
}

export interface GuestDigestSettings {
  defaultType: DigestType;
  periodHours: number;
  maxItems: number;
  scheduleTime: string;
  sourceIds: number[] | null;
}

export interface GuestSandboxState {
  demoMode: boolean;
  draftClientKey: string;
  sources: GuestSource[];
  interests: GuestInterest[];
  reactions: Record<string, FeedbackType>;
  hiddenKeys: string[];
  folders: GuestFolder[];
  bookmarks: GuestBookmark[];
  digestSettings: GuestDigestSettings;
  deletedDigestIds: number[];
}

export interface OfflineFeedCache {
  updatedAt: string;
  items: FeedItemListItem[];
}

export function createDraftClientKey(): string {
  if (
    typeof crypto !== 'undefined' &&
    typeof crypto.randomUUID === 'function'
  ) {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  if (
    typeof crypto !== 'undefined' &&
    typeof crypto.getRandomValues === 'function'
  ) {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function createDefaultGuestState(): GuestSandboxState {
  return {
    demoMode: false,
    draftClientKey: createDraftClientKey(),
    sources: [],
    interests: [],
    reactions: {},
    hiddenKeys: [],
    folders: [],
    bookmarks: [],
    digestSettings: {
      defaultType: 'general',
      periodHours: 24,
      maxItems: 10,
      scheduleTime: '20:00',
      sourceIds: null,
    },
    deletedDigestIds: [],
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function isSupportedPlatform(value: unknown): value is SupportedPlatform {
  return (
    value === 'telegram' ||
    value === 'habr' ||
    value === 'reddit' ||
    value === 'youtube'
  );
}

function isDigestType(value: unknown): value is DigestType {
  return value === 'general' || value === 'topic';
}

function parseGuestSource(raw: unknown): GuestSource | null {
  if (!isRecord(raw)) {
    return null;
  }
  if (
    typeof raw.id !== 'number' ||
    !isSupportedPlatform(raw.type) ||
    typeof raw.url !== 'string' ||
    typeof raw.name !== 'string' ||
    typeof raw.enabled !== 'boolean' ||
    typeof raw.createdAt !== 'string'
  ) {
    return null;
  }
  return {
    id: raw.id,
    type: raw.type,
    url: raw.url,
    name: raw.name,
    enabled: raw.enabled,
    status: 'active',
    createdAt: raw.createdAt,
  };
}

function parseGuestInterest(raw: unknown): GuestInterest | null {
  if (!isRecord(raw)) {
    return null;
  }
  if (typeof raw.id !== 'number' || typeof raw.text !== 'string') {
    return null;
  }
  const text = raw.text.trim();
  if (!text) {
    return null;
  }
  return { id: raw.id, text };
}

function parseGuestFolder(raw: unknown): GuestFolder | null {
  if (!isRecord(raw)) {
    return null;
  }
  if (typeof raw.id !== 'number' || typeof raw.name !== 'string') {
    return null;
  }
  const description =
    typeof raw.description === 'string' || raw.description === null
      ? raw.description
      : null;
  return { id: raw.id, name: raw.name, description };
}

function parseGuestBookmark(raw: unknown): GuestBookmark | null {
  if (!isRecord(raw)) {
    return null;
  }
  const targetType = raw.targetType;
  if (
    (targetType !== 'feed_item' &&
      targetType !== 'cluster' &&
      targetType !== 'digest') ||
    typeof raw.targetId !== 'number' ||
    typeof raw.createdAt !== 'string'
  ) {
    return null;
  }
  const folderId = typeof raw.folderId === 'number' ? raw.folderId : null;
  return {
    targetType,
    targetId: raw.targetId,
    folderId,
    createdAt: raw.createdAt,
  };
}

export function loadGuestState(): GuestSandboxState {
  const fallback = createDefaultGuestState();
  try {
    const raw = localStorage.getItem(GUEST_STORAGE_KEY);
    if (!raw) {
      return fallback;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed)) {
      return fallback;
    }

    const sources = Array.isArray(parsed.sources)
      ? parsed.sources
          .map(parseGuestSource)
          .filter((item): item is GuestSource => item !== null)
      : [];

    const interests = Array.isArray(parsed.interests)
      ? parsed.interests
          .map(parseGuestInterest)
          .filter((item): item is GuestInterest => item !== null)
      : [];

    const reactions: Record<string, FeedbackType> = {};
    if (isRecord(parsed.reactions)) {
      for (const [key, value] of Object.entries(parsed.reactions)) {
        if (value === 'interested' || value === 'not_interested') {
          reactions[key] = value;
        }
      }
    }

    const hiddenKeys = Array.isArray(parsed.hiddenKeys)
      ? parsed.hiddenKeys.filter((item): item is string => typeof item === 'string')
      : [];

    const folders = Array.isArray(parsed.folders)
      ? parsed.folders
          .map(parseGuestFolder)
          .filter((item): item is GuestFolder => item !== null)
      : [];

    const bookmarks = Array.isArray(parsed.bookmarks)
      ? parsed.bookmarks
          .map(parseGuestBookmark)
          .filter((item): item is GuestBookmark => item !== null)
      : [];

    const rawSettings = isRecord(parsed.digestSettings)
      ? parsed.digestSettings
      : {};
    const digestSettings: GuestDigestSettings = {
      defaultType: isDigestType(rawSettings.defaultType)
        ? rawSettings.defaultType
        : fallback.digestSettings.defaultType,
      periodHours:
        typeof rawSettings.periodHours === 'number' &&
        Number.isFinite(rawSettings.periodHours) &&
        rawSettings.periodHours > 0
          ? rawSettings.periodHours
          : fallback.digestSettings.periodHours,
      maxItems:
        typeof rawSettings.maxItems === 'number' &&
        Number.isFinite(rawSettings.maxItems) &&
        rawSettings.maxItems > 0
          ? rawSettings.maxItems
          : fallback.digestSettings.maxItems,
      scheduleTime:
        typeof rawSettings.scheduleTime === 'string' &&
        /^([01]\d|2[0-3]):[0-5]\d$/.test(rawSettings.scheduleTime)
          ? rawSettings.scheduleTime
          : fallback.digestSettings.scheduleTime,
      sourceIds: Array.isArray(rawSettings.sourceIds)
        ? rawSettings.sourceIds.filter(
            (id): id is number => typeof id === 'number' && Number.isFinite(id),
          )
        : null,
    };

    const deletedDigestIds = Array.isArray(parsed.deletedDigestIds)
      ? parsed.deletedDigestIds.filter(
          (id): id is number => typeof id === 'number' && Number.isFinite(id),
        )
      : [];

    const rawClientKey =
      typeof parsed.draftClientKey === 'string'
        ? parsed.draftClientKey.trim()
        : '';
    const draftClientKey =
      rawClientKey.length >= 16 && rawClientKey.length <= 128
        ? rawClientKey
        : fallback.draftClientKey;

    // Legacy objects with onboarded: true and no explicit demoMode must NOT auto-enter Demo Mode.
    return {
      demoMode: parsed.demoMode === true,
      draftClientKey,
      sources,
      interests,
      reactions,
      hiddenKeys,
      folders,
      bookmarks,
      digestSettings,
      deletedDigestIds,
    };
  } catch {
    return fallback;
  }
}

export function saveGuestState(state: GuestSandboxState): void {
  try {
    localStorage.setItem(GUEST_STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignore quota or privacy-mode storage errors
  }
}

export function updateGuestState(
  updater: (current: GuestSandboxState) => GuestSandboxState,
): GuestSandboxState {
  const next = updater(loadGuestState());
  saveGuestState(next);
  return next;
}

export function clearGuestState(): void {
  try {
    localStorage.removeItem(GUEST_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export function isDemoModeActive(): boolean {
  return loadGuestState().demoMode;
}

export function hasLiveGuestHint(): boolean {
  try {
    return localStorage.getItem(LIVE_GUEST_HINT_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

export function setLiveGuestHint(): void {
  try {
    localStorage.setItem(LIVE_GUEST_HINT_STORAGE_KEY, '1');
  } catch {
    // Ignore storage errors
  }
}

export function clearLiveGuestHint(): void {
  try {
    localStorage.removeItem(LIVE_GUEST_HINT_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export function nextGuestNegativeId(existing: Array<{ id: number }>): number {
  let minId = 0;
  for (const item of existing) {
    if (item.id < minId) {
      minId = item.id;
    }
  }
  return minId - 1;
}

export function clampFontSizePx(size: number): number {
  if (!Number.isFinite(size)) {
    return DEFAULT_FONT_SIZE_PX;
  }
  return Math.min(MAX_FONT_SIZE_PX, Math.max(MIN_FONT_SIZE_PX, Math.round(size)));
}

export function loadFontSizePx(): number {
  try {
    const raw = localStorage.getItem(FONT_SIZE_STORAGE_KEY);
    if (!raw) {
      return DEFAULT_FONT_SIZE_PX;
    }
    return clampFontSizePx(Number(raw));
  } catch {
    return DEFAULT_FONT_SIZE_PX;
  }
}

export function saveFontSizePx(size: number): number {
  const clamped = clampFontSizePx(size);
  try {
    localStorage.setItem(FONT_SIZE_STORAGE_KEY, String(clamped));
  } catch {
    // Ignore storage errors
  }
  if (typeof document !== 'undefined') {
    document.documentElement.style.setProperty(
      '--reading-font-size',
      `${clamped}px`,
    );
  }
  return clamped;
}

export function loadOfflineFeedCache(): OfflineFeedCache | null {
  try {
    const raw = localStorage.getItem(FEED_CACHE_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed) || !Array.isArray(parsed.items)) {
      return null;
    }
    return {
      updatedAt:
        typeof parsed.updatedAt === 'string'
          ? parsed.updatedAt
          : new Date().toISOString(),
      items: parsed.items as FeedItemListItem[],
    };
  } catch {
    return null;
  }
}

export function saveOfflineFeedCache(items: FeedItemListItem[]): void {
  try {
    const payload: OfflineFeedCache = {
      updatedAt: new Date().toISOString(),
      items: items.slice(0, 40),
    };
    localStorage.setItem(FEED_CACHE_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // Ignore storage errors
  }
}

export function clearOfflineFeedCache(): void {
  try {
    localStorage.removeItem(FEED_CACHE_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}
