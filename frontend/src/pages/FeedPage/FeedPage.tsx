import { useEffect, useRef } from 'react';
import { Search, SlidersHorizontal } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { BottomTabBar } from '@/components/BottomTabBar/BottomTabBar';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { FeedCard } from '@/components/FeedCard/FeedCard';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { FeedSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  loadFeedPage,
  setScrollY,
  toggleBookmark,
  toggleReaction,
} from '@/store/feedSlice';
import {
  selectFeedCardItems,
  selectFeedError,
  selectFeedHasMore,
  selectFeedScrollY,
  selectFeedStatus,
} from '@/store/selectors';
import { showToast } from '@/store/uiSlice';

export function FeedPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const cardItems = useAppSelector(selectFeedCardItems);
  const status = useAppSelector(selectFeedStatus);
  const error = useAppSelector(selectFeedError);
  const hasMore = useAppSelector(selectFeedHasMore);
  const scrollY = useAppSelector(selectFeedScrollY);

  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const activeLoadRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (status === 'idle') {
      activeLoadRef.current = dispatch(loadFeedPage({ reset: true }));
    }
  }, [status, dispatch]);

  useEffect(() => {
    return () => {
      activeLoadRef.current?.abort();
      activeLoadRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (scrollY > 0 && cardItems.length > 0) {
      window.scrollTo(0, scrollY);
    }
  }, [scrollY, cardItems.length]);

  useEffect(() => {
    const node = sentinelRef.current;
    if (!node || !hasMore || status !== 'succeeded') {
      return;
    }
    if (typeof IntersectionObserver === 'undefined') {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          activeLoadRef.current = dispatch(loadFeedPage());
        }
      },
      { rootMargin: '200px' },
    );

    observer.observe(node);
    return () => observer.disconnect();
  }, [hasMore, status, dispatch]);

  const handleOpenItem = (itemId: number) => {
    dispatch(setScrollY(window.scrollY));
    navigate(`/item/${itemId}`);
  };

  const handleStub = (label: string) => {
    dispatch(showToast(`${label} скоро появится`));
  };

  return (
    <MobileShell>
      <TopBar
        variant="main"
        title="Лента"
        rightSlot={
          <>
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-11 rounded-xl border-border bg-card text-foreground shadow-none hover:bg-secondary"
              onClick={() => handleStub('Поиск')}
              aria-label="Поиск"
            >
              <Search className="size-5" strokeWidth={1.8} />
            </Button>
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-11 rounded-xl border-border bg-card text-foreground shadow-none hover:bg-secondary"
              onClick={() => handleStub('Фильтры')}
              aria-label="Фильтры"
            >
              <SlidersHorizontal className="size-5" strokeWidth={1.8} />
            </Button>
          </>
        }
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        {status === 'loading' && cardItems.length === 0 && (
          <FeedSkeleton count={4} />
        )}

        {status === 'failed' && cardItems.length === 0 && (
          <Card
            className="items-center gap-3 rounded-card border-border bg-secondary px-4 py-5 text-center shadow-none"
            role="alert"
          >
            <p className="m-0 text-sm text-zinc-600">
              {error ?? 'Не удалось загрузить ленту'}
            </p>
            <Button
              type="button"
              className="h-[52px] rounded-button px-5 text-sm font-semibold"
              onClick={() => {
                activeLoadRef.current = dispatch(loadFeedPage({ reset: true }));
              }}
            >
              Повторить
            </Button>
          </Card>
        )}

        {cardItems.map(({ item, targetRef, bookmarked, reaction }) => (
          <FeedCard
            key={item.id}
            item={item}
            bookmarked={bookmarked}
            reaction={reaction}
            onOpen={handleOpenItem}
            onToggleBookmark={() =>
              void dispatch(
                toggleBookmark({
                  targetType: targetRef.targetType,
                  targetId: targetRef.targetId,
                }),
              )
            }
            onReact={(nextReaction) =>
              void dispatch(
                toggleReaction({
                  targetType: targetRef.targetType,
                  targetId: targetRef.targetId,
                  reaction: nextReaction,
                }),
              )
            }
          />
        ))}

        {status === 'loadingMore' && (
          <div
            className="py-2 text-center text-[13px] text-muted-foreground"
            role="status"
          >
            Загружаем ещё…
          </div>
        )}

        {hasMore && status === 'succeeded' && (
          <div ref={sentinelRef} className="h-px w-full" aria-hidden="true" />
        )}

        {status === 'succeeded' && cardItems.length === 0 && (
          <EmptyState
            variant="empty"
            onAddSource={() => handleStub('Добавление источника')}
          />
        )}

        {status === 'succeeded' && cardItems.length > 0 && !hasMore && (
          <EmptyState
            variant="end"
            onAddSource={() => handleStub('Добавление источника')}
          />
        )}
      </main>

      <BottomTabBar />
    </MobileShell>
  );
}
