import type { KeyboardEvent } from 'react';
import { Card } from '@/components/ui/card';
import type { FeedItemListItem, FeedbackType } from '@/types/api';
import { formatRelativeTime } from '@/utils/formatTime';
import { BookmarkButton } from '../BookmarkButton/BookmarkButton';
import { ReactionBar } from '../ReactionBar/ReactionBar';
import { SafeMarkdownText } from '../SafeMarkdownText/SafeMarkdownText';
import { SourceBadge } from '../SourceBadge/SourceBadge';

export interface FeedCardProps {
  item: FeedItemListItem;
  bookmarked: boolean;
  reaction?: FeedbackType;
  onOpen: (itemId: number) => void;
  onToggleBookmark: () => void;
  onReact: (reaction: FeedbackType) => void;
}

export function FeedCard({
  item,
  bookmarked,
  reaction,
  onOpen,
  onToggleBookmark,
  onReact,
}: FeedCardProps) {
  const handleKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.target !== event.currentTarget) {
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onOpen(item.id);
    }
  };

  return (
    <article>
      <Card
        className="cursor-pointer gap-3 rounded-card border-border bg-card px-4 pt-4 pb-3 shadow-card transition-colors hover:border-border-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        onClick={() => onOpen(item.id)}
        onKeyDown={handleKeyDown}
        tabIndex={0}
        role="button"
        aria-label={item.title}
      >
        <div className="flex min-h-11 items-center justify-between gap-2">
          <div className="min-w-0 flex-1">
            <SourceBadge
              isCluster={item.is_cluster}
              itemsCount={item.items_count}
              sourceName={item.source.name}
              sourceType={item.source.type}
            />
          </div>
          <BookmarkButton active={bookmarked} onToggle={onToggleBookmark} />
        </div>

        <h2 className="m-0 break-words text-base leading-6 font-semibold tracking-normal text-foreground">
          {item.title}
        </h2>

        {item.summary && (
          <p className="m-0 line-clamp-3 break-words text-sm leading-5 font-normal tracking-normal text-zinc-600">
            <SafeMarkdownText text={item.summary} inline />
          </p>
        )}

        <div className="border-t border-border pt-3">
          <ReactionBar
            leftSlot={
              <span className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
                <span>{formatRelativeTime(item.published_at)}</span>
                <span className="text-muted-foreground/70" aria-hidden="true">
                  ·
                </span>
                <span className="font-medium text-foreground">
                  Читать разбор →
                </span>
              </span>
            }
            reaction={reaction}
            onReact={onReact}
          />
        </div>
      </Card>
    </article>
  );
}
