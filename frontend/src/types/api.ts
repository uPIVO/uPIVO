export type SourceType =
  | 'telegram'
  | 'website'
  | 'rss'
  | 'habr'
  | 'youtube'
  | 'reddit';

export const SUPPORTED_PLATFORMS = [
  'telegram',
  'habr',
  'reddit',
  'youtube',
] as const;

export type SupportedPlatform = (typeof SUPPORTED_PLATFORMS)[number];

export type SourceStatus = 'active' | 'syncing' | 'error' | 'disabled';

export type FeedbackType = 'interested' | 'not_interested';

export type TargetType = 'feed_item' | 'cluster';

export type FavoriteTargetType = TargetType | 'digest';

export interface RegisterRequest {
  email: string;
  password: string;
  sources?: SourceAttachRequest[];
  interests?: InterestCreateRequest[];
  complete_onboarding?: boolean;
}

export interface RegisteredUserResponse {
  id: number;
  email: string;
  created_at: string;
  token?: string | null;
  token_type?: string | null;
  is_guest?: boolean;
  initial_run?: InitialRunStatusResponse | null;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface LoginResponse {
  token: string;
  token_type: string;
  user_id: number;
  email: string;
  is_guest?: boolean;
}

export interface CurrentUserResponse {
  user_id: number;
  email: string | null;
  is_guest: boolean;
  guest_unrestricted_mode?: boolean;
}

export interface ChangePasswordRequest {
  current_password: string;
  new_password: string;
}

export interface SourceBrief {
  id: number;
  name: string;
  type: SourceType;
}

export interface SourcePreviewRequest {
  url: string;
}

export interface SourcePreviewResponse {
  platform: SupportedPlatform;
  canonical_url: string;
  external_id: string | null;
  name: string;
  existing_source_id: number | null;
}

export interface SourceAttachRequest {
  type: SupportedPlatform;
  url: string;
  name?: string | null;
}

export interface SourceUpdateRequest {
  enabled?: boolean;
  url?: string;
  name?: string;
}

export const SOURCE_CONFLICT_CODES = {
  ALREADY_SUBSCRIBED: 'source_already_subscribed',
  ALREADY_EXISTS_DISABLED: 'source_already_exists_disabled',
  QUOTA_EXCEEDED: 'SOURCE_QUOTA_EXCEEDED',
} as const;

export type SourceConflictCode =
  (typeof SOURCE_CONFLICT_CODES)[keyof typeof SOURCE_CONFLICT_CODES];

export interface ImportCandidate {
  platform: SupportedPlatform;
  external_id: string;
  canonical_url: string;
  title: string;
  subtitle: string | null;
  avatar_url: string | null;
  subscribers_count: number | null;
  category: string | null;
  already_added: boolean;
  existing_source_id: number | null;
  candidate_token: string;
}

export interface SourceCatalogCategory {
  slug: string;
  title: string;
}

export interface SourceCatalogResponse {
  platform: SupportedPlatform;
  categories: SourceCatalogCategory[];
  items: ImportCandidate[];
}

export interface SourceSearchResponse {
  platform: SupportedPlatform;
  query: string;
  items: ImportCandidate[];
  degraded?: boolean;
  message?: string | null;
}

export interface TelegramFolderRequest {
  url: string;
}

export interface TelegramFolderResponse {
  folder_title: string;
  candidates: ImportCandidate[];
  skipped_non_channel_count: number;
}

export interface SourceQuotaResponse {
  active_count: number;
  max_active: number;
  remaining: number;
}

export interface SourceBatchSyncRequest {
  attach_tokens: string[];
  detach_source_ids: number[];
}

export interface SourceBatchSyncResponse {
  attached: SourceLinkResponse[];
  detached_ids: number[];
  skipped_existing: number;
  active_count: number;
  max_active: number;
}

export const SOURCE_IMPORT_ERROR_CODES = {
  GUEST_NOT_ALLOWED: 'GUEST_NOT_ALLOWED',
} as const;

export type AccountImportPlatform = 'youtube' | 'reddit';

export type OAuthReturnTo = '/onboarding/sources' | '/sources';

export interface SourceImportCapabilities {
  youtube_oauth: boolean;
  reddit_oauth: boolean;
  telegram_mtproto: boolean;
}

export interface OAuthStartRequest {
  return_to: OAuthReturnTo;
}

export interface OAuthStartResponse {
  authorize_url: string;
}

export interface OAuthCompleteRequest {
  code: string;
  state: string;
}

export interface OAuthCompleteResponse {
  import_session_id: string;
  return_to: OAuthReturnTo;
}

export interface TelegramImportStartRequest {
  phone: string;
}

export interface TelegramImportStartResponse {
  handshake_id: string;
}

export interface TelegramImportVerifyCodeRequest {
  handshake_id: string;
  phone: string;
  code: string;
}

export interface TelegramImportVerifyPasswordRequest {
  handshake_id: string;
  password: string;
}

export interface TelegramImportCancelRequest {
  handshake_id: string;
}

export type TelegramImportVerifyResponse =
  | {
      status: 'completed';
      import_session_id: string;
      channels_count: number;
      skipped_non_channel_count: number;
      session_logged_out?: boolean | null;
    }
  | {
      status: 'password_required';
      password_hint: string | null;
    };

export interface ImportSessionResponse {
  platform: SupportedPlatform;
  candidates: ImportCandidate[];
  skipped_count: number;
  expires_in_seconds: number;
  truncated?: boolean;
}

export interface StructuredErrorPayload {
  detail?: unknown;
  code?: string;
  existing_source_id?: number;
  existing_enabled?: boolean;
  retry_after_seconds?: number;
}

export interface SourceLinkResponse {
  id: number;
  user_id: number;
  source_id: number;
  enabled: boolean;
  type: SourceType;
  name: string;
  canonical_url: string;
  external_id: string | null;
  created_at: string;
  status?: SourceStatus;
  last_synced_at?: string | null;
  error_reason?: string | null;
}

export interface InterestCreateRequest {
  text: string;
}

export interface InterestUpdateRequest {
  text: string;
}

export interface InterestResponse {
  id: number;
  user_id: number;
  text: string;
  created_at: string;
  updated_at: string | null;
}

export type InterestsRecalculationStatus =
  | 'idle'
  | 'queued'
  | 'running'
  | 'completed'
  | 'completed_with_warnings'
  | 'failed'
  | 'rate_limited';

export interface InterestsRecalculationStatusResponse {
  status: InterestsRecalculationStatus;
  generation: number;
  total_units: number;
  processed_units: number;
  failed_units: number;
  retry_after_seconds: number | null;
  message: string | null;
  updated_at: string;
}

export interface InterestReplaceRequest {
  interests: InterestCreateRequest[];
}

export interface InterestReplaceResponse {
  interests: InterestResponse[];
  recalculation: InterestsRecalculationStatusResponse;
}

export interface FolderCreateRequest {
  name: string;
  parent_id?: number | null;
}

export interface FolderUpdateRequest {
  name?: string;
}

export interface FolderResponse {
  id: number;
  user_id: number;
  name: string;
  parent_id: number | null;
  feed_item_ids: number[];
  created_at: string;
  updated_at: string | null;
}

export interface FeedItemImage {
  id: number;
  url: string;
  mime_type: string;
  width: number | null;
  height: number | null;
  is_primary: boolean;
  position: number;
  caption?: string | null;
}

export interface CommunityOpinion {
  summary: string;
  comment_count: number;
  generated_at: string;
}

export interface SourceComment {
  id: number;
  external_id: string;
  parent_external_id: string | null;
  reply_depth: number;
  author_label: string | null;
  body_text: string;
  score: number | null;
  selection_bucket: string;
  published_at: string | null;
}

export interface FeedItemListItem {
  id: number;
  title: string;
  summary: string;
  author?: string | null;
  published_at: string | null;
  source: SourceBrief;
  original_url: string;
  is_cluster: boolean;
  cluster_id: number | null;
  items_count: number;
  related_sources: SourceBrief[];
  preview_image: FeedItemImage | null;
}

export interface PaginatedFeedResponse {
  items: FeedItemListItem[];
  total: number;
  limit: number;
  offset: number;
}

export type EnrichmentMediaStatus =
  | 'idle'
  | 'pending'
  | 'completed'
  | 'failed';

export type EnrichmentOpinionStatus =
  | 'idle'
  | 'pending'
  | 'completed'
  | 'not_applicable'
  | 'failed';

export interface FeedItemEnrichmentStatus {
  media: EnrichmentMediaStatus;
  opinion: EnrichmentOpinionStatus;
}

export interface FeedItemDetail {
  id: number;
  title: string;
  summary: string | null;
  deep_summary?: string | null;
  body_text: string;
  author: string | null;
  published_at: string | null;
  original_url: string;
  source: SourceBrief;
  tags: string[];
  extracted_entities: Record<string, unknown> | null;
  is_cluster: boolean;
  cluster_id: number | null;
  items_count: number;
  related_items: FeedItemListItem[];
  images: FeedItemImage[];
  community_opinion?: CommunityOpinion | null;
  comments?: SourceComment[];
  enrichment?: FeedItemEnrichmentStatus;
}

export interface FavoriteCreateRequest {
  target_type: TargetType;
  target_id: number;
  folder_id?: number | null;
}

export interface FavoriteUpdateRequest {
  folder_id?: number | null;
}

export interface FavoriteItemResponse {
  id: number;
  user_id: number;
  target_type: TargetType;
  target_id: number;
  feed_item_id: number | null;
  cluster_id: number | null;
  folder_id?: number | null;
  folder_name?: string | null;
  note: string | null;
  created_at: string;
  card: FeedItemListItem;
}

export interface PaginatedFavoritesResponse {
  items: FavoriteItemResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface FeedbackResponse {
  id: number;
  user_id: number;
  kind: TargetType;
  unit_id: number;
  reaction: FeedbackType;
  created_at: string;
  updated_at: string | null;
}

export type DigestType = 'general' | 'topic';

export interface DigestSourceLink {
  name: string;
  url: string;
}

export interface DigestStoryBlock {
  order: number;
  title: string;
  body: string;
  sources: DigestSourceLink[];
  item_id: number | null;
}

export interface DigestListItem {
  id: number;
  user_id: number;
  type: DigestType;
  title: string;
  display_title: string;
  topic: string | null;
  preview: string;
  teaser: string;
  reading_time_minutes: number;
  period_start: string;
  period_end: string;
  items_count: number;
  is_favorite: boolean;
  folder_id?: number | null;
  created_at: string;
}

export interface DigestDetailResponse {
  id: number;
  user_id: number;
  type: DigestType;
  title: string;
  display_title: string;
  topic: string | null;
  summary_text: string;
  reading_time_minutes: number;
  main_story: DigestStoryBlock | null;
  other_stories: DigestStoryBlock[];
  period_start: string;
  period_end: string;
  items_count: number;
  is_favorite: boolean;
  folder_id?: number | null;
  created_at: string;
  items: FeedItemListItem[];
}

export interface DigestCreateRequest {
  user_id: number;
  type?: DigestType;
  topic?: string | null;
  period_hours?: number | null;
  max_items?: number | null;
  source_ids?: number[] | null;
}

export interface DigestSettingsResponse {
  user_id: number;
  period_hours: number;
  max_items: number;
  default_type: DigestType;
  schedule_time: string;
  source_ids: number[] | null;
  updated_at: string | null;
}

export interface DigestSettingsUpdateRequest {
  period_hours?: number;
  max_items?: number;
  default_type?: DigestType;
  schedule_time?: string;
  source_ids?: number[] | null;
}

export interface DigestToggleFavoriteRequest {
  is_favorite?: boolean;
  folder_id?: number | null;
}

export interface DigestToggleFavoriteResponse {
  id: number;
  is_favorite: boolean;
  folder_id?: number | null;
  message: string;
}

export interface UserSession {
  userId: number;
  email: string | null;
  isGuest: boolean;
  guestUnrestrictedMode?: boolean;
}

export interface GuestOnboardingCompleteRequest {
  client_key: string;
  sources: SourceAttachRequest[];
  interests: InterestCreateRequest[];
}

export interface GuestOnboardingCompleteResponse {
  user_id: number;
  is_guest: boolean;
  guest_unrestricted_mode?: boolean;
  token: string;
  token_type: string;
  initial_run: InitialRunStatusResponse;
}

export type InitialRunStatus =
  | 'not_started'
  | 'queued'
  | 'running'
  | 'completed'
  | 'completed_with_warnings'
  | 'skipped'
  | 'failed';

export type InitialRunReasonCode =
  | 'no_active_sources'
  | 'waiting_for_lock'
  | 'partial_source_failure'
  | 'partial_ai_failure'
  | 'partial_enrichment_failure'
  | 'all_sources_failed'
  | 'ai_provider_failed'
  | 'lock_busy_exhausted'
  | 'lock_lost'
  | 'stalled_timeout'
  | 'dispatch_failed'
  | 'internal_error';

export interface InitialRunStatusResponse {
  status: InitialRunStatus;
  is_active: boolean;
  generation: number;
  sources_total: number;
  sources_processed: number;
  sources_failed: number;
  items_collected: number;
  items_analyzed: number;
  items_reused: number;
  reason_code: InitialRunReasonCode | null;
  message: string | null;
  can_retry: boolean;
  manual_retries_used: number;
  manual_retries_remaining: number;
  queued_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  updated_at: string | null;
}

export function getTargetRef(item: {
  id: number;
  is_cluster: boolean;
  cluster_id: number | null;
}): { targetType: TargetType; targetId: number; targetKey: string } {
  if (item.is_cluster && item.cluster_id !== null) {
    return {
      targetType: 'cluster',
      targetId: item.cluster_id,
      targetKey: `cluster:${item.cluster_id}`,
    };
  }
  return {
    targetType: 'feed_item',
    targetId: item.id,
    targetKey: `feed_item:${item.id}`,
  };
}
