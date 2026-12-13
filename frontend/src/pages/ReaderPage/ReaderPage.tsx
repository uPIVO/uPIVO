import { useEffect, useRef } from 'react';
import { ExternalLink } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { DetailSkeleton } from '@/components/Skeleton/Skeleton';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Separator } from '@/components/ui/separator';
import { useAppDispatch, useAppSelector } from '@/store';
import { loadItemDetail } from '@/store/feedSlice';
import {
  selectFeedItemDetail,
  selectFeedItemDetailError,
  selectFeedItemDetailStatus,
} from '@/store/selectors';
import { formatDomain, getSafeExternalUrl } from '@/utils/formatDomain';
import { formatFullDate } from '@/utils/formatTime';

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
        <main className="flex flex-1 flex-col gap-4 p-4">
          <Card className="items-center gap-3 rounded-card border-border bg-secondary px-4 py-5 text-center shadow-none">
            <p className="m-0 text-sm leading-normal text-zinc-600">
              Материал не найден
            </p>
            <Button
              type="button"
              className="h-[52px] rounded-button px-5 text-sm font-semibold"
              onClick={() => navigate('/feed')}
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
          <Card
            className="items-center gap-3 rounded-card border-border bg-secondary px-4 py-5 text-center shadow-none"
            role="alert"
          >
            <p className="m-0 text-sm leading-normal text-zinc-600">
              {error ?? 'Не удалось загрузить статью'}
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

      <article className="flex flex-1 flex-col gap-4 p-4">
        <div>
          <SourceBadge
            sourceName={detail.source.name}
            sourceType={detail.source.type}
          />
        </div>

        <h1 className="m-0 break-words text-xl leading-6 font-semibold tracking-normal text-foreground">
          {detail.title}
        </h1>

        {metaParts.length > 0 && (
          <div className="text-[13px] text-muted-foreground">
            {metaParts.join(' · ')}
          </div>
        )}

        <Separator className="my-0.5" />

        {paragraphs.length > 0 ? (
          <div className="flex flex-col gap-3.5">
            {paragraphs.map((text, index) => (
              <p
                key={index}
                className="m-0 break-words text-base leading-[1.65] text-foreground"
              >
                {text}
              </p>
            ))}
          </div>
        ) : (
          <Card className="gap-3 rounded-card border-border bg-secondary p-4 shadow-none">
            {detail.summary && (
              <p className="m-0 break-words text-base leading-[1.65] text-foreground">
                {detail.summary}
              </p>
            )}
            <p className="m-0 text-sm leading-normal text-zinc-600">
              Полный текст статьи не сохранён в{'\u00A0'}приложении. Откройте
              оригинал в{'\u00A0'}браузере.
            </p>
            {safeExternalUrl && (
              <Button
                asChild
                className="h-[52px] w-full rounded-button px-6 text-sm leading-5 font-semibold"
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

        {detail.images.length > 0 && (
          <div className="mt-1 flex flex-col gap-3">
            {detail.images.map((img) => (
              <img
                key={img.id}
                src={img.url}
                alt={detail.title}
                className="w-full rounded-lg border border-border object-cover"
                loading="lazy"
              />
            ))}
          </div>
        )}
      </article>
    </MobileShell>
  );
}
