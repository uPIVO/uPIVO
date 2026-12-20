import { useNavigate } from 'react-router-dom';
import { BottomTabBar } from '@/components/BottomTabBar/BottomTabBar';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';

export interface PlaceholderPageProps {
  title: string;
  description?: string;
  showBack?: boolean;
  showTabBar?: boolean;
  backTo?: string;
}

export function PlaceholderPage({
  title,
  description = 'Экран подготовлен к реализации.',
  showBack = true,
  showTabBar = false,
  backTo = '/feed',
}: PlaceholderPageProps) {
  const navigate = useNavigate();

  return (
    <MobileShell>
      <TopBar
        variant={showBack ? 'back' : 'main'}
        title={title}
        onBack={showBack ? () => navigate(backTo) : undefined}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <Card className="items-center gap-3 rounded-card border-border-default bg-surface-card p-6 text-center shadow-none">
          <h2 className="m-0 text-h3 text-text-primary">{title}</h2>
          <p className="m-0 max-w-[280px] text-body text-text-secondary">
            {description}
          </p>
          <Button
            type="button"
            variant="outline"
            className="h-12 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
            onClick={() => navigate('/feed')}
          >
            В ленту
          </Button>
        </Card>
      </main>

      {showTabBar && <BottomTabBar />}
    </MobileShell>
  );
}
