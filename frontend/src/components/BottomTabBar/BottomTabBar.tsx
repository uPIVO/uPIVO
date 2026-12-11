import { Bookmark, MoreHorizontal, Newspaper, Sparkles } from 'lucide-react';
import { useAppDispatch } from '../../store';
import { showToast } from '../../store/uiSlice';
import styles from './BottomTabBar.module.scss';

export function BottomTabBar() {
  const dispatch = useAppDispatch();

  const handleStubClick = (label: string) => {
    dispatch(showToast(`Раздел «${label}» скоро появится`));
  };

  return (
    <nav className={styles.tabBar} aria-label="Основная навигация">
      <button
        type="button"
        className={`${styles.tab} ${styles.active}`}
        aria-current="page"
      >
        <Newspaper size={18} strokeWidth={1.8} />
        <span>Лента</span>
      </button>

      <button
        type="button"
        className={styles.tab}
        onClick={() => handleStubClick('Дайджест')}
      >
        <Sparkles size={18} strokeWidth={1.8} />
        <span>Дайджест</span>
      </button>

      <button
        type="button"
        className={styles.tab}
        onClick={() => handleStubClick('Избранное')}
      >
        <Bookmark size={18} strokeWidth={1.8} />
        <span>Избранное</span>
      </button>

      <button
        type="button"
        className={styles.tab}
        onClick={() => handleStubClick('Ещё')}
      >
        <MoreHorizontal size={18} strokeWidth={1.8} />
        <span>Ещё</span>
      </button>
    </nav>
  );
}
