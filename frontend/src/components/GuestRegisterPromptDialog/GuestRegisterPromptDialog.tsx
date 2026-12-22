import { useEffect, useId, useRef } from 'react';
import { Button } from '@/components/ui/button';

export interface GuestRegisterPromptDialogProps {
  open: boolean;
  onClose: () => void;
  onRegister: () => void;
  title?: string;
  description?: string;
  registerLabel?: string;
  cancelLabel?: string;
}

export function GuestRegisterPromptDialog({
  open,
  onClose,
  onRegister,
  title = 'Зарегистрируйтесь, чтобы обновить ленту',
  description = 'Ручное обновление ленты доступно после регистрации.',
  registerLabel = 'Зарегистрироваться',
  cancelLabel = 'Позже',
}: GuestRegisterPromptDialogProps) {
  const idPrefix = useId();
  const titleId = `${idPrefix}-title`;
  const descriptionId = `${idPrefix}-desc`;
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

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
      if (
        dialogRef.current &&
        !dialogRef.current.contains(document.activeElement)
      ) {
        dialogRef.current.focus();
      }
    }, 0);

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        onCloseRef.current();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener('keydown', handleKeyDown);
      document.body.style.overflow = prevOverflow;
      previousFocusRef.current?.focus();
    };
  }, [open]);

  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-overlay-scrim p-4"
      onClick={() => onCloseRef.current()}
      role="presentation"
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        tabIndex={-1}
        className="flex w-full max-w-[342px] flex-col gap-4 rounded-card border border-border-default bg-surface-elevated p-5 shadow-overlay outline-none"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex flex-col gap-2">
          <h2 id={titleId} className="m-0 text-h3 text-text-primary">
            {title}
          </h2>
          <p id={descriptionId} className="m-0 text-body text-text-secondary">
            {description}
          </p>
        </div>

        <div className="flex flex-col gap-2 pt-1">
          <Button
            type="button"
            onClick={onRegister}
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
          >
            {registerLabel}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            className="h-[52px] min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
          >
            {cancelLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
