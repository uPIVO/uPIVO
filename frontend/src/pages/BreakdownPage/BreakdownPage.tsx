import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  ChevronDown,
  ExternalLink,
  ImageOff,
  Loader2,
  Share2,
} from 'lucide-react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { subscribeItemEnrichment } from '@/api/feedApi';
import { BookmarkButton } from '@/components/BookmarkButton/BookmarkButton';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { FolderPickerSheet, ShareExportSheet } from '@/components/overlays';
import { ReactionBar } from '@/components/ReactionBar/ReactionBar';
import { SafeMarkdownText } from '@/components/SafeMarkdownText/SafeMarkdownText';
import { DetailSkeleton } from '@/components/Skeleton/Skeleton';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { TopBar } from '@/components/TopBar/TopBar';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { DEMO_FEED_DETAILS, DEMO_FEED_ITEMS } from '@/guest/demoData';
import { getGuestFeedHydration, setGuestReaction } from '@/guest/guestFeedHelpers';
import { useBookmarkFlow } from '@/hooks/useBookmarkFlow';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  hydrateGuestFeed,
  loadItemDetail,
  selectFeedItemEnrichment,
  setItemEnrichmentStatus,
  setReactionKey,
  toggleReaction,
} from '@/store/feedSlice';
import {
  selectFeedItemDetail,
  selectFeedItemDetailError,
  selectFeedItemDetailStatus,
  selectIsDemoMode,
  selectIsItemBookmarked,
  selectItemReaction,
} from '@/store/selectors';
import { showToast } from '@/store/uiSlice';
import {
  getTargetRef,
  type CommunityOpinion,
  type FeedItemDetail,
  type FeedItemImage,
  type FeedbackType,
  type SourceComment,
} from '@/types/api';
import {
  getSafeExternalUrl,
  isSafeImageUrl,
  pluralizeCommentsBy,
} from '@/utils/formatDomain';
import {
  estimateReadingTimeMinutes,
  formatReadingTimeMeta,
  formatRelativeTime,
} from '@/utils/formatTime';
import {
  buildItemMarkdown,
  buildItemMarkdownFilename,
} from '@/utils/itemMarkdown';

const MAX_IMAGES = 10;
const INITIAL_CHIP_COUNT = 5;
const INITIAL_CLUSTER_SOURCES = 5;
const MIN_COMMENTS_FOR_OPINION = 3;
const ENRICHMENT_POLL_INTERVAL_MS = 2500;
const ENRICHMENT_POLL_MAX_MS = 60_000;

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
  return Array.from(new Set(chips));
}

function shouldShowCommunityOpinion(detail: FeedItemDetail): boolean {
  const commentsLen = detail.comments?.length ?? 0;
  const opinionCount = detail.community_opinion?.comment_count ?? 0;
  return (
    commentsLen >= MIN_COMMENTS_FOR_OPINION ||
    opinionCount >= MIN_COMMENTS_FOR_OPINION
  );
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
  isPending = false,
}: {
  itemId: number;
  title: string;
  sourceName: string;
  images: FeedItemImage[];
  failedImageIds: Record<string, boolean>;
  onImageError: (imageKey: string) => void;
  isPending?: boolean;
}) {
  const limitedImages = images.slice(0, MAX_IMAGES);
  if (limitedImages.length === 0) {
    if (!isPending) {
      return null;
    }
    return (
      <div
        role="status"
        aria-live="polite"
        className="flex items-center gap-2 rounded-card border border-border-default bg-surface-subtle/60 px-3.5 py-2.5 text-caption text-text-muted"
      >
        <Loader2
          className="size-3.5 shrink-0 animate-spin motion-reduce:animate-none"
          strokeWidth={1.8}
          aria-hidden="true"
        />
        <span>Загружаем изображения…</span>
      </div>
    );
  }

  const visibleImages = limitedImages.filter(
    (img) => isSafeImageUrl(img.url) && !failedImageIds[`${itemId}:${img.id}`],
  );

  if (visibleImages.length === 0) {
    return (
      <div className="flex items-center gap-3 rounded-card border border-dashed border-border-strong bg-surface-subtle/60 px-4 py-3.5 text-text-muted">
        <ImageOff
          className="size-[18px] shrink-0"
          strokeWidth={1.8}
          aria-hidden="true"
        />
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="truncate text-body-medium text-text-primary">
            Материал: {sourceName}
          </span>
          <span className="text-caption text-text-muted">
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
              className="w-full rounded-card border border-border-default object-cover"
              onError={() => onImageError(imageKey)}
            />
            {img.caption && (
              <figcaption className="text-caption text-text-muted">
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
  isPending = false,
}: {
  opinion?: CommunityOpinion | null;
  isPending?: boolean;
}) {
  const summary = opinion?.summary?.trim();

  return (
    <section aria-label="Мнение сообщества">
      <Card className="gap-2 rounded-card border-border-default bg-surface-subtle p-4 shadow-none">
        <div className="flex flex-wrap items-baseline gap-1.5">
          <h2 className="m-0 text-body-semibold text-text-primary">
            Мнение сообщества
          </h2>
          {opinion && (
            <span className="text-caption text-text-muted">
              · {pluralizeCommentsBy(opinion.comment_count)}
            </span>
          )}
        </div>
        {summary ? (
          <SafeMarkdownText
            text={summary}
            className="text-body font-normal text-text-primary"
          />
        ) : isPending ? (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-2 text-body text-text-muted"
          >
            <Loader2
              className="size-3.5 shrink-0 animate-spin motion-reduce:animate-none"
              strokeWidth={1.8}
              aria-hidden="true"
            />
            <span>Анализируем комментарии и формируем мнение сообщества…</span>
          </div>
        ) : (
          <p className="m-0 text-body text-text-muted">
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
    <details className="group rounded-card border border-border-default bg-surface-card">
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 px-4 py-3 text-body-medium text-text-primary [&::-webkit-details-marker]:hidden">
        <span>Показать комментарии ({comments.length})</span>
        <ChevronDown
          className="size-4 shrink-0 text-text-muted transition-transform group-open:rotate-180"
          strokeWidth={1.8}
          aria-hidden="true"
        />
      </summary>
      <div className="flex flex-col gap-2.5 border-t border-border-default px-4 py-3">
        {comments.map((comment) => {
          const depth = Math.max(0, Math.min(comment.reply_depth, 4));
          const score = comment.score;
          return (
            <article
              key={comment.id}
              className={cn(
                'flex flex-col gap-1',
                depth > 0 && 'border-l-2 border-border-default pl-2.5',
              )}
              style={depth > 0 ? { marginLeft: `${depth * 14}px` } : undefined}
            >
              <div className="flex flex-wrap items-center gap-1.5 text-caption text-text-muted">
                <span className="font-semibold text-text-primary">
                  {comment.author_label?.trim() || 'Участник'}
                </span>
                {comment.published_at && (
                  <span>· {formatRelativeTime(comment.published_at)}</span>
                )}
                {score !== null && score !== undefined && (
                  <span className="ml-auto font-mono text-caption-medium text-text-muted">
                    {formatCommentScore(score)}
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
    </details>
  );
}

const iconButtonClass =
  'size-11 shrink-0 rounded-input border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle';

export function BreakdownPage() {
  const { id } = useParams<{ id: string }>();
  const itemId = Number(id);
  const navigate = useNavigate();
  const location = useLocation();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsDemoMode);
  const storeDetail = useAppSelector((state) =>
    selectFeedItemDetail(state, itemId),
  );
  const status = useAppSelector((state) =>
    selectFeedItemDetailStatus(state, itemId),
  );
  const error = useAppSelector((state) =>
    selectFeedItemDetailError(state, itemId),
  );
  const storeEnrichment = useAppSelector((state) =>
    selectFeedItemEnrichment(state, itemId),
  );
  const bookmarked = useAppSelector((state) =>
    selectIsItemBookmarked(state, itemId),
  );
  const reaction = useAppSelector((state) => selectItemReaction(state, itemId));

  const [failedImageIds, setFailedImageIds] = useState<Record<string, boolean>>(
    {},
  );
  const [shareOpen, setShareOpen] = useState(false);
  const [chipsExpanded, setChipsExpanded] = useState(false);
  const [sourcesExpanded, setSourcesExpanded] = useState(false);

  const activeRequestRef = useRef<{ abort: () => void } | null>(null);
  const enrichmentRequestRef = useRef<{ abort: () => void } | null>(null);
  const bookmarkFlow = useBookmarkFlow(isGuest);

  const detail = storeDetail ?? (isGuest ? DEMO_FEED_DETAILS[itemId] : undefined);
  const enrichment = detail?.enrichment ?? storeEnrichment;
  const isMediaPending = !isGuest && enrichment.media === 'pending';
  const isOpinionPending = !isGuest && enrichment.opinion === 'pending';
  const isEnrichmentPending = isMediaPending || isOpinionPending;
  const latestEnrichmentRef = useRef(enrichment);
  latestEnrichmentRef.current = enrichment;

  useEffect(() => {
    setChipsExpanded(false);
    setSourcesExpanded(false);
  }, [itemId]);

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
      enrichmentRequestRef.current?.abort();
      enrichmentRequestRef.current = null;
    };
  }, [itemId]);

  const hasDetail = Boolean(detail);

  useEffect(() => {
    if (
      isGuest ||
      !Number.isFinite(itemId) ||
      itemId < 1 ||
      !hasDetail ||
      !isEnrichmentPending
    ) {
      return;
    }

    let cancelled = false;
    let pollTimer: number | null = null;
    let maxTimer: number | null = null;
    let fallbackStarted = false;
    let unsubscribeStream: (() => void) | null = null;

    const stopPolling = () => {
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
        pollTimer = null;
      }
      if (maxTimer !== null) {
        window.clearTimeout(maxTimer);
        maxTimer = null;
      }
    };

    const startPollingFallback = () => {
      if (cancelled || fallbackStarted) {
        return;
      }
      fallbackStarted = true;
      unsubscribeStream?.();
      unsubscribeStream = null;

      const pollOnce = () => {
        if (cancelled || document.visibilityState === 'hidden') {
          return;
        }
        enrichmentRequestRef.current = dispatch(loadItemDetail(itemId));
      };

      pollTimer = window.setInterval(pollOnce, ENRICHMENT_POLL_INTERVAL_MS);
      maxTimer = window.setTimeout(() => {
        if (cancelled) {
          return;
        }
        stopPolling();
        const latest = latestEnrichmentRef.current;
        dispatch(
          setItemEnrichmentStatus({
            itemId,
            enrichment: {
              media: latest.media === 'pending' ? 'idle' : latest.media,
              opinion: latest.opinion === 'pending' ? 'idle' : latest.opinion,
            },
          }),
        );
      }, ENRICHMENT_POLL_MAX_MS);
    };

    unsubscribeStream = subscribeItemEnrichment(itemId, {
      onItemEnriched: (event) => {
        if (cancelled) {
          return;
        }
        dispatch(
          setItemEnrichmentStatus({
            itemId,
            enrichment: { media: event.media, opinion: event.opinion },
          }),
        );

        const shouldRefetch =
          (event.media === 'completed' && event.images_count > 0) ||
          (event.opinion === 'completed' && event.has_opinion);
        if (shouldRefetch) {
          enrichmentRequestRef.current = dispatch(loadItemDetail(itemId));
        }

        if (event.media !== 'pending' && event.opinion !== 'pending') {
          stopPolling();
          unsubscribeStream?.();
          unsubscribeStream = null;
        }
      },
      onError: () => {
        startPollingFallback();
      },
    });

    return () => {
      cancelled = true;
      stopPolling();
      unsubscribeStream?.();
      unsubscribeStream = null;
    };
  }, [dispatch, hasDetail, isEnrichmentPending, isGuest, itemId]);

  const markdownContent = useMemo(
    () => (detail ? buildItemMarkdown(detail) : ''),
    [detail],
  );
  const markdownFilename = useMemo(
    () => (detail ? buildItemMarkdownFilename(detail) : 'upivo-material.md'),
    [detail],
  );

  const handleBack = () => {
    const state = location.state as { from?: unknown } | null;
    if (
      state &&
      typeof state.from === 'string' &&
      state.from.startsWith('/') &&
      !state.from.startsWith('//')
    ) {
      navigate(state.from);
      return;
    }
    if (
      typeof window !== 'undefined' &&
      window.history.length > 1 &&
      location.key !== 'default'
    ) {
      navigate(-1);
      return;
    }
    navigate('/feed');
  };

  const handleImageError = (imageKey: string) => {
    setFailedImageIds((prev) => ({ ...prev, [imageKey]: true }));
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
        <TopBar variant="back" title="Разбор" onBack={handleBack} />
        <main className="flex flex-1 flex-col gap-4 p-4">
          <EmptyState
            variant="empty"
            title="Пост или дайджест не найден"
            description="Возможно, материал был удалён или ссылка устарела."
            actionLabel="Вернуться в ленту"
            onAction={handleBack}
          />
        </main>
      </MobileShell>
    );
  }

  if (!detail && !isGuest && (status === 'loading' || status === 'idle')) {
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
          <EmptyState
            variant="error"
            title="Не удалось загрузить разбор"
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

  const ref = getTargetRef(detail);
  const displayTitle = detail.title?.trim() || 'Без названия';
  const deepSummary = detail.deep_summary?.trim();
  const summaryText = detail.summary?.trim();
  const primaryText = deepSummary || summaryText || detail.body_text || '';
  const readingMeta = formatReadingTimeMeta(
    estimateReadingTimeMinutes(primaryText),
    detail.published_at,
  );
  const topicTag = detail.tags?.[0]?.trim() || null;
  const chips = extractEntityChips(detail);
  const visibleChips = chipsExpanded ? chips : chips.slice(0, INITIAL_CHIP_COUNT);
  const hiddenChipsCount = chips.length - visibleChips.length;
  const showOpinion = shouldShowCommunityOpinion(detail) || isOpinionPending;
  const safeShareUrl =
    getSafeExternalUrl(detail.original_url) ??
    `${window.location.origin}/item/${detail.id}`;

  const onToggleBookmark = () =>
    void bookmarkFlow.handleToggleBookmark(
      ref.targetType,
      ref.targetId,
      bookmarked,
    );

  const onReact = (nextReaction: FeedbackType) => {
    const resolved = reaction === nextReaction ? undefined : nextReaction;
    if (isGuest) {
      setGuestReaction(ref.targetType, ref.targetId, resolved, false);
      dispatch(setReactionKey({ key: ref.targetKey, reaction: resolved }));
      return;
    }

    void dispatch(
      toggleReaction({
        targetType: ref.targetType,
        targetId: ref.targetId,
        reaction: nextReaction,
      }),
    );
  };

  const shareButton = (
    <Button
      type="button"
      variant="outline"
      size="icon"
      className={iconButtonClass}
      onClick={() => setShareOpen(true)}
      aria-label="Поделиться"
    >
      <Share2 className="size-[19px]" strokeWidth={1.8} />
    </Button>
  );

  const overlays = (
    <>
      <ShareExportSheet
        open={shareOpen}
        onClose={() => setShareOpen(false)}
        title={displayTitle}
        shareUrl={safeShareUrl}
        markdownContent={markdownContent}
        markdownFilename={markdownFilename}
        onCopied={() =>
          dispatch(
            showToast({ message: 'Ссылка скопирована', tone: 'success' }),
          )
        }
        onCopyError={() =>
          dispatch(
            showToast({
              message: 'Не удалось скопировать ссылку',
              tone: 'error',
            }),
          )
        }
        onExported={() =>
          dispatch(showToast({ message: 'Файл сохранён', tone: 'success' }))
        }
      />
      <FolderPickerSheet
        open={bookmarkFlow.pickerOpen}
        onClose={bookmarkFlow.closePicker}
        folders={bookmarkFlow.folders}
        selectedFolderId={bookmarkFlow.selectedFolderId}
        title={bookmarkFlow.isEditMode ? 'В избранном' : 'Выбор папки'}
        subtitle={
          bookmarkFlow.isEditMode
            ? 'Выберите папку или уберите материал из избранного'
            : 'Выберите папку для сохранения материала'
        }
        saving={bookmarkFlow.savingFolder}
        removing={bookmarkFlow.removingBookmark}
        loadingSelection={bookmarkFlow.loadingSelection}
        onSelect={(folderId, folderName) =>
          bookmarkFlow.handleSelectFolder(folderId, folderName)
        }
        onCreateFolder={bookmarkFlow.handleCreateFolder}
        onRemove={
          bookmarkFlow.isEditMode
            ? () => void bookmarkFlow.handleRemoveBookmark()
            : undefined
        }
      />
    </>
  );

  if (detail.is_cluster) {
    const sourcesCount = detail.related_items.length || detail.items_count;
    const visibleSources = sourcesExpanded
      ? detail.related_items
      : detail.related_items.slice(0, INITIAL_CLUSTER_SOURCES);
    const hasMoreSources = detail.related_items.length > INITIAL_CLUSTER_SOURCES;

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
          variant="back"
          title="Разбор новости"
          onBack={handleBack}
          rightSlot={shareButton}
        />

        <main className="flex flex-1 flex-col gap-4 p-4">
          <div className="flex min-h-6 flex-wrap items-center justify-between gap-2">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <SourceBadge
                isCluster
                clusterPrefix="Объединено"
                itemsCount={sourcesCount}
              />
              {topicTag && (
                <Badge
                  variant="secondary"
                  className="max-w-full rounded-sm border border-border-default bg-surface-subtle px-2 py-0.5 text-caption-medium text-text-secondary"
                >
                  <span className="truncate">{topicTag}</span>
                </Badge>
              )}
            </div>
            <span className="text-caption text-text-muted">{readingMeta}</span>
          </div>

          <h1 className="m-0 break-words text-h2 text-text-primary">
            {displayTitle}
          </h1>

          <MediaBlock
            itemId={detail.id}
            title={displayTitle}
            sourceName={detail.source.name}
            images={detail.images ?? []}
            failedImageIds={failedImageIds}
            onImageError={handleImageError}
            isPending={isMediaPending}
          />

          {deepSummary ? (
            <section aria-label="Глубокий разбор">
              <Card className="gap-2 rounded-card border-border-default bg-surface-subtle p-4 shadow-none">
                {!/ключевые выводы ии/i.test(deepSummary) && (
                  <h2 className="m-0 text-body-semibold text-text-primary">
                    Ключевые выводы ИИ
                  </h2>
                )}
                <div style={{ fontSize: 'var(--reading-font-size)' }}>
                  <SafeMarkdownText
                    text={deepSummary}
                    className="leading-[1.55] font-normal text-text-primary"
                  />
                </div>
              </Card>
            </section>
          ) : (
            summaryText && (
              <section aria-label="Сводка">
                <Card className="gap-2 rounded-card border-border-default bg-surface-subtle p-4 shadow-none">
                  {!/ключевые выводы ии/i.test(summaryText) && (
                    <h2 className="m-0 text-body-semibold text-text-primary">
                      Ключевые выводы ИИ
                    </h2>
                  )}
                  <div style={{ fontSize: 'var(--reading-font-size)' }}>
                    <SafeMarkdownText
                      text={summaryText}
                      className="leading-[1.55] font-normal text-text-primary"
                    />
                  </div>
                </Card>
              </section>
            )
          )}

          {chips.length > 0 && (
            <div className="flex flex-wrap gap-2" aria-label="Ключевые темы">
              {visibleChips.map((chip) => (
                <Badge
                  key={chip}
                  variant="secondary"
                  className="max-w-full rounded-full border border-border-default bg-surface-subtle px-2.5 py-1 text-caption-medium text-text-secondary"
                >
                  <span className="truncate">{chip}</span>
                </Badge>
              ))}
              {!chipsExpanded && hiddenChipsCount > 0 && (
                <button
                  type="button"
                  onClick={() => setChipsExpanded(true)}
                  className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-full border border-border-default bg-surface-elevated px-3 py-1 text-caption-semibold text-action-primary hover:bg-action-primary-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
                >
                  +{hiddenChipsCount}
                </button>
              )}
            </div>
          )}

          {showOpinion && (
            <OpinionSection
              opinion={detail.community_opinion}
              isPending={isOpinionPending}
            />
          )}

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

          <section className="flex flex-col gap-2.5">
            <h2 className="m-0 text-h3 text-text-primary">
              Источники ({sourcesCount})
            </h2>

            {visibleSources.map((sourceItem) => {
              const safeUrl = getSafeExternalUrl(sourceItem.original_url);
              const itemSummary = sourceItem.summary?.trim();
              return (
                <Card
                  key={sourceItem.id}
                  className="flex-row items-start justify-between gap-2.5 rounded-card border-border-default bg-surface-card py-3 pr-3 pl-3.5 shadow-none"
                >
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <span className="text-caption-semibold text-text-muted">
                      {sourceItem.source.name} ·{' '}
                      {formatRelativeTime(sourceItem.published_at)}
                    </span>
                    <p className="m-0 break-words text-body-medium text-text-primary">
                      {sourceItem.title?.trim() || 'Без названия'}
                    </p>
                    {itemSummary && itemSummary !== '...' && (
                      <p className="m-0 break-words text-caption text-text-secondary">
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

            {hasMoreSources && (
              <Button
                type="button"
                variant="outline"
                className="h-11 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-medium text-text-primary shadow-none hover:bg-surface-subtle"
                onClick={() => setSourcesExpanded((prev) => !prev)}
              >
                {sourcesExpanded
                  ? 'Свернуть'
                  : `Показать все (${detail.related_items.length})`}
              </Button>
            )}
          </section>

          {footerLinks.length > 0 && (
            <footer className="border-t border-border-default pt-3 text-caption leading-5 text-text-muted">
              <span className="font-medium text-text-primary">Источники:</span>{' '}
              {footerLinks.map((link, index) => (
                <Fragment key={link.url}>
                  {index > 0 && ', '}
                  <a
                    href={link.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-action-primary underline underline-offset-2 hover:text-action-primary-pressed"
                  >
                    {link.name}
                  </a>
                </Fragment>
              ))}
            </footer>
          )}
        </main>

        {overlays}
      </MobileShell>
    );
  }

  const originalUnavailable = !detail.body_text?.trim();

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Разбор"
        onBack={handleBack}
        rightSlot={shareButton}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <div className="flex min-h-6 flex-wrap items-center justify-between gap-x-2 gap-y-1.5">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <SourceBadge
              sourceName={detail.source.name}
              sourceType={detail.source.type}
            />
            {detail.author && (
              <span className="max-w-full break-words text-caption text-text-secondary">
                {detail.author}
              </span>
            )}
            {topicTag && (
              <Badge
                variant="secondary"
                className="max-w-full rounded-sm border border-border-default bg-surface-subtle px-2 py-0.5 text-caption-medium text-text-secondary"
              >
                <span className="truncate">{topicTag}</span>
              </Badge>
            )}
          </div>
          <span className="text-caption text-text-muted">{readingMeta}</span>
        </div>

        <h1 className="m-0 break-words text-h2 text-text-primary">
          {displayTitle}
        </h1>

        <MediaBlock
          itemId={detail.id}
          title={displayTitle}
          sourceName={detail.source.name}
          images={detail.images ?? []}
          failedImageIds={failedImageIds}
          onImageError={handleImageError}
          isPending={isMediaPending}
        />

        {originalUnavailable && (
          <InfoBanner
            tone="warning"
            icon={<AlertTriangle className="size-[18px]" strokeWidth={1.9} />}
            title="Источник недоступен"
            description="Оригинал сейчас недоступен, показываем сохранённый разбор"
            action={
              <Button
                type="button"
                variant="outline"
                className="h-11 min-h-11 rounded-input border-border-warning bg-surface-elevated px-3.5 text-ui-medium text-status-warning shadow-none hover:bg-surface-warning"
                onClick={() => {
                  if (isGuest) {
                    navigate(`/item/${detail.id}/source_reader`, {
                      state: { from: `/item/${detail.id}` },
                    });
                    return;
                  }
                  activeRequestRef.current?.abort();
                  activeRequestRef.current = dispatch(loadItemDetail(itemId));
                }}
              >
                Повторить открытие оригинала
              </Button>
            }
          />
        )}

        {deepSummary ? (
          <section aria-label="Глубокий разбор">
            <Card className="gap-2 rounded-card border-border-default bg-surface-subtle p-4 shadow-none">
              {!/ключевые выводы ии/i.test(deepSummary) && (
                <h2 className="m-0 text-body-semibold text-text-primary">
                  Ключевые выводы ИИ
                </h2>
              )}
              <div style={{ fontSize: 'var(--reading-font-size)' }}>
                <SafeMarkdownText
                  text={deepSummary}
                  className="leading-[1.55] font-normal text-text-primary"
                />
              </div>
            </Card>
          </section>
        ) : (
          <section aria-label="Сводка">
            <Card className="gap-2 rounded-card border-border-default bg-surface-subtle p-4 shadow-none">
              {summaryText && !/ключевые выводы ии/i.test(summaryText) && (
                <h2 className="m-0 text-body-semibold text-text-primary">
                  Ключевые выводы ИИ
                </h2>
              )}
              {summaryText ? (
                <div style={{ fontSize: 'var(--reading-font-size)' }}>
                  <SafeMarkdownText
                    text={summaryText}
                    className="leading-[1.55] font-normal text-text-primary"
                  />
                </div>
              ) : (
                <p className="m-0 text-body font-normal text-text-muted">
                  Выжимка для этого материала пока не готова.
                </p>
              )}
            </Card>
          </section>
        )}

        {chips.length > 0 && (
          <div className="flex flex-wrap gap-2" aria-label="Ключевые темы">
            {visibleChips.map((chip) => (
              <Badge
                key={chip}
                variant="secondary"
                className="max-w-full rounded-full border border-border-default bg-surface-subtle px-2.5 py-1 text-caption-medium text-text-secondary"
              >
                <span className="truncate">{chip}</span>
              </Badge>
            ))}
            {!chipsExpanded && hiddenChipsCount > 0 && (
              <button
                type="button"
                onClick={() => setChipsExpanded(true)}
                className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-full border border-border-default bg-surface-elevated px-3 py-1 text-caption-semibold text-action-primary hover:bg-action-primary-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
              >
                +{hiddenChipsCount}
              </button>
            )}
          </div>
        )}

        {showOpinion && (
          <OpinionSection
            opinion={detail.community_opinion}
            isPending={isOpinionPending}
          />
        )}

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
          className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
          onClick={() =>
            navigate(`/item/${detail.id}/source_reader`, {
              state: { from: `/item/${detail.id}` },
            })
          }
        >
          <BookOpen className="size-[18px]" strokeWidth={2} />
          <span>Открыть первоисточник</span>
        </Button>
      </main>

      {overlays}
    </MobileShell>
  );
}
