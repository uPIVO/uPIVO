import type { KeyboardEvent } from 'react';
import type { FeedItemListItem, FeedbackType } from '../../types/api';
import { formatRelativeTime } from '../../utils/formatTime';
import { BookmarkButton } from '../BookmarkButton/BookmarkButton';
import { ReactionBar } from '../ReactionBar/ReactionBar';
import { SafeMarkdownText } from '../SafeMarkdownText/SafeMarkdownText';
import { SourceBadge } from '../SourceBadge/SourceBadge';
import styles from './FeedCard.module.scss';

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
    <article
      className={styles.card}
      onClick={() => onOpen(item.id)}
      onKeyDown={handleKeyDown}
      tabIndex={0}
      role="button"
      aria-label={item.title}
    >
      <div className={styles.header}>
        <div className={styles.badgeWrap}>
          <SourceBadge
            isCluster={item.is_cluster}
            itemsCount={item.items_count}
            sourceName={item.source.name}
            sourceType={item.source.type}
          />
        </div>
        <BookmarkButton
          active={bookmarked}
          onToggle={onToggleBookmark}
          className={styles.bookmarkOffset}
        />
      </div>

      <h2 className={styles.title}>{item.title}</h2>

      {item.summary && (
        <p className={styles.summary}>
          <SafeMarkdownText text={item.summary} inline />
        </p>
      )}

      <div className={styles.footer}>
        <ReactionBar
          leftSlot={
            <span className={styles.metaLine}>
              <span className={styles.timeText}>
                {formatRelativeTime(item.published_at)}
              </span>
              <span className={styles.metaDot} aria-hidden="true">
                ·
              </span>
              <span className={styles.readHint}>Читать разбор →</span>
            </span>
          }
          reaction={reaction}
          onReact={onReact}
        />
      </div>
    </article>
  );
}
