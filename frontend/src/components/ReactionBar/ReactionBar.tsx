import type { MouseEvent, ReactNode } from 'react';
import { ThumbsDown, ThumbsUp } from 'lucide-react';
import type { FeedbackType } from '../../types/api';
import styles from './ReactionBar.module.scss';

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
    <div className={styles.bar}>
      <div className={styles.left}>{leftSlot}</div>
      <div className={styles.actions}>
        <button
          type="button"
          className={`${styles.reactionBtn} ${
            isInterested ? styles.positiveActive : ''
          }`}
          onClick={handleReaction('interested')}
          aria-pressed={isInterested}
          aria-label="Интересно"
        >
          <ThumbsUp size={18} strokeWidth={1.8} />
        </button>
        <button
          type="button"
          className={`${styles.reactionBtn} ${
            isNotInterested ? styles.negativeActive : ''
          }`}
          onClick={handleReaction('not_interested')}
          aria-pressed={isNotInterested}
          aria-label="Не интересно"
        >
          <ThumbsDown size={18} strokeWidth={1.8} />
        </button>
      </div>
    </div>
  );
}
