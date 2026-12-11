import { Rss } from 'lucide-react';
import styles from './EmptyState.module.scss';

export interface EmptyStateProps {
  variant: 'empty' | 'end';
  onAddSource: () => void;
}

export function EmptyState({ variant, onAddSource }: EmptyStateProps) {
  const title =
    variant === 'empty' ? 'В\u00A0ленте пока пусто' : 'Новых публикаций больше нет';
  const description =
    variant === 'empty'
      ? 'Подключите каналы или\u00A0сайты, чтобы здесь появились свежие материалы.'
      : 'Вы дошли до\u00A0конца свежего за\u00A0сегодня. Откройте вечерний дайджест или\u00A0вернитесь позже.';

  return (
    <section className={styles.card} aria-label={title}>
      <span className={styles.iconBox} aria-hidden="true">
        <Rss size={20} strokeWidth={1.8} />
      </span>
      <h2 className={styles.title}>{title}</h2>
      <p className={styles.description}>{description}</p>
      <button type="button" className={styles.action} onClick={onAddSource}>
        <span>Добавить источник</span>
      </button>
    </section>
  );
}
