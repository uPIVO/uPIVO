import { FileCode2, MessageSquare, Play, Send } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { SUPPORTED_PLATFORMS, type SupportedPlatform } from '@/types/api';

interface PlatformCardMeta {
  label: string;
  emptyHint: string;
  iconBgClass: string;
  iconTextClass: string;
  activeBorderClass: string;
  badgeClass: string;
  renderIcon: () => React.ReactNode;
}

const PLATFORM_ORDER: readonly SupportedPlatform[] = [
  'telegram',
  'youtube',
  'habr',
  'reddit',
] as const;

const PLATFORM_META: Record<SupportedPlatform, PlatformCardMeta> = {
  telegram: {
    label: 'Telegram',
    emptyHint: 'Выбрать каналы',
    iconBgClass: 'bg-accent-secondary-soft',
    iconTextClass: 'text-source-telegram',
    activeBorderClass: 'border-source-telegram/50 bg-accent-secondary-soft/40',
    badgeClass: 'border-source-telegram/30 bg-surface-elevated text-source-telegram',
    renderIcon: () => <Send className="size-[18px]" strokeWidth={1.9} aria-hidden="true" />,
  },
  youtube: {
    label: 'YouTube',
    emptyHint: 'Выбрать каналы',
    iconBgClass: 'bg-surface-danger',
    iconTextClass: 'text-source-youtube',
    activeBorderClass: 'border-source-youtube/50 bg-surface-danger/40',
    badgeClass: 'border-source-youtube/30 bg-surface-elevated text-source-youtube',
    renderIcon: () => <Play className="size-[18px]" strokeWidth={1.9} aria-hidden="true" />,
  },
  habr: {
    label: 'Habr',
    emptyHint: 'Выбрать хабы',
    iconBgClass: 'bg-surface-success',
    iconTextClass: 'text-source-habr',
    activeBorderClass: 'border-source-habr/50 bg-surface-success/40',
    badgeClass: 'border-source-habr/30 bg-surface-elevated text-source-habr',
    renderIcon: () => <FileCode2 className="size-[18px]" strokeWidth={1.9} aria-hidden="true" />,
  },
  reddit: {
    label: 'Reddit',
    emptyHint: 'Выбрать сабреддиты',
    iconBgClass: 'bg-action-primary-soft',
    iconTextClass: 'text-source-reddit',
    activeBorderClass: 'border-source-reddit/50 bg-action-primary-soft/40',
    badgeClass: 'border-source-reddit/30 bg-surface-elevated text-source-reddit',
    renderIcon: () => <MessageSquare className="size-[18px]" strokeWidth={1.9} aria-hidden="true" />,
  },
};

export interface PlatformCardsGridProps {
  countsByPlatform: Partial<Record<SupportedPlatform, number>>;
  activeCount: number;
  maxActive: number;
  quotaLabelPrefix?: string;
  onSelectPlatform: (platform: SupportedPlatform) => void;
  disabled?: boolean;
  className?: string;
}

export function PlatformCardsGrid({
  countsByPlatform,
  activeCount,
  maxActive,
  quotaLabelPrefix = 'Выбрано',
  onSelectPlatform,
  disabled = false,
  className,
}: PlatformCardsGridProps) {
  const safeMax = Math.max(1, maxActive);
  const remaining = Math.max(0, maxActive - activeCount);
  const progressPct = Math.min(100, Math.max(0, (activeCount / safeMax) * 100));
  const isAtLimit = activeCount >= maxActive;
  const isOverLimit = activeCount > maxActive;

  // Preserve explicit display order while staying safe against future SUPPORTED_PLATFORMS additions.
  const platforms = PLATFORM_ORDER.filter((p) => SUPPORTED_PLATFORMS.includes(p));

  return (
    <div className={cn('flex flex-col gap-3', className)}>
      <section
        aria-label="Лимит источников"
        className="flex flex-col gap-2 rounded-card border border-border-default bg-surface-card px-3.5 py-3"
      >
        <div className="flex items-baseline justify-between gap-2">
          <p className="m-0 text-body-semibold text-text-primary tabular-nums">
            {quotaLabelPrefix} {activeCount} / {maxActive} источников
          </p>
          <span
            className={cn(
              'shrink-0 text-caption-medium tabular-nums',
              isOverLimit
                ? 'text-status-danger'
                : isAtLimit
                  ? 'text-action-primary'
                  : 'text-text-muted',
            )}
          >
            {isAtLimit ? 'Лимит достигнут' : `Осталось: ${remaining}`}
          </span>
        </div>

        <div
          role="progressbar"
          aria-label={`${quotaLabelPrefix} ${activeCount} из ${maxActive} источников`}
          aria-valuemin={0}
          aria-valuemax={maxActive}
          aria-valuenow={Math.min(activeCount, maxActive)}
          className="h-2 w-full overflow-hidden rounded-full bg-surface-muted"
        >
          <div
            className={cn(
              'h-full rounded-full transition-[width] duration-200 ease-out motion-reduce:transition-none',
              isOverLimit
                ? 'bg-status-danger'
                : isAtLimit
                  ? 'bg-action-primary'
                  : 'bg-action-primary',
            )}
            style={{ width: `${progressPct}%` }}
          />
        </div>
      </section>

      <div
        role="group"
        aria-label="Платформы источников"
        className="grid grid-cols-2 gap-2.5"
      >
        {platforms.map((platform) => {
          const meta = PLATFORM_META[platform];
          const count = countsByPlatform[platform] ?? 0;
          const hasSelected = count > 0;

          return (
            <button
              key={platform}
              type="button"
              disabled={disabled}
              onClick={() => onSelectPlatform(platform)}
              aria-label={
                hasSelected
                  ? `${meta.label}, выбрано ${count}`
                  : `${meta.label}, ${meta.emptyHint}`
              }
              className={cn(
                'flex min-h-[108px] flex-col items-start justify-between gap-3 rounded-card border p-3.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus disabled:cursor-not-allowed disabled:opacity-60',
                hasSelected
                  ? meta.activeBorderClass
                  : 'border-border-default bg-surface-card hover:border-border-strong hover:bg-surface-subtle',
              )}
            >
              <div className="flex w-full items-start justify-between gap-2">
                <span
                  className={cn(
                    'flex size-9 shrink-0 items-center justify-center rounded-input border border-border-hairline',
                    meta.iconBgClass,
                    meta.iconTextClass,
                  )}
                >
                  {meta.renderIcon()}
                </span>

                {hasSelected && (
                  <Badge
                    variant="secondary"
                    className={cn(
                      'h-6 shrink-0 rounded-full border px-2 text-caption-semibold tabular-nums',
                      meta.badgeClass,
                    )}
                  >
                    {count}
                  </Badge>
                )}
              </div>

              <div className="flex w-full flex-col gap-0.5">
                <span className="text-body-semibold text-text-primary">
                  {meta.label}
                </span>
                <span
                  className={cn(
                    'text-caption leading-[16px]',
                    hasSelected ? 'text-text-secondary' : 'text-text-muted',
                  )}
                >
                  {hasSelected ? `Выбрано: ${count}` : meta.emptyHint}
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
