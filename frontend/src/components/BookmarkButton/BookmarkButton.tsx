import type { MouseEvent } from 'react';
import { Bookmark } from 'lucide-react';
import styles from './BookmarkButton.module.scss';

export interface BookmarkButtonProps {
  active: boolean;
  onToggle: () => void;
  className?: string;
}

export function BookmarkButton({
  active,
  onToggle,
  className = '',
}: BookmarkButtonProps) {
  const handleClick = (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onToggle();
  };

  return (
    <button
      type="button"
      className={`${styles.btn} ${active ? styles.active : ''} ${className}`}
      onClick={handleClick}
      aria-pressed={active}
      aria-label={active ? 'Убрать из избранного' : 'Сохранить в избранное'}
    >
      <Bookmark
        size={20}
        strokeWidth={1.8}
        fill={active ? 'currentColor' : 'none'}
      />
    </button>
  );
}
