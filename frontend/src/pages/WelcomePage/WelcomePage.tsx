import { Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { BookmarkButton } from '@/components/BookmarkButton/BookmarkButton';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { ReactionBar } from '@/components/ReactionBar/ReactionBar';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { useAppDispatch } from '@/store';
import { showToast } from '@/store/uiSlice';

export function WelcomePage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const handleRegisterStub = () => {
    dispatch(showToast('Регистрация скоро появится'));
  };

  const noop = () => {};

  return (
    <MobileShell>
      <main className="flex flex-1 flex-col justify-between gap-4 p-4">
        <section className="flex flex-col gap-4">
          <div className="inline-flex items-center gap-2 text-xl leading-6 font-semibold tracking-normal text-foreground">
            <span
              className="inline-flex size-9 items-center justify-center rounded-[10px] bg-primary text-primary-foreground"
              aria-hidden="true"
            >
              <Sparkles className="size-[18px]" strokeWidth={1.8} />
            </span>
            <span>UPIVO</span>
          </div>

          <h1 className="m-0 text-2xl leading-8 font-bold tracking-normal text-foreground">
            Все ваши каналы и{'\u00A0'}блоги
            <br />
            в{'\u00A0'}одной ленте
          </h1>

          <p className="m-0 text-sm leading-5 font-normal text-zinc-600">
            Telegram, Habr, Reddit и{'\u00A0'}YouTube без дубликатов и{'\u00A0'}шума.
            ИИ объединяет похожие посты и{'\u00A0'}собирает вечерний дайджест.
          </p>

          <Card
            className="gap-3 rounded-card border-border bg-card px-4 pt-4 pb-3 shadow-card"
            aria-label="Пример карточки ленты"
          >
            <div className="flex min-h-11 items-center justify-between gap-2">
              <SourceBadge isCluster itemsCount={4} />
              <BookmarkButton active={false} onToggle={noop} />
            </div>
            <p className="m-0 text-base leading-6 font-semibold text-foreground">
              Вышел релиз новой модели с{'\u00A0'}локальным инференсом на{'\u00A0'}ноутбуке
            </p>
            <p className="m-0 text-sm leading-5 font-normal text-zinc-600">
              Собрали главное из{'\u00A0'}Telegram, Reddit и{'\u00A0'}YouTube: бенчмарки
              и{'\u00A0'}требования к{'\u00A0'}памяти.
            </p>
            <div className="border-t border-border pt-3">
              <ReactionBar
                leftSlot={
                  <span className="text-xs leading-4 text-zinc-600">Вчера</span>
                }
                onReact={noop}
              />
            </div>
          </Card>
        </section>

        <div className="mt-auto flex flex-col gap-2">
          <Button
            type="button"
            className="h-[52px] w-full rounded-button px-6 text-sm leading-5 font-semibold"
            onClick={handleRegisterStub}
          >
            Создать аккаунт
          </Button>
          <Button
            type="button"
            variant="outline"
            className="h-[52px] w-full rounded-button border-border-strong bg-card px-6 text-sm leading-5 font-semibold text-foreground shadow-none hover:bg-secondary"
            onClick={() => navigate('/login')}
          >
            Войти
          </Button>
        </div>
      </main>
    </MobileShell>
  );
}
