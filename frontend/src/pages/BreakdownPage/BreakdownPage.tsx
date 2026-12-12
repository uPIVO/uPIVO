import { Fragment, useState } from 'react';
import { useEffect } from 'react';
import {
  BookOpen,
  ChevronDown,
  ExternalLink,
  ImageOff,
  MoreHorizontal,
  Share2,
} from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { BookmarkButton } from '../../components/BookmarkButton/BookmarkButton';
import { MobileShell } from '../../components/MobileShell/MobileShell';
import { ReactionBar } from '../../components/ReactionBar/ReactionBar';
import { SafeMarkdownText } from '../../components/SafeMarkdownText/SafeMarkdownText';
import { DetailSkeleton } from '../../components/Skeleton/Skeleton';
import { SourceBadge } from '../../components/SourceBadge/SourceBadge';
import { TopBar } from '../../components/TopBar/TopBar';
import { useAppDispatch, useAppSelector } from '../../store';
import {
  loadItemDetail,
  toggleBookmark,
  toggleReaction,
} from '../../store/feedSlice';
import { showToast } from '../../store/uiSlice';
import {
  getTargetRef,
  type CommunityOpinion,
  type FeedItemDetail,
  type FeedItemImage,
  type SourceComment,
} from '../../types/api';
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

function isSafeImageUrl(url: string | null | undefined): boolean {
  if (!url) {
    return false;
  }
  if (url.startsWith('/') && !url.startsWith('//')) {
    return true;
  }
  return getSafeExternalUrl(url) !== null;
}

function formatCommentScore(score: number): string {
  return score > 0 ? `+${score}` : String(score);
}

function MediaBlock({
  itemId,
  title,
  sourceName,
  images,
  failedImageIds,
  onImageError,
}: {
  itemId: number;
  title: string;
  sourceName: string;
  images: FeedItemImage[];
  failedImageIds: Record<string, boolean>;
  onImageError: (imageKey: string) => void;
}) {
  const visibleImages = images.filter(
    (img) => isSafeImageUrl(img.url) && !failedImageIds[`${itemId}:${img.id}`],
  );

  if (visibleImages.length === 0) {
    return (
      <div className={styles.mediaPlaceholder}>
        <ImageOff
          size={18}
          strokeWidth={1.8}
          className={styles.mediaPlaceholderIcon}
          aria-hidden="true"
        />
        <div className={styles.mediaPlaceholderBody}>
          <span className={styles.mediaPlaceholderTitle}>
            Материал: {sourceName}
          </span>
          <span className={styles.mediaPlaceholderSub}>
            Изображение не загружено
          </span>
        </div>
      </div>
    );
  }

  return (
    <section className={styles.mediaList} aria-label="Изображения">
      {visibleImages.map((img, index) => {
        const imageKey = `${itemId}:${img.id}`;
        return (
          <figure key={img.id} className={styles.mediaFigure}>
            <img
              src={img.url}
              alt={img.caption || title}
              loading={index === 0 ? undefined : 'lazy'}
              className={styles.mediaImage}
              onError={() => onImageError(imageKey)}
            />
            {img.caption && (
              <figcaption className={styles.imageCaption}>
                {img.caption}
              </figcaption>
            )}
          </figure>
        );
      })}
    </section>
  );
}

function OpinionSection({
  opinion,
}: {
  opinion?: CommunityOpinion | null;
}) {
  const summary = opinion?.summary?.trim();

  return (
    <section className={styles.opinionCard} aria-label="Мнение сообщества">
      <div className={styles.opinionHeader}>
        <h2 className={styles.opinionHeading}>Мнение сообщества</h2>
        {opinion && (
          <span className={styles.opinionMeta}>
            · по {opinion.comment_count} комментариям
          </span>
        )}
      </div>
      {summary ? (
        <div className={styles.opinionBody}>
          <SafeMarkdownText text={summary} />
        </div>
      ) : (
        <p
          className={styles.opinionEmpty}
          aria-label="Мнение сообщества не загружено"
        >
          {'\u00A0'}
        </p>
      )}
    </section>
  );
}

function CommentsSection({ comments }: { comments?: SourceComment[] }) {
  if (!comments || comments.length === 0) {
    return null;
  }

  return (
    <details className={styles.commentsDetails}>
      <summary className={styles.commentsSummary}>
        <span>Показать комментарии ({comments.length})</span>
        <ChevronDown
          size={16}
          strokeWidth={1.8}
          className={styles.commentsChevron}
          aria-hidden="true"
        />
      </summary>
      <div className={styles.commentsList}>
        {comments.map((comment) => {
          const depth = Math.max(0, Math.min(comment.reply_depth, 4));
          const hasScore =
            comment.score !== null && comment.score !== undefined;
          return (
            <article
              key={comment.id}
              className={
                depth > 0
                  ? `${styles.commentItem} ${styles.commentReply}`
                  : styles.commentItem
              }
              style={depth > 0 ? { marginLeft: `${depth * 14}px` } : undefined}
            >
              <div className={styles.commentMeta}>
                <span className={styles.commentAuthor}>
                  {comment.author_label?.trim() || 'Участник'}
                </span>
                {comment.published_at && (
                  <span className={styles.commentTime}>
                    · {formatRelativeTime(comment.published_at)}
                  </span>
                )}
                {hasScore && (
                  <span className={styles.commentScore}>
                    {formatCommentScore(comment.score as number)}
                  </span>
                )}
              </div>
              <p className={styles.commentBody}>{comment.body_text}</p>
            </article>
          );
        })}
      </div>
    </details>
  );
}

export function BreakdownPage() {
  const { id } = useParams<{ id: string }>();
  const itemId = Number(id);
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const [failedImageIds, setFailedImageIds] = useState<
    Record<string, boolean>
  >({});

  const detail = useAppSelector((state) => state.feed.detailsById[itemId]);
  const status = useAppSelector(
    (state) => state.feed.detailStatus[itemId] ?? 'idle',
  );
  const error = useAppSelector((state) => state.feed.detailError[itemId]);
  const bookmarkedKeys = useAppSelector((state) => state.feed.bookmarkedKeys);
  const reactionsByKey = useAppSelector((state) => state.feed.reactionsByKey);

  useEffect(() => {
    if (!Number.isFinite(itemId) || itemId < 1) {
      return;
    }
    if (!detail && status === 'idle') {
      void dispatch(loadItemDetail(itemId));
    }
  }, [itemId, detail, status, dispatch]);

  const handleBack = () => {
    navigate('/feed');
  };

  const handleStub = (label: string) => {
    dispatch(showToast(`${label} скоро появится`));
  };

  const handleImageError = (imageKey: string) => {
    setFailedImageIds((prev) => ({ ...prev, [imageKey]: true }));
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
              onClick={() => void dispatch(loadItemDetail(itemId))}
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
  const bookmarked = Boolean(bookmarkedKeys[ref.targetKey]);
  const reaction = reactionsByKey[ref.targetKey];
  const deepSummary = detail.deep_summary?.trim();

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
    const footerLinks = Array.from(
      new Map(
        detail.related_items
          .map((sourceItem) => {
            const safeUrl = getSafeExternalUrl(sourceItem.original_url);
            return safeUrl
              ? ([safeUrl, { name: sourceItem.source.name, url: safeUrl }] as [
                  string,
                  { name: string; url: string },
                ])
              : null;
          })
          .filter(
            (entry): entry is [string, { name: string; url: string }] =>
              entry !== null,
          ),
      ).values(),
    );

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

          <MediaBlock
            itemId={detail.id}
            title={detail.title}
            sourceName={detail.source.name}
            images={detail.images ?? []}
            failedImageIds={failedImageIds}
            onImageError={handleImageError}
          />

          {deepSummary ? (
            <section className={styles.summaryCard} aria-label="Глубокий разбор">
              <div className={styles.summaryMarkdown}>
                <SafeMarkdownText text={deepSummary} />
              </div>
            </section>
          ) : (
            detail.summary && (
              <section className={styles.summaryCard} aria-label="Сводка">
                <div className={styles.summaryMarkdown}>
                  <SafeMarkdownText text={detail.summary} />
                </div>
              </section>
            )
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

          <OpinionSection opinion={detail.community_opinion} />

          <CommentsSection comments={detail.comments} />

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
              const itemSummary = sourceItem.summary?.trim();
              const showItemSummary =
                Boolean(itemSummary) && itemSummary !== '...';
              return (
                <div key={sourceItem.id} className={styles.sourceCard}>
                  <div className={styles.sourceInfo}>
                    <span className={styles.sourceMeta}>
                      {sourceItem.source.name} ·{' '}
                      {formatRelativeTime(sourceItem.published_at)}
                    </span>
                    <p className={styles.sourceTitle}>{sourceItem.title}</p>
                    {showItemSummary && (
                      <p className={styles.sourceSummary}>
                        <SafeMarkdownText text={itemSummary as string} inline />
                      </p>
                    )}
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

          {footerLinks.length > 0 && (
            <footer className={styles.sourcesFooter}>
              <span className={styles.sourcesFooterLabel}>Источники:</span>{' '}
              {footerLinks.map((link, index) => (
                <Fragment key={link.url}>
                  {index > 0 && ', '}
                  <a
                    href={link.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={styles.sourcesFooterLink}
                  >
                    {link.name}
                  </a>
                </Fragment>
              ))}
            </footer>
          )}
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

        <MediaBlock
          itemId={detail.id}
          title={detail.title}
          sourceName={detail.source.name}
          images={detail.images ?? []}
          failedImageIds={failedImageIds}
          onImageError={handleImageError}
        />

        {deepSummary ? (
          <section className={styles.summaryCard} aria-label="Глубокий разбор">
            <div className={styles.summaryMarkdown}>
              <SafeMarkdownText text={deepSummary} />
            </div>
          </section>
        ) : (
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
        )}

        <OpinionSection opinion={detail.community_opinion} />

        <CommentsSection comments={detail.comments} />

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
