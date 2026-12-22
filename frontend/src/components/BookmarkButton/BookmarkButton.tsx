import type { MouseEvent } from 'react';
import { Bookmark } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export interface BookmarkButtonProps {
  active: boolean;
  onToggle: () => void;
  bare?: boolean;
  className?: string;
}

export function BookmarkButton({
  active,
  onToggle,
  bare = false,
  className,
}: BookmarkButtonProps) {
  const handleClick = (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onToggle();
  };

  return (
    <Button
      type="button"
      variant={bare ? 'ghost' : 'outline'}
      size="icon"
      className={cn(
        'size-11 shrink-0 rounded-input shadow-none transition-colors',
        bare
          ? active
            ? 'text-accent-favorite hover:bg-surface-subtle hover:text-accent-favorite'
            : 'text-text-secondary hover:bg-surface-subtle hover:text-text-primary'
          : active
            ? 'border-accent-favorite bg-accent-favorite-soft text-accent-favorite hover:bg-accent-favorite-soft/80 hover:text-accent-favorite'
            : 'border-border-default bg-surface-elevated text-text-secondary hover:bg-surface-subtle hover:text-text-primary',
        className,
      )}
      onClick={handleClick}
      aria-pressed={active}
      aria-label={
        active
          ? 'Изменить папку или убрать из избранного'
          : 'Сохранить в избранное'
      }
    >
      <Bookmark
        className="size-5"
        strokeWidth={1.8}
        fill={active ? 'currentColor' : 'none'}
      />
    </Button>
  );
}
