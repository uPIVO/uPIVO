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
}

export interface FeedItemListItem {
  id: number;
  title: string;
  summary: string;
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
}

export interface FavoriteCreateRequest {
  target_type: TargetType;
  target_id: number;
  note?: string | null;
}

export interface FavoriteItemResponse {
  id: number;
  user_id: number;
  target_type: TargetType;
  target_id: number;
  feed_item_id: number | null;
  cluster_id: number | null;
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

export interface UserSession {
  token: string;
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
