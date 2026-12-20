import type { ReactNode } from 'react';
import { ChevronRight } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface ListRowProps {
  title: string;
  subtitle?: string;
  leftIcon?: ReactNode;
  rightSlot?: ReactNode;
  showChevron?: boolean;
  destructive?: boolean;
  onClick?: () => void;
  disabled?: boolean;
  className?: string;
}

export function ListRow({
  title,
  subtitle,
  leftIcon,
  rightSlot,
  showChevron = false,
  destructive = false,
  onClick,
  disabled = false,
  className,
}: ListRowProps) {
  const content = (
    <>
      {leftIcon && (
        <span
          className={cn(
            'inline-flex size-10 shrink-0 items-center justify-center rounded-input border border-border-default bg-surface-elevated text-text-secondary',
            destructive && 'border-border-danger bg-surface-danger text-status-danger',
          )}
          aria-hidden="true"
        >
          {leftIcon}
        </span>
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-0.5 text-left">
        <span
          className={cn(
            'truncate text-body-semibold',
            destructive ? 'text-status-danger' : 'text-text-primary',
          )}
        >
          {title}
        </span>
        {subtitle && (
          <span className="truncate text-caption text-text-muted">
            {subtitle}
          </span>
        )}
      </div>
      {rightSlot && <div className="flex shrink-0 items-center">{rightSlot}</div>}
      {showChevron && (
        <ChevronRight
          className="size-4 shrink-0 text-text-muted"
          strokeWidth={1.8}
          aria-hidden="true"
        />
      )}
    </>
  );

  const rowClassName = cn(
    'flex min-h-16 w-full items-center gap-3 rounded-card border border-border-default bg-surface-card px-4 py-3 text-left transition-colors',
    onClick && !disabled && 'cursor-pointer hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
    disabled && 'opacity-60',
    className,
  );

  if (onClick) {
    return (
      <button
        type="button"
        onClick={onClick}
        disabled={disabled}
        className={rowClassName}
      >
        {content}
      </button>
    );
  }

  return <div className={rowClassName}>{content}</div>;
}

export const SettingsRow = ListRow;
export const MoreMenuRow = ListRow;
