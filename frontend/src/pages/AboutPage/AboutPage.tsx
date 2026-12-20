import { ChevronRight, FileText, Mail, Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { MoreMenuRow } from '@/components/ListRow/ListRow';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Card } from '@/components/ui/card';

export function AboutPage() {
  const navigate = useNavigate();

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="О проекте Upivo"
        onBack={() => navigate('/profile')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <Card className="items-center gap-3 rounded-card border-border-default bg-surface-card p-6 text-center shadow-card">
          <span
            className="inline-flex size-14 items-center justify-center rounded-card bg-action-primary text-text-on-action"
            aria-hidden="true"
          >
            <Sparkles className="size-7" strokeWidth={1.8} />
          </span>
          <div className="flex flex-col gap-1">
            <h2 className="m-0 text-h2 text-text-primary">Upivo</h2>
            <span className="text-caption text-text-muted">Версия 1.4.0</span>
          </div>
          <p className="m-0 max-w-[290px] text-body text-text-secondary">
            Агрегатор новостей и дайджестов из Telegram, Habr, Reddit и YouTube.
            Объединяем похожие публикации, чтобы экономить время на чтение.
          </p>
        </Card>

        <section className="flex flex-col gap-2" aria-label="Ссылки">
          <a
            href="mailto:support@upivo.ru"
            className="flex min-h-16 w-full items-center gap-3 rounded-card border border-border-default bg-surface-card px-4 py-3 text-left no-underline transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
          >
            <span
              className="inline-flex size-10 shrink-0 items-center justify-center rounded-input border border-border-default bg-surface-elevated text-text-secondary"
              aria-hidden="true"
            >
              <Mail className="size-[18px]" strokeWidth={1.8} />
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className="truncate text-body-semibold text-text-primary">
                Написать в поддержку
              </span>
              <span className="truncate text-caption text-text-muted">
                support@upivo.ru
              </span>
            </div>
            <ChevronRight
              className="size-4 shrink-0 text-text-muted"
              strokeWidth={1.8}
              aria-hidden="true"
            />
          </a>

          <MoreMenuRow
            title="Правовые документы"
            subtitle="Политика конфиденциальности и условия сервиса"
            leftIcon={<FileText className="size-[18px]" strokeWidth={1.8} />}
            showChevron
            onClick={() => navigate('/documents')}
          />
        </section>
      </main>
    </MobileShell>
  );
}
