import { useEffect, useRef } from 'react';
import { BookOpen, ExternalLink, MoreHorizontal, Share2 } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { BookmarkButton } from '@/components/BookmarkButton/BookmarkButton';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { ReactionBar } from '@/components/ReactionBar/ReactionBar';
import { DetailSkeleton } from '@/components/Skeleton/Skeleton';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { TopBar } from '@/components/TopBar/TopBar';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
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
import { getTargetRef, type FeedItemDetail } from '@/types/api';
import { getSafeExternalUrl } from '@/utils/formatDomain';
import { formatFullDate, formatRelativeTime } from '@/utils/formatTime';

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

const iconButtonClass =
  'size-11 shrink-0 rounded-lg border-border bg-card text-foreground shadow-none hover:bg-secondary';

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

          {detail.summary && (
            <section aria-label="Сводка">
              <Card className="gap-2 rounded-card border-border bg-secondary p-4 shadow-none">
                <p className="m-0 break-words whitespace-pre-line text-sm leading-5 font-normal text-foreground">
                  {detail.summary}
                </p>
              </Card>
            </section>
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
        </main>
      </MobileShell>
    );
  }

  const takeaways = parseTakeaways(detail.summary);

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

        <section aria-label="Ключевые выводы ИИ">
          <Card className="gap-2 rounded-card border-border bg-secondary p-4 shadow-none">
            <h2 className="m-0 text-xs leading-4 font-semibold text-foreground">
              Ключевые выводы ИИ
            </h2>
            {takeaways.length > 1 ? (
              <ul className="m-0 flex list-disc flex-col gap-2 pl-[18px] break-words text-sm leading-5 font-normal text-foreground">
                {takeaways.map((point, index) => (
                  <li key={index} className="break-words">
                    {point}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="m-0 break-words whitespace-pre-line text-sm leading-5 font-normal text-foreground">
                {takeaways[0] ?? 'Выжимка для этого материала пока не готова.'}
              </p>
            )}
          </Card>
        </section>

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
