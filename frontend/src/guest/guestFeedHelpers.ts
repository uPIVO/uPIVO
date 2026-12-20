import type { FilterSourceOption } from '@/components/overlays';
import type {
  FeedItemListItem,
  FeedbackType,
  SourceType,
  TargetType,
} from '@/types/api';
import { DEMO_FEED_ITEMS } from './demoData';
import {
  loadGuestState,
  updateGuestState,
  type GuestSandboxState,
} from './guestStorage';

export function makeTargetKey(
  targetType: TargetType,
  targetId: number,
): string {
  return `${targetType}:${targetId}`;
}

export function getGuestFeedHydration(state: GuestSandboxState = loadGuestState()) {
  const bookmarkedKeys: Record<string, boolean> = {};
  for (const bookmark of state.bookmarks) {
    if (bookmark.targetType === 'feed_item' || bookmark.targetType === 'cluster') {
      bookmarkedKeys[makeTargetKey(bookmark.targetType, bookmark.targetId)] = true;
    }
  }

  const hiddenIds: Record<string, boolean> = {};
  for (const key of state.hiddenKeys) {
    hiddenIds[key] = true;
  }

  return {
    bookmarkedKeys,
    reactionsByKey: { ...state.reactions },
    hiddenIds,
  };
}

export function getGuestFilterSources(): FilterSourceOption[] {
  const byId = new Map<number, FilterSourceOption>();
  for (const item of DEMO_FEED_ITEMS) {
    if (!byId.has(item.source.id)) {
      byId.set(item.source.id, {
        id: item.source.id,
        name: item.source.name,
        type: item.source.type,
      });
    }
    for (const related of item.related_sources) {
      if (!byId.has(related.id)) {
        byId.set(related.id, {
          id: related.id,
          name: related.name,
          type: related.type,
        });
      }
    }
  }
  return Array.from(byId.values());
}

export function filterGuestFeedItems(
  items: FeedItemListItem[],
  query: string,
  sourceTypes: SourceType[],
  sourceIds: number[],
): FeedItemListItem[] {
  const normalizedQuery = query.trim().toLowerCase();
  const typeSet = new Set(sourceTypes);
  const idSet = new Set(sourceIds);

  return items.filter((item) => {
    if (typeSet.size > 0) {
      const matchesType =
        typeSet.has(item.source.type) ||
        item.related_sources.some((src) => typeSet.has(src.type));
      if (!matchesType) {
        return false;
      }
    }

    if (idSet.size > 0) {
      const matchesId =
        idSet.has(item.source.id) ||
        item.related_sources.some((src) => idSet.has(src.id));
      if (!matchesId) {
        return false;
      }
    }

    if (normalizedQuery) {
      const haystack = [
        item.title,
        item.summary,
        item.source.name,
        item.author ?? '',
        ...item.related_sources.map((src) => src.name),
      ]
        .join(' ')
        .toLowerCase();
      if (!haystack.includes(normalizedQuery)) {
        return false;
      }
    }

    return true;
  });
}

export function getGuestBookmarkFolderId(
  targetType: TargetType,
  targetId: number,
): number | null {
  const state = loadGuestState();
  const found = state.bookmarks.find(
    (b) => b.targetType === targetType && b.targetId === targetId,
  );
  return found ? found.folderId : null;
}

export function upsertGuestBookmark(
  targetType: TargetType,
  targetId: number,
  folderId: number | null,
): void {
  updateGuestState((current) => {
    const filtered = current.bookmarks.filter(
      (b) => !(b.targetType === targetType && b.targetId === targetId),
    );
    return {
      ...current,
      bookmarks: [
        {
          targetType,
          targetId,
          folderId,
          createdAt: new Date().toISOString(),
        },
        ...filtered,
      ],
    };
  });
}

export function removeGuestBookmark(
  targetType: TargetType,
  targetId: number,
): number | null {
  let previousFolderId: number | null = null;
  updateGuestState((current) => {
    const existing = current.bookmarks.find(
      (b) => b.targetType === targetType && b.targetId === targetId,
    );
    previousFolderId = existing ? existing.folderId : null;
    return {
      ...current,
      bookmarks: current.bookmarks.filter(
        (b) => !(b.targetType === targetType && b.targetId === targetId),
      ),
    };
  });
  return previousFolderId;
}

export function setGuestReaction(
  targetType: TargetType,
  targetId: number,
  reaction: FeedbackType | undefined,
  hideWhenNotInterested: boolean,
): void {
  const key = makeTargetKey(targetType, targetId);
  updateGuestState((current) => {
    const nextReactions = { ...current.reactions };
    if (reaction === undefined) {
      delete nextReactions[key];
    } else {
      nextReactions[key] = reaction;
    }

    const nextHidden = new Set(current.hiddenKeys);
    if (hideWhenNotInterested && reaction === 'not_interested') {
      nextHidden.add(key);
    } else if (reaction !== 'not_interested') {
      nextHidden.delete(key);
    }

    return {
      ...current,
      reactions: nextReactions,
      hiddenKeys: Array.from(nextHidden),
    };
  });
}
