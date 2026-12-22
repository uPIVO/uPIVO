import type {
  EnrichmentMediaStatus,
  EnrichmentOpinionStatus,
  FeedItemDetail,
  FeedItemListItem,
  InitialRunReasonCode,
  InitialRunStatus,
  PaginatedFeedResponse,
  SourceType,
  TargetType,
} from '../types/api';
import { apiRequest } from './client';

export type FeedStreamRunKind = 'onboarding' | 'manual';

export interface FeedStreamProgress {
  sources_total: number;
  sources_processed: number;
  sources_failed: number;
  items_collected: number;
  items_analyzed: number;
  items_reused: number;
}

export type FeedStreamIdentity =
  | {
      run_kind: 'onboarding';
      run_id: number | null;
      generation: number;
    }
  | {
      run_kind: 'manual';
      run_id: number;
      generation: number | null;
    };

export type FeedStreamCardReadyEvent = FeedStreamIdentity & {
  card: FeedItemListItem;
  progress: FeedStreamProgress;
};

export type FeedStreamRunStatusEvent = FeedStreamIdentity &
  FeedStreamProgress & {
    status: InitialRunStatus;
    is_active: boolean;
    reason_code: InitialRunReasonCode | null;
  };

export interface ItemEnrichedEvent {
  kind: TargetType;
  unit_id: number;
  media: EnrichmentMediaStatus;
  opinion: EnrichmentOpinionStatus;
  images_count: number;
  has_opinion: boolean;
  updated_at: string;
}

export interface FeedStreamHandlers {
  onOpen?: () => void;
  onCardReady?: (event: FeedStreamCardReadyEvent) => void;
  onRunStatus?: (event: FeedStreamRunStatusEvent) => void;
  onError?: (event: Event) => void;
}

export interface ItemEnrichmentHandlers {
  onOpen?: () => void;
  onItemEnriched?: (event: ItemEnrichedEvent) => void;
  onError?: (event: Event) => void;
}

const VALID_TARGET_TYPES: ReadonlySet<string> = new Set(['feed_item', 'cluster']);
const VALID_MEDIA_STATUSES: ReadonlySet<string> = new Set([
  'idle',
  'pending',
  'completed',
  'failed',
]);
const VALID_OPINION_STATUSES: ReadonlySet<string> = new Set([
  'idle',
  'pending',
  'completed',
  'not_applicable',
  'failed',
]);
const VALID_RUN_STATUSES: ReadonlySet<string> = new Set([
  'not_started',
  'queued',
  'running',
  'completed',
  'completed_with_warnings',
  'skipped',
  'failed',
]);

function parseJsonRecord(raw: unknown): Record<string, unknown> | null {
  if (typeof raw !== 'string') {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
      return null;
    }
    return parsed as Record<string, unknown>;
  } catch {
    return null;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isNullableFiniteNumber(value: unknown): value is number | null {
  return value === null || isFiniteNumber(value);
}

function hasValidFeedStreamIdentity(value: Record<string, unknown>): boolean {
  if (value.run_kind === 'onboarding') {
    return (
      isFiniteNumber(value.generation) && isNullableFiniteNumber(value.run_id)
    );
  }
  if (value.run_kind === 'manual') {
    return (
      isFiniteNumber(value.run_id) && isNullableFiniteNumber(value.generation)
    );
  }
  return false;
}

function isFeedStreamProgress(value: unknown): value is FeedStreamProgress {
  if (!isRecord(value)) {
    return false;
  }
  return (
    isFiniteNumber(value.sources_total) &&
    isFiniteNumber(value.sources_processed) &&
    isFiniteNumber(value.sources_failed) &&
    isFiniteNumber(value.items_collected) &&
    isFiniteNumber(value.items_analyzed) &&
    isFiniteNumber(value.items_reused)
  );
}

function isFeedItemListItem(value: unknown): value is FeedItemListItem {
  if (!isRecord(value)) {
    return false;
  }
  return (
    isFiniteNumber(value.id) &&
    typeof value.title === 'string' &&
    typeof value.summary === 'string' &&
    isRecord(value.source) &&
    isFiniteNumber(value.source.id) &&
    typeof value.source.name === 'string' &&
    typeof value.source.type === 'string' &&
    typeof value.original_url === 'string' &&
    typeof value.is_cluster === 'boolean' &&
    (value.cluster_id === null || isFiniteNumber(value.cluster_id)) &&
    isFiniteNumber(value.items_count) &&
    Array.isArray(value.related_sources)
  );
}

function isFeedStreamCardReadyEvent(
  value: unknown,
): value is FeedStreamCardReadyEvent {
  if (!isRecord(value)) {
    return false;
  }
  return (
    hasValidFeedStreamIdentity(value) &&
    isFeedItemListItem(value.card) &&
    isFeedStreamProgress(value.progress)
  );
}

function isFeedStreamRunStatusEvent(
  value: unknown,
): value is FeedStreamRunStatusEvent {
  if (!isRecord(value)) {
    return false;
  }
  return (
    hasValidFeedStreamIdentity(value) &&
    typeof value.status === 'string' &&
    VALID_RUN_STATUSES.has(value.status) &&
    typeof value.is_active === 'boolean' &&
    (value.reason_code === null || typeof value.reason_code === 'string') &&
    isFeedStreamProgress(value)
  );
}

function isItemEnrichedEvent(value: unknown): value is ItemEnrichedEvent {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.kind === 'string' &&
    VALID_TARGET_TYPES.has(value.kind) &&
    isFiniteNumber(value.unit_id) &&
    typeof value.media === 'string' &&
    VALID_MEDIA_STATUSES.has(value.media) &&
    typeof value.opinion === 'string' &&
    VALID_OPINION_STATUSES.has(value.opinion) &&
    isFiniteNumber(value.images_count) &&
    typeof value.has_opinion === 'boolean' &&
    typeof value.updated_at === 'string'
  );
}

export interface FetchFeedParams {
  userId: number;
  q?: string;
  sourceTypes?: SourceType[];
  sourceIds?: number[];
  topic?: string;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

export function fetchFeed(
  params: FetchFeedParams,
): Promise<PaginatedFeedResponse> {
  const query = new URLSearchParams({
    user_id: String(params.userId),
    limit: String(params.limit ?? 20),
    offset: String(params.offset ?? 0),
  });
  const trimmedQ = params.q?.trim();
  if (trimmedQ) {
    query.set('q', trimmedQ);
  }
  if (params.sourceTypes) {
    for (const sourceType of params.sourceTypes) {
      query.append('source_type', sourceType);
    }
  }
  if (params.sourceIds) {
    for (const sourceId of params.sourceIds) {
      query.append('source_id', String(sourceId));
    }
  }
  const trimmedTopic = params.topic?.trim();
  if (trimmedTopic) {
    query.set('topic', trimmedTopic);
  }
  return apiRequest<PaginatedFeedResponse>(`/api/feed?${query.toString()}`, {
    signal: params.signal,
  });
}

export function fetchFeedItemDetail(
  itemId: number,
  userId: number,
  signal?: AbortSignal,
): Promise<FeedItemDetail> {
  const query = new URLSearchParams({
    user_id: String(userId),
  });
  return apiRequest<FeedItemDetail>(`/api/feed/${itemId}?${query.toString()}`, {
    signal,
  });
}

export function subscribeFeedStream(handlers: FeedStreamHandlers): () => void {
  if (typeof EventSource === 'undefined') {
    handlers.onError?.(new Event('error'));
    return () => {};
  }

  const source = new EventSource('/api/feed/stream', { withCredentials: true });
  let closed = false;

  const handleOpen = () => {
    if (!closed) {
      handlers.onOpen?.();
    }
  };

  const handleCardReady = (event: Event) => {
    if (closed || !('data' in event)) {
      return;
    }
    const parsed = parseJsonRecord((event as MessageEvent<unknown>).data);
    if (parsed && isFeedStreamCardReadyEvent(parsed)) {
      handlers.onCardReady?.(parsed);
    }
  };

  const handleRunStatus = (event: Event) => {
    if (closed || !('data' in event)) {
      return;
    }
    const parsed = parseJsonRecord((event as MessageEvent<unknown>).data);
    if (parsed && isFeedStreamRunStatusEvent(parsed)) {
      handlers.onRunStatus?.(parsed);
    }
  };

  const handleError = (event: Event) => {
    if (!closed) {
      handlers.onError?.(event);
    }
  };

  source.addEventListener('open', handleOpen);
  source.addEventListener('card_ready', handleCardReady);
  source.addEventListener('run_status', handleRunStatus);
  source.addEventListener('error', handleError);

  return () => {
    if (closed) {
      return;
    }
    closed = true;
    source.removeEventListener('open', handleOpen);
    source.removeEventListener('card_ready', handleCardReady);
    source.removeEventListener('run_status', handleRunStatus);
    source.removeEventListener('error', handleError);
    source.close();
  };
}

export function subscribeItemEnrichment(
  itemId: number,
  handlers: ItemEnrichmentHandlers,
): () => void {
  if (typeof EventSource === 'undefined') {
    handlers.onError?.(new Event('error'));
    return () => {};
  }

  const source = new EventSource(`/api/feed/${itemId}/events`, {
    withCredentials: true,
  });
  let closed = false;

  const handleOpen = () => {
    if (!closed) {
      handlers.onOpen?.();
    }
  };

  const handleItemEnriched = (event: Event) => {
    if (closed || !('data' in event)) {
      return;
    }
    const parsed = parseJsonRecord((event as MessageEvent<unknown>).data);
    if (parsed && isItemEnrichedEvent(parsed)) {
      handlers.onItemEnriched?.(parsed);
    }
  };

  const handleError = (event: Event) => {
    if (!closed) {
      handlers.onError?.(event);
    }
  };

  source.addEventListener('open', handleOpen);
  source.addEventListener('item_enriched', handleItemEnriched);
  source.addEventListener('error', handleError);

  return () => {
    if (closed) {
      return;
    }
    closed = true;
    source.removeEventListener('open', handleOpen);
    source.removeEventListener('item_enriched', handleItemEnriched);
    source.removeEventListener('error', handleError);
    source.close();
  };
}
