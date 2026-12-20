import { Layers } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import type { SourceType } from '@/types/api';
import { pluralizeSources } from '@/utils/formatDomain';

const SOURCE_TYPE_LABELS: Record<SourceType, string> = {
  habr: 'Habr',
  telegram: 'Telegram',
  reddit: 'Reddit',
  youtube: 'YouTube',
  rss: 'RSS',
  website: 'Сайт',
};

const SOURCE_DOT_CLASSES: Record<SourceType, string> = {
  telegram: 'bg-source-telegram',
  habr: 'bg-source-habr',
  reddit: 'bg-source-reddit',
  youtube: 'bg-source-youtube',
  rss: 'bg-text-muted',
  website: 'bg-text-muted',
};

export interface SourceBadgeProps {
  isCluster?: boolean;
  itemsCount?: number;
  clusterPrefix?: string;
  sourceName?: string;
  sourceType?: SourceType;
  author?: string | null;
  className?: string;
}

const badgeBaseClass =
  'h-6 max-w-full gap-1.5 rounded-sm border border-border-default bg-surface-elevated px-2 py-0.5 text-caption-medium text-text-secondary';

export function SourceBadge({
  isCluster = false,
  itemsCount = 1,
  clusterPrefix = 'Объединено',
  sourceName,
  sourceType,
  author,
  className,
}: SourceBadgeProps) {
  if (isCluster) {
    return (
      <Badge
        variant="secondary"
        className={cn(
          badgeBaseClass,
          'border-accent-secondary-border bg-accent-secondary-soft text-accent-secondary',
          className,
        )}
      >
        <Layers className="size-3 shrink-0" strokeWidth={1.9} aria-hidden="true" />
        <span className="truncate">
          {clusterPrefix} · {pluralizeSources(itemsCount)}
        </span>
      </Badge>
    );
  }

  const typeLabel = sourceType ? SOURCE_TYPE_LABELS[sourceType] : undefined;
  const trimmedName = sourceName?.trim();
  const trimmedAuthor = author?.trim();

  let text: string;
  if (typeLabel) {
    if (trimmedName && trimmedName.toLowerCase() !== typeLabel.toLowerCase()) {
      text = `${typeLabel} · ${trimmedName}`;
    } else if (trimmedAuthor) {
      text = `${typeLabel} · ${trimmedAuthor}`;
    } else {
      text = typeLabel;
    }
  } else {
    text = trimmedName || trimmedAuthor || 'Источник';
  }

  return (
    <Badge variant="secondary" className={cn(badgeBaseClass, className)}>
      {sourceType && (
        <span
          className={cn(
            'size-2 shrink-0 rounded-full',
            SOURCE_DOT_CLASSES[sourceType],
          )}
          aria-hidden="true"
        />
      )}
      <span className="truncate">{text}</span>
    </Badge>
  );
}
