import { KeyRound } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';

export function SessionExpiredPage() {
  const navigate = useNavigate();

  return (
    <MobileShell>
      <TopBar variant="main" title="Сессия истекла" />
      <main className="flex flex-1 flex-col justify-center p-4">
        <EmptyState
          variant="error"
          title="Сессия истекла"
          description="Срок действия вашей сессии закончился. Войдите снова, чтобы продолжить работу с лентой и настройками."
          actionLabel="Войти снова"
          onAction={() => navigate('/login', { replace: true })}
          icon={
            <KeyRound
              className="size-5 text-status-danger"
              strokeWidth={1.8}
            />
          }
        />
      </main>
    </MobileShell>
  );
}
