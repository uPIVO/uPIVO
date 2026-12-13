import { useEffect, useRef } from 'react';
import { BookOpen, ExternalLink, MoreHorizontal, Share2 } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { BookmarkButton } from '../../components/BookmarkButton/BookmarkButton';
import { MobileShell } from '../../components/MobileShell/MobileShell';
import { ReactionBar } from '../../components/ReactionBar/ReactionBar';
import { DetailSkeleton } from '../../components/Skeleton/Skeleton';
import { SourceBadge } from '../../components/SourceBadge/SourceBadge';
import { TopBar } from '../../components/TopBar/TopBar';
import { useAppDispatch, useAppSelector } from '../../store';
import {
  loadItemDetail,
  toggleBookmark,
  toggleReaction,
} from '../../store/feedSlice';
import {
  selectFeedItemDetail,
  selectFeedItemDetailError,
  selectFeedItemDetailStatus,
  selectIsItemBookmarked,
  selectItemReaction,
} from '../../store/selectors';
import { showToast } from '../../store/uiSlice';
import { getTargetRef, type FeedItemDetail } from '../../types/api';
import { getSafeExternalUrl } from '../../utils/formatDomain';
import { formatFullDate, formatRelativeTime } from '../../utils/formatTime';
import styles from './BreakdownPage.module.scss';

function parseTakeaways(summary: string | null): string[] {
  if (!summary) {
    return [];
  }
  const lines = summary
    .split(/\n+/)
    .map((line) => line.replace(/^[-•*]\s*/, '').trim())
    .filter(Boolean);
  return lines;
}

function extractEntityChips(detail: FeedItemDetail): string[] {
  const chips: string[] = [];
  if (detail.tags?.length) {
    chips.push(...detail.tags);
  }
  if (detail.extracted_entities) {
    for (const value of Object.values(detail.extracted_entities)) {
      if (Array.isArray(value)) {
        for (const entry of value) {
          if (typeof entry === 'string' && entry.trim()) {
            chips.push(entry.trim());
          }
        }
      }
    }
  }
  return Array.from(new Set(chips)).slice(0, 8);
}

export function BreakdownPage() {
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
  const bookmarked = useAppSelector((state) =>
    selectIsItemBookmarked(state, itemId),
  );
  const reaction = useAppSelector((state) => selectItemReaction(state, itemId));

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
    navigate('/feed');
  };

  const handleStub = (label: string) => {
    dispatch(showToast(`${label} скоро появится`));
  };

  if (!Number.isFinite(itemId) || itemId < 1) {
    return (
      <MobileShell>
        <TopBar variant="back" title="Разбор" onBack={handleBack} />
        <main className={styles.content}>
          <div className={styles.errorBox}>
            <p className={styles.errorText}>Материал не найден</p>
            <button
              type="button"
              className={styles.retryBtn}
              onClick={handleBack}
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
        <TopBar variant="back" title="Разбор" onBack={handleBack} />
        <DetailSkeleton />
      </MobileShell>
    );
  }

  if (!detail && status === 'failed') {
    return (
      <MobileShell>
        <TopBar variant="back" title="Разбор" onBack={handleBack} />
        <main className={styles.content}>
          <div className={styles.errorBox} role="alert">
            <p className={styles.errorText}>
              {error ?? 'Не удалось загрузить разбор'}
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

  const ref = getTargetRef(detail);

  const onToggleBookmark = () =>
    void dispatch(
      toggleBookmark({
        targetType: ref.targetType,
        targetId: ref.targetId,
      }),
    );

  const onReact = (nextReaction: 'interested' | 'not_interested') =>
    void dispatch(
      toggleReaction({
        targetType: ref.targetType,
        targetId: ref.targetId,
        reaction: nextReaction,
      }),
    );

  if (detail.is_cluster) {
    const chips = extractEntityChips(detail);
    const sourcesCount = detail.related_items.length || detail.items_count;

    return (
      <MobileShell>
        <TopBar
          variant="cluster"
          title="Разбор новости"
          onBack={handleBack}
          rightSlot={
            <>
              <BookmarkButton active={bookmarked} onToggle={onToggleBookmark} />
              <button
                type="button"
                className={styles.iconBtn}
                onClick={() => handleStub('Поделиться')}
                aria-label="Поделиться"
              >
                <Share2 size={19} strokeWidth={1.8} />
              </button>
              <button
                type="button"
                className={styles.iconBtn}
                onClick={() => handleStub('Дополнительные действия')}
                aria-label="Ещё"
              >
                <MoreHorizontal size={20} strokeWidth={1.8} />
              </button>
            </>
          }
        />

        <main className={styles.content}>
          <div className={styles.metaRow}>
            <SourceBadge
              isCluster
              clusterPrefix="Объединено"
              itemsCount={sourcesCount}
            />
            {detail.published_at && (
              <span className={styles.metaText}>
                {formatFullDate(detail.published_at)}
              </span>
            )}
          </div>

          <h1 className={styles.title}>{detail.title}</h1>

          {detail.summary && (
            <section className={styles.summaryCard} aria-label="Сводка">
              <p className={styles.summaryText}>{detail.summary}</p>
            </section>
          )}

          {chips.length > 0 && (
            <div className={styles.chips} aria-label="Ключевые темы">
              {chips.map((chip) => (
                <span key={chip} className={styles.chip}>
                  {chip}
                </span>
              ))}
            </div>
          )}

          <div className={styles.actionBar}>
            <ReactionBar
              leftSlot={<span>Оцените разбор</span>}
              reaction={reaction}
              onReact={onReact}
            />
          </div>

          <section className={styles.sourcesSection}>
            <h2 className={styles.sourcesHeading}>
              Источники ({sourcesCount})
            </h2>

            {detail.related_items.map((sourceItem) => {
              const safeUrl = getSafeExternalUrl(sourceItem.original_url);
              return (
                <div key={sourceItem.id} className={styles.sourceCard}>
                  <div className={styles.sourceInfo}>
                    <span className={styles.sourceMeta}>
                      {sourceItem.source.name} ·{' '}
                      {formatRelativeTime(sourceItem.published_at)}
                    </span>
                    <p className={styles.sourceTitle}>{sourceItem.title}</p>
                  </div>
                  {safeUrl && (
                    <a
                      href={safeUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className={styles.iconBtn}
                      aria-label={`Открыть ${sourceItem.source.name}`}
                    >
                      <ExternalLink size={18} strokeWidth={1.8} />
                    </a>
                  )}
                </div>
              );
            })}
          </section>
        </main>
      </MobileShell>
    );
  }

  const takeaways = parseTakeaways(detail.summary);

  return (
    <MobileShell>
      <TopBar variant="back" title="Разбор" onBack={handleBack} />

      <main className={styles.content}>
        <div className={styles.metaRow}>
          <SourceBadge
            sourceName={detail.source.name}
            sourceType={detail.source.type}
          />
          {detail.published_at && (
            <span className={styles.metaText}>
              {formatFullDate(detail.published_at)}
            </span>
          )}
          {detail.author && (
            <span className={styles.metaText}>· {detail.author}</span>
          )}
        </div>

        <h1 className={styles.title}>{detail.title}</h1>

        <section
          className={styles.summaryCard}
          aria-label="Ключевые выводы ИИ"
        >
          <h2 className={styles.summaryHeading}>Ключевые выводы ИИ</h2>
          {takeaways.length > 1 ? (
            <ul className={styles.bulletList}>
              {takeaways.map((point, index) => (
                <li key={index}>{point}</li>
              ))}
            </ul>
          ) : (
            <p className={styles.summaryText}>
              {takeaways[0] ?? 'Выжимка для этого материала пока не готова.'}
            </p>
          )}
        </section>

        <div className={styles.actionBar}>
          <ReactionBar
            leftSlot={
              <BookmarkButton active={bookmarked} onToggle={onToggleBookmark} />
            }
            reaction={reaction}
            onReact={onReact}
          />
        </div>

        <button
          type="button"
          className={styles.primaryCta}
          onClick={() => navigate(`/item/${detail.id}/source_reader`)}
        >
          <BookOpen size={18} strokeWidth={2} />
          <span>Открыть первоисточник</span>
        </button>
      </main>
    </MobileShell>
  );
}
