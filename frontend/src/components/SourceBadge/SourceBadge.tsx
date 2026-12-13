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

export interface SourceBadgeProps {
  isCluster?: boolean;
  itemsCount?: number;
  clusterPrefix?: string;
  sourceName?: string;
  sourceType?: SourceType;
  author?: string | null;
}

const badgeBaseClass =
  'h-6 max-w-full gap-1 rounded-sm border border-border bg-secondary px-2 py-1 text-xs leading-4 font-medium text-zinc-600';

export function SourceBadge({
  isCluster = false,
  itemsCount = 1,
  clusterPrefix = 'Кластер',
  sourceName,
  sourceType,
  author,
}: SourceBadgeProps) {
  if (isCluster) {
    return (
      <Badge
        variant="secondary"
        className={cn(
          badgeBaseClass,
          'bg-cluster-bg font-normal text-cluster-text',
        )}
      >
        <Layers className="size-3 shrink-0" strokeWidth={1.8} aria-hidden="true" />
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
    <Badge variant="secondary" className={badgeBaseClass}>
      <span className="truncate">{text}</span>
    </Badge>
  );
}
