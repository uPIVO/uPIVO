import type { MouseEvent, ReactNode } from 'react';
import { ThumbsDown, ThumbsUp } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import type { FeedbackType } from '@/types/api';

export interface ReactionBarProps {
  leftSlot?: ReactNode;
  reaction?: FeedbackType;
  onReact: (reaction: FeedbackType) => void;
}

export function ReactionBar({ leftSlot, reaction, onReact }: ReactionBarProps) {
  const handleReaction =
    (value: FeedbackType) => (event: MouseEvent<HTMLButtonElement>) => {
      event.stopPropagation();
      onReact(value);
    };

  const isInterested = reaction === 'interested';
  const isNotInterested = reaction === 'not_interested';

  return (
    <div className="flex min-h-11 items-center justify-between gap-2">
      <div className="flex min-w-0 items-center gap-2 text-caption text-text-muted">
        {leftSlot}
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <Button
          type="button"
          variant="outline"
          size="icon"
          className={cn(
            'size-11 rounded-input border-border-default bg-surface-elevated text-text-secondary shadow-none hover:bg-surface-subtle hover:text-text-primary',
            isInterested &&
              'border-border-success bg-surface-success text-status-success hover:bg-surface-success hover:text-status-success',
          )}
          onClick={handleReaction('interested')}
          aria-pressed={isInterested}
          aria-label="Интересно"
        >
          <ThumbsUp className="size-[18px]" strokeWidth={1.8} />
        </Button>
        <Button
          type="button"
          variant="outline"
          size="icon"
          className={cn(
            'size-11 rounded-input border-border-default bg-surface-elevated text-text-secondary shadow-none hover:bg-surface-subtle hover:text-text-primary',
            isNotInterested &&
              'border-border-danger bg-surface-danger text-status-danger hover:bg-surface-danger hover:text-status-danger',
          )}
          onClick={handleReaction('not_interested')}
          aria-pressed={isNotInterested}
          aria-label="Не интересно"
        >
          <ThumbsDown className="size-[18px]" strokeWidth={1.8} />
        </Button>
      </div>
    </div>
  );
}
