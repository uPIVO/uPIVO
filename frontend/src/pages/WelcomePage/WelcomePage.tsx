import { Layers, Sparkle } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { useAppDispatch, useAppSelector } from '@/store';
import { clearGuestExpiredNotice } from '@/store/authSlice';
import { resetOnboardingDraft } from '@/store/onboardingDraftSlice';
import { selectGuestExpiredNotice } from '@/store/selectors';

export function WelcomePage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const guestExpiredNotice = useAppSelector(selectGuestExpiredNotice);

  const handleNavigate = (path: string) => {
    if (guestExpiredNotice) {
      dispatch(clearGuestExpiredNotice());
    }
    if (path === '/onboarding/sources') {
      dispatch(resetOnboardingDraft());
    }
    navigate(path);
  };

  return (
    <MobileShell>
      <main className="flex flex-1 flex-col justify-between gap-6 p-4">
        <section className="flex flex-col gap-4">
          {guestExpiredNotice && (
            <InfoBanner tone="warning" description={guestExpiredNotice} />
          )}

          <div className="inline-flex items-center gap-2.5 text-h2 text-text-primary">
            <span
              className="inline-flex size-9 items-center justify-center rounded-[10px] bg-action-primary text-text-on-action"
              aria-hidden="true"
            >
              <Sparkle className="size-[18px]" strokeWidth={1.8} />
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

          <div className="flex flex-col gap-2">
            <span className="text-caption-medium text-text-secondary">
              Пример карточки в вашей ленте
            </span>
            <Card
              className="gap-2.5 rounded-card border border-border-default bg-surface-card p-4 shadow-none"
              aria-label="Пример карточки ленты"
            >
              <div className="flex flex-nowrap items-center gap-2">
                <Badge
                  variant="secondary"
                  className="h-6 shrink-0 gap-1 whitespace-nowrap rounded-full border border-accent-secondary-border bg-accent-secondary-soft px-2.5 py-0.5 text-caption-medium text-accent-secondary"
                >
                  <Layers className="size-3 shrink-0" strokeWidth={2} aria-hidden="true" />
                  <span>4 источника</span>
                </Badge>
                <Badge
                  variant="secondary"
                  className="h-6 shrink-0 whitespace-nowrap rounded-full border border-border-default bg-surface-elevated px-2.5 py-0.5 text-caption-medium text-text-secondary"
                >
                  Базы данных
                </Badge>
              </div>

              <p className="m-0 text-h3 text-text-primary">
                PostgreSQL 18: асинхронный ввод-вывод и{'\u00A0'}новые индексы
              </p>

              <p className="m-0 text-body text-text-secondary">
                Собрали ключевые изменения из{'\u00A0'}Habr, Telegram и{'\u00A0'}Reddit:
                замеры на{'\u00A0'}SSD, совместимость и{'\u00A0'}детали обновления.
              </p>
            </Card>
          </div>
        </section>

        <div className="mt-auto flex flex-col gap-2.5 pb-1">
          <Button
            type="button"
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            onClick={() => handleNavigate('/onboarding/sources')}
          >
            Начать настройку
          </Button>
          <Button
            type="button"
            variant="outline"
            className="h-[52px] min-h-11 w-full rounded-button border-border-strong bg-surface-elevated px-6 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
            onClick={() => handleNavigate('/login')}
          >
            Войти
          </Button>
        </div>
      </main>
    </MobileShell>
  );
}
