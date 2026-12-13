export type SourceType =
  | 'telegram'
  | 'website'
  | 'rss'
  | 'habr'
  | 'youtube'
  | 'reddit';

export type FeedbackType = 'interested' | 'not_interested';

export type TargetType = 'feed_item' | 'cluster';

export interface LoginRequest {
  email: string;
  password: string;
}

export interface LoginResponse {
  token: string;
  token_type: string;
  user_id: number;
  email: string;
}

export interface CurrentUserResponse {
  user_id: number;
  email: string;
}

export interface SourceBrief {
  id: number;
  name: string;
  type: SourceType;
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
}

export interface FavoriteCreateRequest {
  target_type: TargetType;
  target_id: number;
  note?: string | null;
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
  created_at: string;
  items: FeedItemListItem[];
}

export interface DigestCreateRequest {
  user_id: number;
  type?: DigestType;
  topic?: string | null;
  period_hours?: number | null;
  max_items?: number | null;
}

export interface DigestToggleFavoriteResponse {
  id: number;
  is_favorite: boolean;
  message: string;
}

export interface UserSession {
  userId: number;
  email: string;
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
