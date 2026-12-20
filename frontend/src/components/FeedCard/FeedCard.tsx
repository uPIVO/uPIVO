import type { KeyboardEvent } from 'react';
import { Undo2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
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
  hidden?: boolean;
  onOpen: (itemId: number) => void;
  onToggleBookmark: () => void;
  onReact: (reaction: FeedbackType) => void;
  onUndoHide?: () => void;
}

const MAX_SUMMARY_LENGTH = 250;

function truncateSummary(summary: string): string {
  const trimmed = summary.trim();
  if (trimmed.length <= MAX_SUMMARY_LENGTH) {
    return trimmed;
  }
  const slice = trimmed.slice(0, MAX_SUMMARY_LENGTH);
  const lastSpace = slice.lastIndexOf(' ');
  const candidate = lastSpace > 160 ? slice.slice(0, lastSpace) : slice;
  // Avoid cutting inside an unclosed inline markdown delimiter when truncating.
  const evenStars = candidate.split('**').length % 2 === 1;
  const evenTicks = candidate.split('`').length % 2 === 1;
  const safe =
    !evenStars || !evenTicks
      ? candidate.replace(/\*\*/g, '').replace(/`/g, '')
      : candidate;
  return `${safe.replace(/[,.;:!?—–-]+$/, '').trim()}…`;
}

export function FeedCard({
  item,
  bookmarked,
  reaction,
  hidden = false,
  onOpen,
  onToggleBookmark,
  onReact,
  onUndoHide,
}: FeedCardProps) {
  const displayTitle = item.title?.trim() || 'Без названия';

  if (hidden) {
    return (
      <article>
        <Card className="flex-row items-center justify-between gap-3 rounded-card border-border-default bg-surface-subtle px-4 py-3.5 shadow-none">
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <p className="m-0 text-body-semibold text-text-primary">
              Скрыто из вашей ленты
            </p>
            <p className="m-0 text-ui text-text-secondary">
              Учтём это и будем реже показывать похожие темы
            </p>
          </div>
          {onUndoHide && (
            <Button
              type="button"
              variant="outline"
              className="h-11 min-h-11 shrink-0 rounded-input border-border-default bg-surface-elevated px-3 text-ui-medium text-action-primary shadow-none hover:bg-action-primary-soft"
              onClick={onUndoHide}
            >
              <Undo2 className="size-4" strokeWidth={1.8} aria-hidden="true" />
              <span>Отменить</span>
            </Button>
          )}
        </Card>
      </article>
    );
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.target !== event.currentTarget) {
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onOpen(item.id);
    }
  };

  const displaySummary = item.summary ? truncateSummary(item.summary) : '';

  return (
    <article>
      <Card
        className="cursor-pointer gap-3 rounded-card border-border-default bg-surface-card px-4 pt-4 pb-3 shadow-card transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
        onClick={() => onOpen(item.id)}
        onKeyDown={handleKeyDown}
        tabIndex={0}
        role="button"
        aria-label={displayTitle}
      >
        <div className="flex min-h-11 items-center justify-between gap-2">
          <div className="min-w-0 flex-1">
            <SourceBadge
              isCluster={item.is_cluster}
              itemsCount={item.items_count}
              sourceName={item.source.name}
              sourceType={item.source.type}
              author={item.author}
            />
          </div>
          <BookmarkButton active={bookmarked} onToggle={onToggleBookmark} />
        </div>

        <h2 className="m-0 line-clamp-2 break-words text-h3 text-text-primary">
          {displayTitle}
        </h2>

        {displaySummary && (
          <p className="m-0 line-clamp-10 break-words text-body text-text-secondary">
            <SafeMarkdownText text={displaySummary} inline />
          </p>
        )}

        <div className="border-t border-border-default pt-2.5">
          <ReactionBar
            leftSlot={<span>{formatRelativeTime(item.published_at)}</span>}
            reaction={reaction}
            onReact={onReact}
          />
        </div>
      </Card>
    </article>
  );
}
