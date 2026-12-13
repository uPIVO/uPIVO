import { Fragment, useEffect, useRef, useState } from 'react';
import {
  BookOpen,
  ChevronDown,
  ExternalLink,
  ImageOff,
  MoreHorizontal,
  Share2,
} from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { BookmarkButton } from '@/components/BookmarkButton/BookmarkButton';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { ReactionBar } from '@/components/ReactionBar/ReactionBar';
import { SafeMarkdownText } from '@/components/SafeMarkdownText/SafeMarkdownText';
import { DetailSkeleton } from '@/components/Skeleton/Skeleton';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { TopBar } from '@/components/TopBar/TopBar';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  loadItemDetail,
  toggleBookmark,
  toggleReaction,
} from '@/store/feedSlice';
import {
  selectFeedItemDetail,
  selectFeedItemDetailError,
  selectFeedItemDetailStatus,
  selectIsItemBookmarked,
  selectItemReaction,
} from '@/store/selectors';
import { showToast } from '@/store/uiSlice';
import {
  getTargetRef,
  type CommunityOpinion,
  type FeedItemDetail,
  type FeedItemImage,
  type SourceComment,
} from '@/types/api';
import {
  getSafeExternalUrl,
  pluralizeCommentsBy,
} from '@/utils/formatDomain';
import { formatFullDate, formatRelativeTime } from '@/utils/formatTime';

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
  if (images.length === 0) {
    return null;
  }

  const visibleImages = images.filter(
    (img) => isSafeImageUrl(img.url) && !failedImageIds[`${itemId}:${img.id}`],
  );

  if (visibleImages.length === 0) {
    return (
      <div className="flex items-center gap-3 rounded-card border border-dashed border-border-strong bg-secondary/60 px-4 py-3.5 text-muted-foreground">
        <ImageOff
          className="size-[18px] shrink-0"
          strokeWidth={1.8}
          aria-hidden="true"
        />
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="truncate text-sm font-medium text-foreground">
            Материал: {sourceName}
          </span>
          <span className="text-xs text-muted-foreground">
            Изображение не загружено
          </span>
        </div>
      </div>
    );
  }

  return (
    <section className="flex flex-col gap-3" aria-label="Изображения">
      {visibleImages.map((img, index) => {
        const imageKey = `${itemId}:${img.id}`;
        return (
          <figure key={img.id} className="m-0 flex flex-col gap-1.5">
            <img
              src={img.url}
              alt={img.caption || title}
              loading={index === 0 ? undefined : 'lazy'}
              className="w-full rounded-card border border-border object-cover"
              onError={() => onImageError(imageKey)}
            />
            {img.caption && (
              <figcaption className="text-xs leading-4 text-muted-foreground">
                {img.caption}
              </figcaption>
            )}
          </figure>
        );
      })}
    </section>
  );
}

function OpinionSection({ opinion }: { opinion?: CommunityOpinion | null }) {
  const summary = opinion?.summary?.trim();

  return (
    <section aria-label="Мнение сообщества">
      <Card className="gap-2 rounded-card border-border bg-secondary p-4 shadow-none">
        <div className="flex flex-wrap items-baseline gap-1.5">
          <h2 className="m-0 text-sm leading-5 font-semibold text-foreground">
            Мнение сообщества
          </h2>
          {opinion && (
            <span className="text-xs leading-4 text-muted-foreground">
              · {pluralizeCommentsBy(opinion.comment_count)}
            </span>
          )}
        </div>
        {summary ? (
          <SafeMarkdownText
            text={summary}
            className="text-sm leading-5 font-normal text-foreground"
          />
        ) : (
          <p className="m-0 text-sm leading-5 text-muted-foreground">
            Мнение сообщества пока не сформировано.
          </p>
        )}
      </Card>
    </section>
  );
}

function CommentsSection({ comments }: { comments?: SourceComment[] }) {
  if (!comments || comments.length === 0) {
    return null;
  }

  return (
    <details className="group rounded-card border border-border bg-card">
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 px-4 py-3 text-sm font-medium text-foreground [&::-webkit-details-marker]:hidden">
        <span>Показать комментарии ({comments.length})</span>
        <ChevronDown
          className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180"
          strokeWidth={1.8}
          aria-hidden="true"
        />
      </summary>
      <div className="flex flex-col gap-2.5 border-t border-border px-4 py-3">
        {comments.map((comment) => {
          const depth = Math.max(0, Math.min(comment.reply_depth, 4));
          const score = comment.score;
          return (
            <article
              key={comment.id}
              className={cn(
                'flex flex-col gap-1',
                depth > 0 && 'border-l-2 border-border pl-2.5',
              )}
              style={depth > 0 ? { marginLeft: `${depth * 14}px` } : undefined}
            >
              <div className="flex flex-wrap items-center gap-1.5 text-xs leading-4 text-muted-foreground">
                <span className="font-semibold text-foreground">
                  {comment.author_label?.trim() || 'Участник'}
                </span>
                {comment.published_at && (
                  <span>· {formatRelativeTime(comment.published_at)}</span>
                )}
                {score !== null && score !== undefined && (
                  <span className="ml-auto font-mono text-xs font-medium text-muted-foreground">
                    {formatCommentScore(score)}
                  </span>
                )}
              </div>
              <p className="m-0 break-words text-sm leading-5 text-foreground">
                {comment.body_text}
              </p>
            </article>
          );
        })}
      </div>
    </details>
  );
}

const iconButtonClass =
  'size-11 shrink-0 rounded-lg border-border bg-card text-foreground shadow-none hover:bg-secondary';

export function BreakdownPage() {
  const { id } = useParams<{ id: string }>();
  const itemId = Number(id);
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const [failedImageIds, setFailedImageIds] = useState<
    Record<string, boolean>
  >({});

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

  const handleImageError = (imageKey: string) => {
    setFailedImageIds((prev) => ({ ...prev, [imageKey]: true }));
  };

  if (!Number.isFinite(itemId) || itemId < 1) {
    return (
      <MobileShell>
        <TopBar variant="back" title="Разбор" onBack={handleBack} />
        <main className="flex flex-1 flex-col gap-4 p-4">
          <Card className="items-center gap-3 rounded-card border-border bg-secondary px-4 py-5 text-center shadow-none">
            <p className="m-0 text-sm text-zinc-600">Материал не найден</p>
            <Button
              type="button"
              className="h-[52px] rounded-button px-5 text-sm font-semibold"
              onClick={handleBack}
            >
              Вернуться в ленту
            </Button>
          </Card>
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
        <main className="flex flex-1 flex-col gap-4 p-4">
          <Card
            className="items-center gap-3 rounded-card border-border bg-secondary px-4 py-5 text-center shadow-none"
            role="alert"
          >
            <p className="m-0 text-sm text-zinc-600">
              {error ?? 'Не удалось загрузить разбор'}
            </p>
            <Button
              type="button"
              className="h-[52px] rounded-button px-5 text-sm font-semibold"
              onClick={() => {
                activeRequestRef.current = dispatch(loadItemDetail(itemId));
              }}
            >
              Повторить
            </Button>
          </Card>
        </main>
      </MobileShell>
    );
  }

  if (!detail) {
    return null;
  }

  const ref = getTargetRef(detail);
  const deepSummary = detail.deep_summary?.trim();
  const summaryText = detail.summary?.trim();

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
    const footerLinksMap = new Map<string, { name: string; url: string }>();
    for (const sourceItem of detail.related_items) {
      const safeUrl = getSafeExternalUrl(sourceItem.original_url);
      if (safeUrl && !footerLinksMap.has(safeUrl)) {
        footerLinksMap.set(safeUrl, {
          name: sourceItem.source.name,
          url: safeUrl,
        });
      }
    }
    const footerLinks = Array.from(footerLinksMap.values());

    return (
      <MobileShell>
        <TopBar
          variant="cluster"
          title="Разбор новости"
          onBack={handleBack}
          rightSlot={
            <>
              <BookmarkButton active={bookmarked} onToggle={onToggleBookmark} />
              <Button
                type="button"
                variant="outline"
                size="icon"
                className={iconButtonClass}
                onClick={() => handleStub('Поделиться')}
                aria-label="Поделиться"
              >
                <Share2 className="size-[19px]" strokeWidth={1.8} />
              </Button>
              <Button
                type="button"
                variant="outline"
                size="icon"
                className={iconButtonClass}
                onClick={() => handleStub('Дополнительные действия')}
                aria-label="Ещё"
              >
                <MoreHorizontal className="size-5" strokeWidth={1.8} />
              </Button>
            </>
          }
        />

        <main className="flex flex-1 flex-col gap-4 p-4">
          <div className="flex min-h-6 flex-wrap items-center justify-between gap-2">
            <SourceBadge
              isCluster
              clusterPrefix="Объединено"
              itemsCount={sourcesCount}
            />
            {detail.published_at && (
              <span className="text-xs leading-4 text-zinc-600">
                {formatFullDate(detail.published_at)}
              </span>
            )}
          </div>

          <h1 className="m-0 break-words text-xl leading-6 font-semibold tracking-normal text-foreground">
            {detail.title}
          </h1>

          <MediaBlock
            itemId={detail.id}
            title={detail.title}
            sourceName={detail.source.name}
            images={detail.images ?? []}
            failedImageIds={failedImageIds}
            onImageError={handleImageError}
          />

          {deepSummary ? (
            <section aria-label="Глубокий разбор">
              <Card className="gap-2 rounded-card border-border bg-secondary p-4 shadow-none">
                <SafeMarkdownText
                  text={deepSummary}
                  className="text-sm leading-5 font-normal text-foreground"
                />
              </Card>
            </section>
          ) : (
            summaryText && (
              <section aria-label="Сводка">
                <Card className="gap-2 rounded-card border-border bg-secondary p-4 shadow-none">
                  <SafeMarkdownText
                    text={summaryText}
                    className="text-sm leading-5 font-normal text-foreground"
                  />
                </Card>
              </section>
            )
          )}

          {chips.length > 0 && (
            <div className="flex flex-wrap gap-2" aria-label="Ключевые темы">
              {chips.map((chip) => (
                <Badge
                  key={chip}
                  variant="secondary"
                  className="rounded-full border border-border bg-secondary px-2.5 py-1 text-xs font-medium text-zinc-600"
                >
                  {chip}
                </Badge>
              ))}
            </div>
          )}

          <OpinionSection opinion={detail.community_opinion} />

          <CommentsSection comments={detail.comments} />

          <div>
            <ReactionBar
              leftSlot={<span>Оцените разбор</span>}
              reaction={reaction}
              onReact={onReact}
            />
          </div>

          <section className="flex flex-col gap-2.5">
            <h2 className="m-0 text-base font-semibold text-foreground">
              Источники ({sourcesCount})
            </h2>

            {detail.related_items.map((sourceItem) => {
              const safeUrl = getSafeExternalUrl(sourceItem.original_url);
              const itemSummary = sourceItem.summary?.trim();
              return (
                <Card
                  key={sourceItem.id}
                  className="flex-row items-start justify-between gap-2.5 rounded-card border-border bg-card py-3 pr-3 pl-3.5 shadow-none"
                >
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <span className="text-xs font-semibold text-muted-foreground">
                      {sourceItem.source.name} ·{' '}
                      {formatRelativeTime(sourceItem.published_at)}
                    </span>
                    <p className="m-0 break-words text-sm leading-[1.4] font-medium text-foreground">
                      {sourceItem.title}
                    </p>
                    {itemSummary && itemSummary !== '...' && (
                      <p className="m-0 break-words text-xs leading-4 text-zinc-600">
                        <SafeMarkdownText text={itemSummary} inline />
                      </p>
                    )}
                  </div>
                  {safeUrl && (
                    <Button
                      variant="outline"
                      size="icon"
                      asChild
                      className={iconButtonClass}
                    >
                      <a
                        href={safeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label={`Открыть ${sourceItem.source.name}`}
                      >
                        <ExternalLink
                          className="size-[18px]"
                          strokeWidth={1.8}
                        />
                      </a>
                    </Button>
                  )}
                </Card>
              );
            })}
          </section>

          {footerLinks.length > 0 && (
            <footer className="border-t border-border pt-3 text-xs leading-5 text-muted-foreground">
              <span className="font-medium text-foreground">Источники:</span>{' '}
              {footerLinks.map((link, index) => (
                <Fragment key={link.url}>
                  {index > 0 && ', '}
                  <a
                    href={link.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-primary underline underline-offset-2 hover:text-primary/80"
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

  return (
    <MobileShell>
      <TopBar variant="back" title="Разбор" onBack={handleBack} />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <div className="flex min-h-6 items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <SourceBadge
              sourceName={detail.source.name}
              sourceType={detail.source.type}
            />
            {detail.author && (
              <span className="truncate text-xs leading-4 text-zinc-600">
                {detail.author}
              </span>
            )}
          </div>
          {detail.published_at && (
            <span className="shrink-0 text-xs leading-4 text-zinc-600">
              {formatFullDate(detail.published_at)}
            </span>
          )}
        </div>

        <h1 className="m-0 break-words text-xl leading-6 font-semibold tracking-normal text-foreground">
          {detail.title}
        </h1>

        <MediaBlock
          itemId={detail.id}
          title={detail.title}
          sourceName={detail.source.name}
          images={detail.images ?? []}
          failedImageIds={failedImageIds}
          onImageError={handleImageError}
        />

        {deepSummary ? (
          <section aria-label="Глубокий разбор">
            <Card className="gap-2 rounded-card border-border bg-secondary p-4 shadow-none">
              <SafeMarkdownText
                text={deepSummary}
                className="text-sm leading-5 font-normal text-foreground"
              />
            </Card>
          </section>
        ) : (
          <section aria-label="Сводка">
            <Card className="gap-2 rounded-card border-border bg-secondary p-4 shadow-none">
              {summaryText ? (
                <SafeMarkdownText
                  text={summaryText}
                  className="text-sm leading-5 font-normal text-foreground"
                />
              ) : (
                <p className="m-0 text-sm leading-5 font-normal text-muted-foreground">
                  Выжимка для этого материала пока не готова.
                </p>
              )}
            </Card>
          </section>
        )}

        <OpinionSection opinion={detail.community_opinion} />

        <CommentsSection comments={detail.comments} />

        <div>
          <ReactionBar
            leftSlot={
              <BookmarkButton active={bookmarked} onToggle={onToggleBookmark} />
            }
            reaction={reaction}
            onReact={onReact}
          />
        </div>

        <Button
          type="button"
          className="h-[52px] w-full rounded-button px-6 text-sm leading-5 font-semibold"
          onClick={() => navigate(`/item/${detail.id}/source_reader`)}
        >
          <BookOpen className="size-[18px]" strokeWidth={2} />
          <span>Открыть первоисточник</span>
        </Button>
      </main>
    </MobileShell>
  );
}
