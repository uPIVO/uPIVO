import { useEffect } from 'react';
import { useAppDispatch, useAppSelector } from '../../store';
import { selectToast } from '../../store/selectors';
import { clearToast } from '../../store/uiSlice';
import styles from './Toast.module.scss';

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
    <div className={styles.toastWrap} role="status" aria-live="polite">
      <div className={styles.toast}>{toast.message}</div>
    </div>
  );
}
