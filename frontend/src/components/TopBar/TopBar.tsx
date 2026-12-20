import type { ReactNode } from 'react';
import { ChevronLeft, ExternalLink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { getSafeExternalUrl } from '@/utils/formatDomain';

export interface TopBarProps {
  variant: 'main' | 'back' | 'cluster' | 'reader';
  title?: string;
  subtitle?: string;
  onBack?: () => void;
  rightSlot?: ReactNode;
  externalUrl?: string;
  className?: string;
}

const headerClass =
  'sticky top-0 z-20 flex h-[57px] shrink-0 items-center justify-between gap-2 border-b border-border-default bg-surface-elevated px-3 py-1.5';

export function TopBar({
  variant,
  title,
  subtitle,
  onBack,
  rightSlot,
  externalUrl,
  className,
}: TopBarProps) {
  if (variant === 'main') {
    return (
      <header className={cn(headerClass, 'px-4', className)}>
        <div className="flex min-w-0 flex-1 flex-col justify-center">
          <h1 className="m-0 truncate text-h2 text-text-primary">{title}</h1>
          {subtitle && (
            <span className="truncate text-caption text-text-muted">
              {subtitle}
            </span>
          )}
        </div>
        {rightSlot && (
          <div className="flex shrink-0 items-center gap-1.5">{rightSlot}</div>
        )}
      </header>
    );
  }

  if (variant === 'reader') {
    const safeUrl = getSafeExternalUrl(externalUrl);
    return (
      <header className={cn(headerClass, className)}>
        <Button
          type="button"
          variant="ghost"
          className="h-11 min-w-11 shrink-0 rounded-sm px-2 text-body-semibold text-action-primary hover:bg-surface-subtle hover:text-action-primary-pressed"
          onClick={onBack}
          aria-label="Готово"
        >
          Готово
        </Button>
        <span
          className="inline-flex h-[34px] min-w-0 flex-1 items-center justify-center truncate rounded-sm bg-surface-subtle px-2.5 text-caption-medium text-text-secondary"
          title={title}
        >
          {title}
        </span>
        {safeUrl ? (
          <Button
            variant="ghost"
            size="icon"
            asChild
            className="size-11 shrink-0 rounded-sm text-text-primary hover:bg-surface-subtle"
          >
            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Открыть в браузере"
            >
              <ExternalLink className="size-[18px]" strokeWidth={1.8} />
            </a>
          </Button>
        ) : (
          <span className="size-11 shrink-0" aria-hidden="true" />
        )}
      </header>
    );
  }

  return (
    <header className={cn(headerClass, className)}>
      <div className="flex min-w-0 flex-1 items-center gap-2.5">
        {onBack && (
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-11 shrink-0 rounded-input border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle active:bg-surface-pressed"
            onClick={onBack}
            aria-label="Назад"
          >
            <ChevronLeft className="size-5" strokeWidth={1.8} />
          </Button>
        )}
        <div className="flex min-w-0 flex-1 flex-col justify-center">
          {title && (
            <h1 className="m-0 truncate text-h3 text-text-primary">{title}</h1>
          )}
          {subtitle && (
            <span className="truncate text-caption text-text-muted">
              {subtitle}
            </span>
          )}
        </div>
      </div>
      {rightSlot && (
        <div className="flex shrink-0 items-center gap-1.5">{rightSlot}</div>
      )}
    </header>
  );
}
