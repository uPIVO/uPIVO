import { Rss } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';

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
    <section aria-label={title}>
      <Card className="items-center gap-3 rounded-card border-border bg-card p-6 text-center shadow-none">
        <span
          className="inline-flex size-11 items-center justify-center rounded-[10px] bg-secondary text-zinc-600"
          aria-hidden="true"
        >
          <Rss className="size-5" strokeWidth={1.8} />
        </span>
        <h2 className="m-0 text-base leading-6 font-semibold text-foreground">
          {title}
        </h2>
        <p className="m-0 max-w-[280px] text-sm leading-5 font-normal text-zinc-600">
          {description}
        </p>
        <Button
          type="button"
          className="h-[52px] w-full rounded-button px-6 text-sm leading-5 font-semibold"
          onClick={onAddSource}
        >
          <span>Добавить источник</span>
        </Button>
      </Card>
    </section>
  );
}
