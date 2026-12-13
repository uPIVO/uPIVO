import { useEffect, useRef } from 'react';
import { Search, SlidersHorizontal } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { BottomTabBar } from '../../components/BottomTabBar/BottomTabBar';
import { EmptyState } from '../../components/EmptyState/EmptyState';
import { FeedCard } from '../../components/FeedCard/FeedCard';
import { MobileShell } from '../../components/MobileShell/MobileShell';
import { FeedSkeleton } from '../../components/Skeleton/Skeleton';
import { TopBar } from '../../components/TopBar/TopBar';
import { useAppDispatch, useAppSelector } from '../../store';
import {
  loadFeedPage,
  setScrollY,
  toggleBookmark,
  toggleReaction,
} from '../../store/feedSlice';
import {
  selectFeedCardItems,
  selectFeedError,
  selectFeedHasMore,
  selectFeedScrollY,
  selectFeedStatus,
} from '../../store/selectors';
import { showToast } from '../../store/uiSlice';
import styles from './FeedPage.module.scss';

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
            <button
              type="button"
              className={styles.iconBtn}
              onClick={() => handleStub('Поиск')}
              aria-label="Поиск"
            >
              <Search size={20} strokeWidth={1.8} />
            </button>
            <button
              type="button"
              className={styles.iconBtn}
              onClick={() => handleStub('Фильтры')}
              aria-label="Фильтры"
            >
              <SlidersHorizontal size={20} strokeWidth={1.8} />
            </button>
          </>
        }
      />

      <main className={styles.content}>
        {status === 'loading' && cardItems.length === 0 && (
          <FeedSkeleton count={4} />
        )}

        {status === 'failed' && cardItems.length === 0 && (
          <div className={styles.errorCard} role="alert">
            <p className={styles.errorText}>
              {error ?? 'Не удалось загрузить ленту'}
            </p>
            <button
              type="button"
              className={styles.retryBtn}
              onClick={() => {
                activeLoadRef.current = dispatch(loadFeedPage({ reset: true }));
              }}
            >
              Повторить
            </button>
          </div>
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
          <div className={styles.loadingMore} role="status">
            Загружаем ещё…
          </div>
        )}

        {hasMore && status === 'succeeded' && (
          <div ref={sentinelRef} className={styles.sentinel} aria-hidden="true" />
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
