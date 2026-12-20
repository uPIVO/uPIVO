import type { MouseEvent } from 'react';
import { Bookmark } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export interface BookmarkButtonProps {
  active: boolean;
  onToggle: () => void;
  className?: string;
}

export function BookmarkButton({
  active,
  onToggle,
  className,
}: BookmarkButtonProps) {
  const handleClick = (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onToggle();
  };

  return (
    <Button
      type="button"
      variant="outline"
      size="icon"
      className={cn(
        'size-11 shrink-0 rounded-input shadow-none transition-colors',
        active
          ? 'border-accent-favorite bg-accent-favorite-soft text-accent-favorite-text hover:bg-accent-favorite-soft/80'
          : 'border-border-default bg-surface-elevated text-text-secondary hover:bg-surface-subtle hover:text-text-primary',
        className,
      )}
      onClick={handleClick}
      aria-pressed={active}
      aria-label={active ? 'Убрать из избранного' : 'Сохранить в избранное'}
    >
      <Bookmark
        className="size-5"
        strokeWidth={1.8}
        fill={active ? 'currentColor' : 'none'}
      />
    </Button>
  );
}
