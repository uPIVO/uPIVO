import { useEffect } from 'react';
import { useAppDispatch, useAppSelector } from '@/store';
import { selectToast } from '@/store/selectors';
import { clearToast } from '@/store/uiSlice';

export function Toast() {
  const toast = useAppSelector(selectToast);
  const dispatch = useAppDispatch();

  useEffect(() => {
    if (!toast) {
      return;
    }
    const timer = window.setTimeout(() => {
      dispatch(clearToast());
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [toast, dispatch]);

  if (!toast) {
    return null;
  }

  return (
    <div
      className="pointer-events-none fixed bottom-20 left-1/2 z-[100] flex w-[calc(100%-32px)] max-w-[358px] -translate-x-1/2 justify-center"
      role="status"
      aria-live="polite"
    >
      <div className="max-w-full break-words rounded-button bg-primary px-4 py-3 text-center text-sm leading-[1.4] font-medium text-primary-foreground shadow-toast">
        {toast.message}
      </div>
    </div>
  );
}
