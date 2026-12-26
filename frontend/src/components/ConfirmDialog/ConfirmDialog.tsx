import { useEffect, useRef } from 'react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: 'default' | 'destructive';
  loading?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  onDismiss?: () => void;
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = 'Подтвердить',
  cancelLabel = 'Отмена',
  variant = 'default',
  loading = false,
  onConfirm,
  onCancel,
  onDismiss,
}: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const handleDismiss = onDismiss ?? onCancel;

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
      dialogRef.current?.focus();
    }, 0);

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !loading) {
        event.stopPropagation();
        handleDismiss();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener('keydown', handleKeyDown);
      document.body.style.overflow = prevOverflow;
      previousFocusRef.current?.focus();
    };
  }, [open, loading, handleDismiss]);

  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-overlay-scrim p-4"
      onClick={() => {
        if (!loading) handleDismiss();
      }}
      role="presentation"
    >
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-dialog-title"
        aria-describedby="confirm-dialog-desc"
        tabIndex={-1}
        className="flex w-full max-w-[342px] flex-col gap-4 rounded-card border border-border-default bg-surface-elevated p-5 shadow-overlay outline-none"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex min-w-0 flex-col gap-2">
          <h2
            id="confirm-dialog-title"
            className="m-0 text-h3 text-text-primary [overflow-wrap:anywhere]"
          >
            {title}
          </h2>
          <p
            id="confirm-dialog-desc"
            className="m-0 text-body text-text-secondary [overflow-wrap:anywhere]"
          >
            {description}
          </p>
        </div>

        <div className="flex flex-col gap-2 pt-1">
          <Button
            type="button"
            disabled={loading}
            onClick={onConfirm}
            className={cn(
              'h-[52px] min-h-11 w-full rounded-button text-body-semibold text-text-on-action',
              variant === 'destructive'
                ? 'bg-action-destructive hover:bg-action-destructive-pressed'
                : 'bg-action-primary hover:bg-action-primary-pressed',
            )}
          >
            {confirmLabel}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={loading}
            onClick={onCancel}
            className="h-[52px] min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
          >
            {cancelLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
