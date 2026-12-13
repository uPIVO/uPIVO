import type { ReactNode } from 'react';

interface MobileShellProps {
  children: ReactNode;
}

export function MobileShell({ children }: MobileShellProps) {
  return (
    <div className="relative flex min-h-[100dvh] w-full max-w-[390px] flex-col overflow-x-clip bg-background min-[440px]:shadow-shell">
      {children}
    </div>
  );
}
