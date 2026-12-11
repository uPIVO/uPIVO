import { Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { MobileShell } from '../../components/MobileShell/MobileShell';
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
            Ваши источники — в{'\u00A0'}одной ленте
          </h1>

          <p className={styles.subtitle}>
            Собираем публикации из{'\u00A0'}Telegram, Habr, Reddit и{'\u00A0'}YouTube,
            группируем дубли и{'\u00A0'}делаем короткие выжимки.
          </p>

          <div className={styles.previewCard} aria-label="Пример карточки ленты">
            <div>
              <SourceBadge isCluster itemsCount={3} />
            </div>
            <p className={styles.previewTitle}>
              Вышел React 19.1 с{'\u00A0'}улучшенной диагностикой серверных
              компонентов
            </p>
            <p className={styles.previewSummary}>
              Команда обновила стек ошибок, ускорила гидратацию и{'\u00A0'}упростила
              отладку асинхронных переходов.
            </p>
            <span className={styles.previewMeta}>
              Habr · Telegram · Reddit · 14 мин назад
            </span>
          </div>
        </section>

        <div className={styles.actions}>
          <button
            type="button"
            className={styles.primaryBtn}
            onClick={() => navigate('/login')}
          >
            Войти
          </button>
          <button
            type="button"
            className={styles.secondaryBtn}
            onClick={handleRegisterStub}
          >
            Создать аккаунт
          </button>
        </div>
      </main>
    </MobileShell>
  );
}
