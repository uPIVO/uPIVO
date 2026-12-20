import { Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { BookmarkButton } from '@/components/BookmarkButton/BookmarkButton';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { ReactionBar } from '@/components/ReactionBar/ReactionBar';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';

export function WelcomePage() {
  const navigate = useNavigate();
  const noop = () => {};

  return (
    <MobileShell>
      <main className="flex flex-1 flex-col justify-between gap-6 p-4">
        <section className="flex flex-col gap-4">
          <div className="inline-flex items-center gap-2.5 text-h2 text-text-primary">
            <span
              className="inline-flex size-9 items-center justify-center rounded-[10px] bg-action-primary text-text-on-action"
              aria-hidden="true"
            >
              <Sparkles className="size-[18px]" strokeWidth={1.8} />
            </span>
            <span>UPIVO</span>
          </div>

          <h1 className="m-0 text-h1 text-text-primary">
            Все ваши каналы и{'\u00A0'}блоги в{'\u00A0'}одной ленте
          </h1>

          <p className="m-0 text-body text-text-secondary">
            Telegram, Habr, Reddit и{'\u00A0'}YouTube без дубликатов и{'\u00A0'}шума.
            Похожие посты объединяются в{'\u00A0'}одну карточку, а{'\u00A0'}главное
            собирается в{'\u00A0'}вечерний дайджест.
          </p>

          <Card
            className="gap-3 rounded-card border-border-default bg-surface-card px-4 pt-4 pb-3 shadow-card"
            aria-label="Пример карточки ленты"
          >
            <div className="flex min-h-11 items-center justify-between gap-2">
              <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                <SourceBadge isCluster itemsCount={4} />
                <Badge
                  variant="secondary"
                  className="h-6 rounded-sm border border-border-default bg-surface-elevated px-2 py-0.5 text-caption-medium text-text-secondary"
                >
                  Базы данных
                </Badge>
              </div>
              <BookmarkButton active={false} onToggle={noop} />
            </div>

            <p className="m-0 text-h3 text-text-primary">
              PostgreSQL 18: асинхронный ввод-вывод и{'\u00A0'}новые индексы
            </p>

            <p className="m-0 text-body text-text-secondary">
              Собрали ключевые изменения из{'\u00A0'}Habr, Telegram и{'\u00A0'}Reddit:
              замеры на{'\u00A0'}SSD, совместимость и{'\u00A0'}детали обновления.
            </p>

            <div className="border-t border-border-default pt-2.5">
              <ReactionBar
                leftSlot={
                  <span className="text-caption text-text-muted">Сегодня</span>
                }
                onReact={noop}
              />
            </div>
          </Card>
        </section>

        <div className="mt-auto flex flex-col gap-2.5 pb-1">
          <Button
            type="button"
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            onClick={() => navigate('/onboarding/sources')}
          >
            Начать настройку
          </Button>
          <Button
            type="button"
            variant="outline"
            className="h-[52px] min-h-11 w-full rounded-button border-border-strong bg-surface-elevated px-6 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
            onClick={() => navigate('/login')}
          >
            Войти
          </Button>
        </div>
      </main>
    </MobileShell>
  );
}
