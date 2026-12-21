import { useEffect, useRef } from 'react';
import { AlertCircle, CheckCircle2, Info } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import { selectToast } from '@/store/selectors';
import { clearToast, runUndoCallback, type ToastTone } from '@/store/uiSlice';

const TONE_CLASSES: Record<ToastTone, string> = {
  default: 'bg-surface-inverse text-text-on-action border-surface-inverse',
  success: 'bg-surface-success text-status-success border-border-success',
  error: 'bg-surface-danger text-status-danger border-border-danger',
  info: 'bg-accent-secondary-soft text-accent-secondary border-accent-secondary-border',
  undo: 'bg-surface-inverse text-text-on-action border-surface-inverse',
};

export function Toast() {
  const toast = useAppSelector(selectToast);
  const dispatch = useAppDispatch();
  const cardRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!toast) {
      return;
    }
    const timeoutMs = toast.undoKey ? 3500 : 2800;
    const timer = window.setTimeout(() => {
      dispatch(clearToast());
    }, timeoutMs);
    return () => window.clearTimeout(timer);
  }, [toast, dispatch]);

  useEffect(() => {
    if (!toast) {
      return;
    }
    const handlePointerDown = (event: PointerEvent) => {
      if (
        event.target instanceof Node &&
        !cardRef.current?.contains(event.target)
      ) {
        dispatch(clearToast());
      }
    };
    document.addEventListener('pointerdown', handlePointerDown);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
    };
  }, [toast, dispatch]);

  if (!toast) {
    return null;
  }

  const handleUndo = () => {
    if (toast.undoKey) {
      runUndoCallback(toast.undoKey);
    }
    dispatch(clearToast());
  };

  return (
    <div
      className="pointer-events-none fixed bottom-22 left-1/2 z-[100] flex w-[calc(100%-32px)] max-w-[358px] -translate-x-1/2 justify-center"
      role="status"
      aria-live="polite"
    >
      <div
        ref={cardRef}
        className={cn(
          'pointer-events-auto flex w-full items-center justify-between gap-3 rounded-button border px-4 py-3 text-body-medium shadow-overlay',
          TONE_CLASSES[toast.tone],
        )}
      >
        <div className="flex min-w-0 items-center gap-2">
          {toast.tone === 'success' && (
            <CheckCircle2 className="size-4 shrink-0" strokeWidth={2} aria-hidden="true" />
          )}
          {toast.tone === 'error' && (
            <AlertCircle className="size-4 shrink-0" strokeWidth={2} aria-hidden="true" />
          )}
          {toast.tone === 'info' && (
            <Info className="size-4 shrink-0" strokeWidth={2} aria-hidden="true" />
          )}
          <span className="break-words">{toast.message}</span>
        </div>

        {toast.undoKey && (
          <Button
            type="button"
            variant="ghost"
            className="h-9 min-h-9 shrink-0 rounded-sm px-2.5 text-ui-medium font-semibold text-accent-favorite hover:bg-white/10 hover:text-accent-favorite"
            onClick={handleUndo}
          >
            {toast.undoLabel ?? 'Отменить'}
          </Button>
        )}
      </div>
    </div>
  );
}
