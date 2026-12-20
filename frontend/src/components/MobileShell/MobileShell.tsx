import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

interface MobileShellProps {
  children: ReactNode;
  className?: string;
}

export function MobileShell({ children, className }: MobileShellProps) {
  return (
    <div
      className={cn(
        'relative flex min-h-[100dvh] w-full max-w-[390px] flex-col overflow-x-clip bg-surface-screen text-text-primary min-[440px]:shadow-shell',
        className,
      )}
    >
      {children}
    </div>
  );
}
