import type { ReactNode } from 'react';
import { ChevronLeft, ExternalLink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { getSafeExternalUrl } from '@/utils/formatDomain';

export interface TopBarProps {
  variant: 'main' | 'back' | 'cluster' | 'reader';
  title?: string;
  onBack?: () => void;
  rightSlot?: ReactNode;
  externalUrl?: string;
}

const headerClass =
  'sticky top-0 z-20 flex h-[57px] items-center justify-between gap-2 border-b border-border bg-background px-3 py-1.5';

export function TopBar({
  variant,
  title,
  onBack,
  rightSlot,
  externalUrl,
}: TopBarProps) {
  if (variant === 'main') {
    return (
      <header className={headerClass}>
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <h1 className="m-0 text-xl leading-6 font-semibold tracking-normal text-foreground">
            {title}
          </h1>
        </div>
        {rightSlot && (
          <div className="flex shrink-0 items-center gap-1">{rightSlot}</div>
        )}
      </header>
    );
  }

  if (variant === 'reader') {
    const safeUrl = getSafeExternalUrl(externalUrl);
    return (
      <header className={headerClass}>
        <Button
          type="button"
          variant="ghost"
          className="h-11 shrink-0 rounded-sm px-2 text-sm leading-5 font-semibold text-foreground hover:bg-secondary"
          onClick={onBack}
          aria-label="Готово"
        >
          Готово
        </Button>
        <span
          className="inline-flex h-[34px] min-w-0 flex-1 items-center justify-center truncate rounded-sm bg-secondary px-2.5 text-xs leading-4 font-medium text-zinc-600"
          title={title}
        >
          {title}
        </span>
        {safeUrl ? (
          <Button
            variant="ghost"
            size="icon"
            asChild
            className="size-11 shrink-0 rounded-sm text-foreground hover:bg-secondary"
          >
            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Открыть в браузере"
            >
              <ExternalLink className="size-4" strokeWidth={1.8} />
            </a>
          </Button>
        ) : (
          <span className="size-11 shrink-0" aria-hidden="true" />
        )}
      </header>
    );
  }

  return (
    <header className={headerClass}>
      <div className="flex min-w-0 flex-1 items-center gap-3">
        {onBack && (
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-11 shrink-0 rounded-lg border-border bg-card text-foreground shadow-none hover:bg-secondary active:bg-border"
            onClick={onBack}
            aria-label="Назад"
          >
            <ChevronLeft className="size-4" strokeWidth={1.8} />
          </Button>
        )}
        {title && (
          <h1 className="m-0 truncate text-base leading-6 font-semibold tracking-normal text-foreground">
            {title}
          </h1>
        )}
      </div>
      {rightSlot && (
        <div className="flex shrink-0 items-center gap-1">{rightSlot}</div>
      )}
    </header>
  );
}
