import type { ReactNode } from 'react';
import { ChevronLeft, ExternalLink } from 'lucide-react';
import { getSafeExternalUrl } from '../../utils/formatDomain';
import styles from './TopBar.module.scss';

export interface TopBarProps {
  variant: 'main' | 'back' | 'cluster' | 'reader';
  title?: string;
  onBack?: () => void;
  rightSlot?: ReactNode;
  externalUrl?: string;
}

export function TopBar({
  variant,
  title,
  onBack,
  rightSlot,
  externalUrl,
}: TopBarProps) {
  if (variant === 'main') {
    return (
      <header className={styles.topBar}>
        <div className={styles.left}>
          <h1 className={styles.titleMain}>{title}</h1>
        </div>
        {rightSlot && <div className={styles.actions}>{rightSlot}</div>}
      </header>
    );
  }

  if (variant === 'reader') {
    const safeUrl = getSafeExternalUrl(externalUrl);
    return (
      <header className={`${styles.topBar} ${styles.compactLeft}`}>
        <button
          type="button"
          className={styles.doneBtn}
          onClick={onBack}
          aria-label="Готово"
        >
          Готово
        </button>
        <span className={styles.domain} title={title}>
          {title}
        </span>
        {safeUrl ? (
          <a
            href={safeUrl}
            target="_blank"
            rel="noopener noreferrer"
            className={styles.readerIconBtn}
            aria-label="Открыть в браузере"
          >
            <ExternalLink size={16} strokeWidth={1.8} />
          </a>
        ) : (
          <span className={styles.readerIconBtn} aria-hidden="true" />
        )}
      </header>
    );
  }

  return (
    <header className={`${styles.topBar} ${styles.compactLeft}`}>
      <div className={styles.left}>
        {onBack && (
          <button
            type="button"
            className={styles.iconBtn}
            onClick={onBack}
            aria-label="Назад"
          >
            <ChevronLeft size={16} strokeWidth={1.8} />
          </button>
        )}
        {title && <h1 className={styles.titleSecondary}>{title}</h1>}
      </div>
      {rightSlot && <div className={styles.actions}>{rightSlot}</div>}
    </header>
  );
}
