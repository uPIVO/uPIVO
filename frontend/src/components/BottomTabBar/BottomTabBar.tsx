import { AlignLeft, Book, Bookmark, MoreHorizontal } from 'lucide-react';
import { NavLink } from 'react-router-dom';
import { cn } from '@/lib/utils';

const TABS = [
  { to: '/feed', label: 'Лента', Icon: AlignLeft },
  { to: '/digests', label: 'Дайджест', Icon: Book },
  { to: '/favorites', label: 'Избранное', Icon: Bookmark },
  { to: '/profile', label: 'Ещё', Icon: MoreHorizontal },
] as const;

export function BottomTabBar() {
  return (
    <nav
      className="sticky bottom-0 z-20 flex min-h-[76px] shrink-0 items-center gap-1 border-t border-border-default bg-surface-elevated px-3 pt-2 pb-[calc(10px+env(safe-area-inset-bottom,0px))]"
      aria-label="Основная навигация"
    >
      {TABS.map(({ to, label, Icon }) => (
        <NavLink
          key={to}
          to={to}
          className={({ isActive }) =>
            cn(
              'flex min-h-[48px] flex-1 flex-col items-center justify-center gap-1 rounded-sm px-1.5 py-1.5 whitespace-nowrap transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
              isActive
                ? 'bg-action-primary-soft text-caption-semibold text-action-primary'
                : 'text-caption-medium text-text-secondary hover:bg-surface-subtle hover:text-text-primary',
            )
          }
        >
          {({ isActive }) => (
            <>
              <Icon
                className="size-[18px] shrink-0"
                strokeWidth={isActive ? 1.9 : 1.6}
                aria-hidden="true"
              />
              <span>{label}</span>
            </>
          )}
        </NavLink>
      ))}
    </nav>
  );
}
