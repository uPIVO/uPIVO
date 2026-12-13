import { useEffect, useRef } from 'react';
import { ExternalLink } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { MobileShell } from '../../components/MobileShell/MobileShell';
import { DetailSkeleton } from '../../components/Skeleton/Skeleton';
import { SourceBadge } from '../../components/SourceBadge/SourceBadge';
import { TopBar } from '../../components/TopBar/TopBar';
import { useAppDispatch, useAppSelector } from '../../store';
import { loadItemDetail } from '../../store/feedSlice';
import {
  selectFeedItemDetail,
  selectFeedItemDetailError,
  selectFeedItemDetailStatus,
} from '../../store/selectors';
import { formatDomain, getSafeExternalUrl } from '../../utils/formatDomain';
import { formatFullDate } from '../../utils/formatTime';
import styles from './ReaderPage.module.scss';

export function ReaderPage() {
  const { id } = useParams<{ id: string }>();
  const itemId = Number(id);
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const detail = useAppSelector((state) => selectFeedItemDetail(state, itemId));
  const status = useAppSelector((state) =>
    selectFeedItemDetailStatus(state, itemId),
  );
  const error = useAppSelector((state) =>
    selectFeedItemDetailError(state, itemId),
  );

  const activeRequestRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (!Number.isFinite(itemId) || itemId < 1) {
      return;
    }
    if (!detail && status === 'idle') {
      activeRequestRef.current = dispatch(loadItemDetail(itemId));
    }
  }, [itemId, detail, status, dispatch]);

  useEffect(() => {
    return () => {
      activeRequestRef.current?.abort();
      activeRequestRef.current = null;
    };
  }, [itemId]);

  const handleBack = () => {
    navigate(`/item/${itemId}`);
  };

  if (!Number.isFinite(itemId) || itemId < 1) {
    return (
      <MobileShell>
        <TopBar
          variant="reader"
          title="Первоисточник"
          onBack={() => navigate('/feed')}
        />
        <main className={styles.content}>
          <div className={styles.errorBox}>
            <p className={styles.fallbackText}>Материал не найден</p>
            <button
              type="button"
              className={styles.retryBtn}
              onClick={() => navigate('/feed')}
            >
              Вернуться в ленту
            </button>
          </div>
        </main>
      </MobileShell>
    );
  }

  if (!detail && (status === 'loading' || status === 'idle')) {
    return (
      <MobileShell>
        <TopBar variant="reader" title="Загрузка…" onBack={handleBack} />
        <DetailSkeleton />
      </MobileShell>
    );
  }

  if (!detail && status === 'failed') {
    return (
      <MobileShell>
        <TopBar variant="reader" title="Первоисточник" onBack={handleBack} />
        <main className={styles.content}>
          <div className={styles.errorBox} role="alert">
            <p className={styles.fallbackText}>
              {error ?? 'Не удалось загрузить статью'}
            </p>
            <button
              type="button"
              className={styles.retryBtn}
              onClick={() => {
                activeRequestRef.current = dispatch(loadItemDetail(itemId));
              }}
            >
              Повторить
            </button>
          </div>
        </main>
      </MobileShell>
    );
  }

  if (!detail) {
    return null;
  }

  const paragraphs = detail.body_text
    ? detail.body_text
        .split(/\n{2,}|\r\n\r\n/)
        .map((chunk) => chunk.trim())
        .filter(Boolean)
    : [];

  const metaParts = [detail.author, formatFullDate(detail.published_at)].filter(
    Boolean,
  );

  const safeExternalUrl = getSafeExternalUrl(detail.original_url);

  return (
    <MobileShell>
      <TopBar
        variant="reader"
        title={formatDomain(detail.original_url)}
        onBack={handleBack}
        externalUrl={safeExternalUrl ?? undefined}
      />

      <article className={styles.content}>
        <div>
          <SourceBadge
            sourceName={detail.source.name}
            sourceType={detail.source.type}
          />
        </div>

        <h1 className={styles.title}>{detail.title}</h1>

        {metaParts.length > 0 && (
          <div className={styles.meta}>{metaParts.join(' · ')}</div>
        )}

        <hr className={styles.divider} />

        {paragraphs.length > 0 ? (
          <div className={styles.body}>
            {paragraphs.map((text, index) => (
              <p key={index} className={styles.paragraph}>
                {text}
              </p>
            ))}
          </div>
        ) : (
          <div className={styles.fallbackCard}>
            {detail.summary && (
              <p className={styles.paragraph}>{detail.summary}</p>
            )}
            <p className={styles.fallbackText}>
              Полный текст статьи не сохранён в{'\u00A0'}приложении. Откройте
              оригинал в{'\u00A0'}браузере.
            </p>
            {safeExternalUrl && (
              <a
                href={safeExternalUrl}
                target="_blank"
                rel="noopener noreferrer"
                className={styles.externalCta}
              >
                <ExternalLink size={18} strokeWidth={2} />
                <span>Открыть в браузере</span>
              </a>
            )}
          </div>
        )}

        {detail.images.length > 0 && (
          <div className={styles.images}>
            {detail.images.map((img) => (
              <img
                key={img.id}
                src={img.url}
                alt={detail.title}
                className={styles.image}
                loading="lazy"
              />
            ))}
          </div>
        )}
      </article>
    </MobileShell>
  );
}
