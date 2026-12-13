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
      <div className="flex min-w-0 items-center gap-2 text-xs leading-4 text-zinc-600">
        {leftSlot}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <Button
          type="button"
          variant="outline"
          size="icon"
          className={cn(
            'size-11 rounded-xl border-border bg-card text-zinc-600 shadow-none hover:bg-secondary hover:text-foreground',
            isInterested &&
              'bg-positive-bg text-positive hover:bg-positive-bg hover:text-positive',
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
            'size-11 rounded-xl border-border bg-card text-zinc-600 shadow-none hover:bg-secondary hover:text-foreground',
            isNotInterested &&
              'bg-destructive-bg text-destructive hover:bg-destructive-bg hover:text-destructive',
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
