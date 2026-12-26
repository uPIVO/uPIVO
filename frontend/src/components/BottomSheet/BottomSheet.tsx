import { useEffect, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export interface BottomSheetProps {
  open: boolean;
  onClose: () => void;
  title?: string;
  subtitle?: string;
  children: ReactNode;
  footer?: ReactNode;
  hideCloseButton?: boolean;
  hideFooterBorder?: boolean;
  dismissible?: boolean;
  className?: string;
}

export function BottomSheet({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  hideCloseButton = false,
  hideFooterBorder = false,
  dismissible = true,
  className,
}: BottomSheetProps) {
  const sheetRef = useRef<HTMLDivElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }

    previousFocusRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const focusTimer = window.setTimeout(() => {
      sheetRef.current?.focus();
    }, 0);

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        if (dismissible) {
          onClose();
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener('keydown', handleKeyDown);
      document.body.style.overflow = prevOverflow;
      previousFocusRef.current?.focus();
    };
  }, [open, onClose, dismissible]);

  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-overlay-scrim"
      onClick={dismissible ? onClose : undefined}
      role="presentation"
    >
      <div
        ref={sheetRef}
        role="dialog"
        aria-modal="true"
        aria-label={title ?? 'Диалог'}
        tabIndex={-1}
        className={cn(
          'flex max-h-[88dvh] w-full max-w-[390px] flex-col overflow-hidden rounded-t-sheet border border-b-0 border-border-default bg-surface-elevated shadow-overlay outline-none',
          className,
        )}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex justify-center pt-2.5 pb-1" aria-hidden="true">
          <span className="h-1 w-9 rounded-full bg-border-strong" />
        </div>

        {(title || subtitle) && (
          <div className="flex items-start justify-between gap-3 border-b border-border-default px-4 pt-1 pb-3">
            <div className="flex min-w-0 flex-1 flex-col gap-0.5 pt-1">
              {title && (
                <h2 className="m-0 text-h3 text-text-primary [overflow-wrap:anywhere]">
                  {title}
                </h2>
              )}
              {subtitle && (
                <p className="m-0 line-clamp-2 text-caption text-text-muted [overflow-wrap:anywhere]">
                  {subtitle}
                </p>
              )}
            </div>
            {!hideCloseButton && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                disabled={!dismissible}
                className="size-11 shrink-0 rounded-input text-text-secondary hover:bg-surface-subtle hover:text-text-primary"
                onClick={onClose}
                aria-label="Закрыть"
              >
                <X className="size-5" strokeWidth={1.8} />
              </Button>
            )}
          </div>
        )}

        <div className="flex flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
          {children}
        </div>

        {footer && (
          <div
            className={cn(
              'shrink-0 bg-surface-elevated px-4 pt-3 pb-[calc(16px+env(safe-area-inset-bottom,0px))]',
              !hideFooterBorder && 'border-t border-border-default',
            )}
          >
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
