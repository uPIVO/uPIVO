import { Bookmark, MoreHorizontal, Newspaper, Sparkles } from 'lucide-react';
import { NavLink } from 'react-router-dom';
import { cn } from '@/lib/utils';

const TABS = [
  { to: '/feed', label: 'Лента', Icon: Newspaper },
  { to: '/digests', label: 'Дайджест', Icon: Sparkles },
  { to: '/favorites', label: 'Избранное', Icon: Bookmark },
  { to: '/profile', label: 'Ещё', Icon: MoreHorizontal },
] as const;

export function BottomTabBar() {
  return (
    <nav
      className="sticky bottom-0 z-20 flex min-h-[76px] shrink-0 items-center gap-1 border-t border-border-default bg-surface-elevated px-2.5 pt-2 pb-[calc(10px+env(safe-area-inset-bottom,0px))]"
      aria-label="Основная навигация"
    >
      {TABS.map(({ to, label, Icon }) => (
        <NavLink
          key={to}
          to={to}
          className={({ isActive }) =>
            cn(
              'flex min-h-[52px] flex-1 flex-col items-center justify-center gap-1 rounded-input px-1.5 py-1.5 text-caption-medium whitespace-nowrap transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
              isActive
                ? 'bg-action-primary-soft font-semibold text-action-primary'
                : 'text-text-secondary hover:bg-surface-subtle hover:text-text-primary',
            )
          }
        >
          {({ isActive }) => (
            <>
              <Icon
                className="size-5 shrink-0"
                strokeWidth={isActive ? 2.1 : 1.8}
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
