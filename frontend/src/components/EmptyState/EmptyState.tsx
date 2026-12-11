import { Plus } from 'lucide-react';
import styles from './EmptyState.module.scss';

export interface EmptyStateProps {
  variant: 'empty' | 'end';
  onAddSource: () => void;
}

export function EmptyState({ variant, onAddSource }: EmptyStateProps) {
  const title =
    variant === 'empty' ? 'В\u00A0ленте пока пусто' : 'Вы дошли до\u00A0конца ленты';
  const description =
    variant === 'empty'
      ? 'Подключите каналы или\u00A0сайты, чтобы здесь появились свежие материалы.'
      : 'Все свежие публикации уже просмотрены. Можно добавить новые источники.';

  return (
    <section className={styles.card} aria-label={title}>
      <h2 className={styles.title}>{title}</h2>
      <p className={styles.description}>{description}</p>
      <button type="button" className={styles.action} onClick={onAddSource}>
        <Plus size={18} strokeWidth={2} />
        <span>Добавить источник</span>
      </button>
    </section>
  );
}
