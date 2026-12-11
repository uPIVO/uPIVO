import type { ReactNode } from 'react';
import styles from './MobileShell.module.scss';

interface MobileShellProps {
  children: ReactNode;
}

export function MobileShell({ children }: MobileShellProps) {
  return <div className={styles.shell}>{children}</div>;
}
