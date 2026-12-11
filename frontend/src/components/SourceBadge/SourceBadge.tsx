import { Layers } from 'lucide-react';
import type { SourceType } from '../../types/api';
import { pluralizeSources } from '../../utils/formatDomain';
import styles from './SourceBadge.module.scss';

const SOURCE_TYPE_LABELS: Record<SourceType, string> = {
  habr: 'Habr',
  telegram: 'Telegram',
  reddit: 'Reddit',
  youtube: 'YouTube',
  rss: 'RSS',
  website: 'Сайт',
};

export interface SourceBadgeProps {
  isCluster?: boolean;
  itemsCount?: number;
  clusterPrefix?: string;
  sourceName?: string;
  sourceType?: SourceType;
}

export function SourceBadge({
  isCluster = false,
  itemsCount = 1,
  clusterPrefix = 'Кластер',
  sourceName,
  sourceType,
}: SourceBadgeProps) {
  if (isCluster) {
    return (
      <span className={`${styles.badge} ${styles.cluster}`}>
        <Layers size={12} strokeWidth={1.8} aria-hidden="true" />
        <span className={styles.label}>
          {clusterPrefix} · {pluralizeSources(itemsCount)}
        </span>
      </span>
    );
  }

  const fallbackLabel = sourceType ? SOURCE_TYPE_LABELS[sourceType] : 'Источник';
  const text = sourceName?.trim() || fallbackLabel;

  return (
    <span className={styles.badge}>
      <span className={styles.label}>{text}</span>
    </span>
  );
}
