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
      variant={active ? 'default' : 'outline'}
      size="icon"
      className={cn(
        'size-11 shrink-0 rounded-xl shadow-none',
        active
          ? 'border border-primary bg-primary text-primary-foreground hover:border-primary/90 hover:bg-primary/90'
          : 'border-border bg-card text-foreground hover:bg-secondary',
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
