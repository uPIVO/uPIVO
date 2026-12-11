import { Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { BookmarkButton } from '../../components/BookmarkButton/BookmarkButton';
import { MobileShell } from '../../components/MobileShell/MobileShell';
import { ReactionBar } from '../../components/ReactionBar/ReactionBar';
import { SourceBadge } from '../../components/SourceBadge/SourceBadge';
import { useAppDispatch } from '../../store';
import { showToast } from '../../store/uiSlice';
import styles from './WelcomePage.module.scss';

export function WelcomePage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const handleRegisterStub = () => {
    dispatch(showToast('Регистрация скоро появится'));
  };

  const noop = () => {};

  return (
    <MobileShell>
      <main className={styles.page}>
        <section className={styles.hero}>
          <div className={styles.brand}>
            <span className={styles.brandMark} aria-hidden="true">
              <Sparkles size={18} strokeWidth={1.8} />
            </span>
            <span>UPIVO</span>
          </div>

          <h1 className={styles.headline}>
            Все ваши каналы и{'\u00A0'}блоги
            <br />
            в{'\u00A0'}одной ленте
          </h1>

          <p className={styles.subtitle}>
            Telegram, Habr, Reddit и{'\u00A0'}YouTube без дубликатов и{'\u00A0'}шума.
            ИИ объединяет похожие посты и{'\u00A0'}собирает вечерний дайджест.
          </p>

          <div className={styles.previewCard} aria-label="Пример карточки ленты">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', minHeight: 44 }}>
              <SourceBadge isCluster itemsCount={4} />
              <BookmarkButton active={false} onToggle={noop} />
            </div>
            <p className={styles.previewTitle}>
              Вышел релиз новой модели с{'\u00A0'}локальным инференсом на{'\u00A0'}ноутбуке
            </p>
            <p className={styles.previewSummary}>
              Собрали главное из{'\u00A0'}Telegram, Reddit и{'\u00A0'}YouTube: бенчмарки
              и{'\u00A0'}требования к{'\u00A0'}памяти.
            </p>
            <div style={{ borderTop: '1px solid #e4e4e7', paddingTop: 12 }}>
              <ReactionBar
                leftSlot={<span className={styles.previewMeta}>Вчера</span>}
                onReact={noop}
              />
            </div>
          </div>
        </section>

        <div className={styles.actions}>
          <button
            type="button"
            className={styles.primaryBtn}
            onClick={handleRegisterStub}
          >
            Создать аккаунт
          </button>
          <button
            type="button"
            className={styles.secondaryBtn}
            onClick={() => navigate('/login')}
          >
            Войти
          </button>
        </div>
      </main>
    </MobileShell>
  );
}
