import { Bookmark, MoreHorizontal, Newspaper, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useAppDispatch } from '@/store';
import { showToast } from '@/store/uiSlice';

const tabBaseClass =
  'h-12 flex-1 flex-col gap-1 rounded-sm px-2 text-xs leading-4 font-medium text-zinc-600 hover:bg-transparent hover:text-foreground';

export function BottomTabBar() {
  const dispatch = useAppDispatch();

  const handleStubClick = (label: string) => {
    dispatch(showToast(`Раздел «${label}» скоро появится`));
  };

  return (
    <nav
      className="sticky bottom-0 z-20 flex items-center gap-1 border-t border-border bg-background px-3 pt-2 pb-[calc(6px+env(safe-area-inset-bottom,0px))]"
      aria-label="Основная навигация"
    >
      <Button
        type="button"
        variant="ghost"
        className={cn(
          tabBaseClass,
          'bg-secondary font-semibold text-foreground hover:bg-secondary',
        )}
        aria-current="page"
      >
        <Newspaper className="size-[18px]" strokeWidth={1.8} />
        <span>Лента</span>
      </Button>

      <Button
        type="button"
        variant="ghost"
        className={tabBaseClass}
        onClick={() => handleStubClick('Дайджест')}
      >
        <Sparkles className="size-[18px]" strokeWidth={1.8} />
        <span>Дайджест</span>
      </Button>

      <Button
        type="button"
        variant="ghost"
        className={tabBaseClass}
        onClick={() => handleStubClick('Избранное')}
      >
        <Bookmark className="size-[18px]" strokeWidth={1.8} />
        <span>Избранное</span>
      </Button>

      <Button
        type="button"
        variant="ghost"
        className={tabBaseClass}
        onClick={() => handleStubClick('Ещё')}
      >
        <MoreHorizontal className="size-[18px]" strokeWidth={1.8} />
        <span>Ещё</span>
      </Button>
    </nav>
  );
}
