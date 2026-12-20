import type { ReactNode } from 'react';
import {
  AlertCircle,
  Bookmark,
  CheckCircle2,
  FolderOpen,
  Library,
  SearchX,
  Sparkles,
  WifiOff,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';

export type EmptyStateVariant =
  | 'empty'
  | 'end'
  | 'search'
  | 'favorites'
  | 'folder'
  | 'digests'
  | 'sources'
  | 'offline'
  | 'error';

export interface EmptyStateProps {
  variant: EmptyStateVariant;
  title?: string;
  description?: string;
  actionLabel?: string;
  onAction?: () => void;
  onAddSource?: () => void;
  icon?: ReactNode;
  className?: string;
}

const DEFAULTS: Record<
  EmptyStateVariant,
  { title: string; description: string; actionLabel: string }
> = {
  empty: {
    title: 'В\u00A0ленте пока пусто',
    description:
      'Подключите каналы Telegram, Habr, Reddit или YouTube, чтобы здесь появились свежие материалы.',
    actionLabel: 'Добавить источник',
  },
  end: {
    title: 'Вы дочитали всё свежее',
    description:
      'За сегодня новых материалов больше нет. Откройте дайджест или вернитесь позже.',
    actionLabel: 'Открыть дайджест',
  },
  search: {
    title: 'Ничего не найдено',
    description: 'Попробуйте изменить запрос или сбросить фильтры.',
    actionLabel: 'Сбросить фильтры',
  },
  favorites: {
    title: 'В\u00A0избранном пока пусто',
    description: 'Сохраняйте полезные материалы и дайджесты флажком.',
    actionLabel: 'Перейти в ленту',
  },
  folder: {
    title: 'В\u00A0папке пока нет материалов',
    description: 'Переместите сюда сохранённые посты или дайджесты.',
    actionLabel: 'К списку избранного',
  },
  digests: {
    title: 'Дайджестов пока нет',
    description: 'Соберите первый общий или тематический дайджест по своим источникам.',
    actionLabel: 'Собрать дайджест',
  },
  sources: {
    title: 'Источники ещё не добавлены',
    description: 'Добавьте ссылки на каналы или блоги вручную.',
    actionLabel: 'Добавить источник',
  },
  offline: {
    title: 'Нет связи с сервером',
    description: 'Проверьте подключение к интернету и попробуйте снова.',
    actionLabel: 'Повторить',
  },
  error: {
    title: 'Что-то пошло не так',
    description: 'Не удалось загрузить данные. Попробуйте ещё раз.',
    actionLabel: 'Повторить',
  },
};

function renderDefaultIcon(variant: EmptyStateVariant): ReactNode {
  switch (variant) {
    case 'end':
      return <CheckCircle2 className="size-5 text-status-success" strokeWidth={1.8} />;
    case 'search':
      return <SearchX className="size-5 text-text-secondary" strokeWidth={1.8} />;
    case 'favorites':
      return <Bookmark className="size-5 text-text-secondary" strokeWidth={1.8} />;
    case 'folder':
      return <FolderOpen className="size-5 text-text-secondary" strokeWidth={1.8} />;
    case 'digests':
      return <Sparkles className="size-5 text-action-primary" strokeWidth={1.8} />;
    case 'offline':
      return <WifiOff className="size-5 text-text-secondary" strokeWidth={1.8} />;
    case 'error':
      return <AlertCircle className="size-5 text-status-danger" strokeWidth={1.8} />;
    case 'empty':
    case 'sources':
    default:
      return <Library className="size-5 text-text-secondary" strokeWidth={1.8} />;
  }
}

export function EmptyState({
  variant,
  title,
  description,
  actionLabel,
  onAction,
  onAddSource,
  icon,
  className,
}: EmptyStateProps) {
  const defaults = DEFAULTS[variant];
  const resolvedTitle = title ?? defaults.title;
  const resolvedDescription = description ?? defaults.description;
  const resolvedActionLabel = actionLabel ?? defaults.actionLabel;
  const handleClick = onAction ?? onAddSource;

  return (
    <section aria-label={resolvedTitle} className={className}>
      <Card
        className="items-center gap-3 rounded-card border-border-default bg-surface-card p-6 text-center shadow-none"
        role={variant === 'error' ? 'alert' : undefined}
      >
        <span
          className={cn(
            'inline-flex size-11 items-center justify-center rounded-input border border-border-default bg-surface-elevated',
            variant === 'end' && 'border-border-success bg-surface-success',
            variant === 'error' && 'border-border-danger bg-surface-danger',
            variant === 'digests' &&
              'border-action-primary-border bg-action-primary-soft',
          )}
          aria-hidden="true"
        >
          {icon ?? renderDefaultIcon(variant)}
        </span>
        <h2 className="m-0 text-h3 text-text-primary">{resolvedTitle}</h2>
        <p className="m-0 max-w-[280px] text-body text-text-secondary">
          {resolvedDescription}
        </p>
        {handleClick && (
          <Button
            type="button"
            className="mt-1 h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            onClick={handleClick}
          >
            <span>{resolvedActionLabel}</span>
          </Button>
        )}
      </Card>
    </section>
  );
}
