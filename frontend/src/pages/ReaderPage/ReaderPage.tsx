import { useEffect, useRef, useState } from 'react';
import { ExternalLink, ImageOff } from 'lucide-react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { SafeMarkdownText } from '@/components/SafeMarkdownText/SafeMarkdownText';
import { DetailSkeleton } from '@/components/Skeleton/Skeleton';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Separator } from '@/components/ui/separator';
import { DEMO_FEED_DETAILS, DEMO_FEED_ITEMS } from '@/guest/demoData';
import { getGuestFeedHydration } from '@/guest/guestFeedHelpers';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import { hydrateGuestFeed, loadItemDetail } from '@/store/feedSlice';
import {
  selectFeedItemDetail,
  selectFeedItemDetailError,
  selectFeedItemDetailStatus,
  selectIsGuestMode,
} from '@/store/selectors';
import {
  formatDomain,
  getSafeExternalUrl,
  isSafeImageUrl,
} from '@/utils/formatDomain';
import {
  estimateReadingTimeMinutes,
  formatFullDate,
  formatReadingTimeMeta,
} from '@/utils/formatTime';

const MAX_IMAGES = 10;

function formatCommentScore(score: number): string {
  return score > 0 ? `+${score}` : String(score);
}

export function ReaderPage() {
  const { id } = useParams<{ id: string }>();
  const itemId = Number(id);
  const location = useLocation();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsGuestMode);
  const storeDetail = useAppSelector((state) =>
    selectFeedItemDetail(state, itemId),
  );
  const status = useAppSelector((state) =>
    selectFeedItemDetailStatus(state, itemId),
  );
  const error = useAppSelector((state) =>
    selectFeedItemDetailError(state, itemId),
  );

  const [failedImageIds, setFailedImageIds] = useState<Record<number, boolean>>(
    {},
  );
  const activeRequestRef = useRef<{ abort: () => void } | null>(null);

  const detail = storeDetail ?? (isGuest ? DEMO_FEED_DETAILS[itemId] : undefined);

  useEffect(() => {
    if (!Number.isFinite(itemId) || itemId < 1) {
      return;
    }
    if (isGuest) {
      if (!storeDetail && DEMO_FEED_DETAILS[itemId]) {
        const hydration = getGuestFeedHydration();
        dispatch(
          hydrateGuestFeed({
            items: DEMO_FEED_ITEMS,
            detailsById: DEMO_FEED_DETAILS,
            bookmarkedKeys: hydration.bookmarkedKeys,
            reactionsByKey: hydration.reactionsByKey,
            hiddenIds: hydration.hiddenIds,
          }),
        );
      }
      return;
    }
    if (!storeDetail && status === 'idle') {
      activeRequestRef.current = dispatch(loadItemDetail(itemId));
    }
  }, [itemId, isGuest, storeDetail, status, dispatch]);

  useEffect(() => {
    return () => {
      activeRequestRef.current?.abort();
      activeRequestRef.current = null;
    };
  }, [itemId]);

  const handleBack = () => {
    if (
      typeof window !== 'undefined' &&
      window.history.length > 1 &&
      location.key !== 'default'
    ) {
      navigate(-1);
      return;
    }
    navigate(`/item/${itemId}`, { replace: true });
  };

  const isInvalidId = !Number.isFinite(itemId) || itemId < 1;
  const isGuestMissing = isGuest && !isInvalidId && !detail;
  const isNotFound =
    isInvalidId ||
    isGuestMissing ||
    (!detail && status === 'failed' && error === 'Материал не найден');

  if (isNotFound) {
    return (
      <MobileShell>
        <TopBar
          variant="reader"
          title="Первоисточник"
          onBack={() => navigate('/feed')}
        />
        <main className="flex flex-1 flex-col gap-4 p-4">
          <EmptyState
            variant="empty"
            title="Материал не найден"
            description="Возможно, пост был удалён или ссылка устарела."
            actionLabel="Вернуться в ленту"
            onAction={() => navigate('/feed')}
          />
        </main>
      </MobileShell>
    );
  }

  if (!detail && !isGuest && (status === 'loading' || status === 'idle')) {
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
        <main className="flex flex-1 flex-col gap-4 p-4">
          <EmptyState
            variant="error"
            title="Не удалось загрузить статью"
            description={error ?? 'Ошибка на сервере. Попробуйте ещё раз.'}
            actionLabel="Повторить"
            onAction={() => {
              activeRequestRef.current = dispatch(loadItemDetail(itemId));
            }}
          />
        </main>
      </MobileShell>
    );
  }

  if (!detail) {
    return null;
  }

  const displayTitle = detail.title?.trim() || 'Без названия';
  const bodyText = detail.body_text?.trim() ?? '';
  const fullDate = formatFullDate(detail.published_at);
  const readingMeta = formatReadingTimeMeta(
    estimateReadingTimeMinutes(bodyText || detail.summary),
    fullDate ? null : detail.published_at,
  );
  const metaParts = [detail.author, fullDate, readingMeta].filter(Boolean);
  const safeExternalUrl = getSafeExternalUrl(detail.original_url);
  const safeImages = (detail.images ?? [])
    .slice(0, MAX_IMAGES)
    .filter((img) => isSafeImageUrl(img.url) && !failedImageIds[img.id]);
  const comments = detail.comments ?? [];

  return (
    <MobileShell>
      <TopBar
        variant="reader"
        title={formatDomain(detail.original_url)}
        onBack={handleBack}
        externalUrl={safeExternalUrl ?? undefined}
      />

      <article className="flex flex-1 flex-col gap-4 p-4">
        <div>
          <SourceBadge
            sourceName={detail.source.name}
            sourceType={detail.source.type}
          />
        </div>

        <h1 className="m-0 break-words text-h2 text-text-primary">
          {displayTitle}
        </h1>

        {metaParts.length > 0 && (
          <div className="text-ui text-text-muted">
            {metaParts.join(' · ')}
          </div>
        )}

        <Separator className="my-0.5" />

        {bodyText ? (
          <div style={{ fontSize: 'var(--reading-font-size)' }}>
            <SafeMarkdownText
              text={bodyText}
              className="gap-3.5 leading-[1.65] text-text-primary"
            />
          </div>
        ) : (
          <Card className="gap-3 rounded-card border-border-default bg-surface-subtle p-4 shadow-none">
            {detail.summary && (
              <div style={{ fontSize: 'var(--reading-font-size)' }}>
                <SafeMarkdownText
                  text={detail.summary}
                  className="leading-[1.65] text-text-primary"
                />
              </div>
            )}
            <p className="m-0 text-body text-text-secondary">
              Полный текст статьи не сохранён в{'\u00A0'}приложении. Откройте
              оригинал в{'\u00A0'}браузере.
            </p>
            {safeExternalUrl && (
              <Button
                asChild
                className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
              >
                <a
                  href={safeExternalUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <ExternalLink className="size-[18px]" strokeWidth={2} />
                  <span>Открыть в браузере</span>
                </a>
              </Button>
            )}
          </Card>
        )}

        {(detail.images ?? []).length > 0 &&
          (safeImages.length > 0 ? (
            <section className="mt-1 flex flex-col gap-3" aria-label="Изображения">
              {safeImages.map((img) => (
                <figure key={img.id} className="m-0 flex flex-col gap-1.5">
                  <img
                    src={img.url}
                    alt={img.caption || displayTitle}
                    className="w-full rounded-card border border-border-default object-cover"
                    loading="lazy"
                    onError={() =>
                      setFailedImageIds((prev) => ({ ...prev, [img.id]: true }))
                    }
                  />
                  {img.caption && (
                    <figcaption className="text-caption text-text-muted">
                      {img.caption}
                    </figcaption>
                  )}
                </figure>
              ))}
            </section>
          ) : (
            <div className="flex items-center gap-3 rounded-card border border-dashed border-border-strong bg-surface-subtle/60 px-4 py-3 text-text-muted">
              <ImageOff className="size-[18px] shrink-0" strokeWidth={1.8} />
              <span className="text-caption">Изображение не загружено</span>
            </div>
          ))}

        {comments.length > 0 && (
          <section
            aria-label={`Комментарии (${comments.length})`}
            className="mt-2 flex flex-col gap-3 border-t border-border-default pt-4"
          >
            <h2 className="m-0 text-h3 text-text-primary">
              Комментарии ({comments.length})
            </h2>
            <div className="flex flex-col gap-3">
              {comments.map((comment) => {
                const depth = Math.max(0, Math.min(comment.reply_depth, 4));
                return (
                  <article
                    key={comment.id}
                    className={cn(
                      'flex flex-col gap-1 rounded-card border border-border-default bg-surface-card p-3',
                      depth > 0 && 'border-l-2 border-l-border-strong',
                    )}
                    style={depth > 0 ? { marginLeft: `${depth * 14}px` } : undefined}
                  >
                    <div className="flex flex-wrap items-center gap-1.5 text-caption text-text-muted">
                      <span className="font-semibold text-text-primary">
                        {comment.author_label?.trim() || 'Участник'}
                      </span>
                      {comment.published_at && (
                        <span>· {formatFullDate(comment.published_at)}</span>
                      )}
                      {comment.score !== null && comment.score !== undefined && (
                        <span className="ml-auto font-mono text-caption-medium text-text-muted">
                          {formatCommentScore(comment.score)}
                        </span>
                      )}
                    </div>
                    <p className="m-0 break-words text-body text-text-primary">
                      {comment.body_text}
                    </p>
                  </article>
                );
              })}
            </div>
          </section>
        )}
      </article>
    </MobileShell>
  );
}
