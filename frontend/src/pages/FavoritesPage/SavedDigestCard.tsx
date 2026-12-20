import { Bookmark } from 'lucide-react';
import { BookmarkButton } from '@/components/BookmarkButton/BookmarkButton';
import { Card } from '@/components/ui/card';
import type { DigestListItem } from '@/types/api';
import { formatRelativeTime } from '@/utils/formatTime';

export interface SavedDigestCardProps {
  digest: DigestListItem;
  onOpen: (digestId: number) => void;
  onRemoveBookmark: () => void;
}

export function SavedDigestCard({
  digest,
  onOpen,
  onRemoveBookmark,
}: SavedDigestCardProps) {
  const displayTitle =
    digest.display_title?.trim() || digest.title?.trim() || 'Дайджест';

  return (
    <article>
      <Card
        role="button"
        tabIndex={0}
        onClick={() => onOpen(digest.id)}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget) return;
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            onOpen(digest.id);
          }
        }}
        className="cursor-pointer gap-2.5 rounded-card border-border-default bg-surface-card p-4 shadow-card transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
      >
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex min-w-0 items-center gap-1.5 rounded-full border border-accent-favorite bg-accent-favorite-soft px-2.5 py-0.5 text-caption-medium text-accent-favorite-text">
            <Bookmark className="size-3.5 shrink-0" strokeWidth={2} fill="currentColor" aria-hidden="true" />
            <span className="truncate">
              {digest.type === 'topic' && digest.topic
                ? `Дайджест · ${digest.topic}`
                : 'Дайджест'}
            </span>
          </span>
          <BookmarkButton active onToggle={onRemoveBookmark} />
        </div>

        <h3 className="m-0 line-clamp-2 text-h3 text-text-primary">
          {displayTitle}
        </h3>

        {(digest.teaser || digest.preview) && (
          <p className="m-0 line-clamp-2 text-body text-text-secondary">
            {digest.teaser || digest.preview}
          </p>
        )}

        <div className="flex items-center justify-between gap-2 pt-0.5 text-caption text-text-muted">
          <span>{Math.max(1, digest.reading_time_minutes)} мин чтения</span>
          <span>{formatRelativeTime(digest.created_at)}</span>
        </div>
      </Card>
    </article>
  );
}
