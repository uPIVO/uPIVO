import { useEffect, useRef, useState } from 'react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { CheckboxRow } from '@/components/CheckboxRow/CheckboxRow';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { SearchBar } from '@/components/SearchBar/SearchBar';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import type {
  ImportCandidate,
  SourceCatalogCategory,
  SupportedPlatform,
  TelegramFolderResponse,
} from '@/types/api';
import { TelegramFolderImportPanel } from './TelegramFolderImportPanel';

const PLATFORM_TITLES: Record<SupportedPlatform, string> = {
  telegram: 'Telegram',
  youtube: 'YouTube',
  habr: 'Habr',
  reddit: 'Reddit',
};

const PLATFORM_SEARCH_PLACEHOLDERS: Record<SupportedPlatform, string> = {
  telegram: 'Поиск каналов Telegram',
  youtube: 'Поиск каналов YouTube',
  habr: 'Поиск хабов и блогов Habr',
  reddit: 'Поиск сабреддитов Reddit',
};

const PLATFORM_MONOGRAM_CLASSES: Record<SupportedPlatform, string> = {
  telegram: 'bg-accent-secondary-soft text-source-telegram',
  youtube: 'bg-surface-danger text-source-youtube',
  habr: 'bg-surface-success text-source-habr',
  reddit: 'bg-action-primary-soft text-source-reddit',
};

function formatSubscribersCount(count: number | null): string | null {
  if (count === null || count === undefined || count <= 0) {
    return null;
  }
  if (count >= 1_000_000) {
    const millions = (count / 1_000_000).toFixed(count >= 10_000_000 ? 0 : 1);
    return `${millions.replace('.', ',')} млн подп.`;
  }
  if (count >= 1_000) {
    const thousands = (count / 1_000).toFixed(count >= 10_000 ? 0 : 1);
    return `${thousands.replace('.', ',')} тыс. подп.`;
  }
  return `${count} подп.`;
}

function CandidateAvatar({
  candidate,
}: {
  candidate: ImportCandidate;
}) {
  const [imgFailed, setImgFailed] = useState(false);
  const initial = (candidate.title.trim()[0] ?? candidate.platform[0] ?? '?').toUpperCase();

  if (candidate.avatar_url && !imgFailed) {
    return (
      <img
        src={candidate.avatar_url}
        alt=""
        loading="lazy"
        onError={() => setImgFailed(true)}
        className="size-9 shrink-0 rounded-full border border-border-hairline bg-surface-subtle object-cover"
      />
    );
  }

  return (
    <span
      aria-hidden="true"
      className={cn(
        'flex size-9 shrink-0 items-center justify-center rounded-full border border-border-hairline text-body-semibold',
        PLATFORM_MONOGRAM_CLASSES[candidate.platform],
      )}
    >
      {initial}
    </span>
  );
}

export interface PlatformSourcePickerProps {
  open: boolean;
  platform: SupportedPlatform;
  onClose: () => void;
  onConfirm: () => void;
  categories?: SourceCatalogCategory[];
  activeCategory?: string | null;
  onSelectCategory?: (slug: string) => void;
  searchQuery?: string;
  onSearchQueryChange: (query: string) => void;
  candidates: ImportCandidate[];
  selectedIds: string[];
  onToggleCandidate: (candidate: ImportCandidate, checked: boolean) => void;
  totalSelectedCount: number;
  maxActive: number;
  loading?: boolean;
  error?: string | null;
  noticeMessage?: string | null;
  onRetry?: () => void;
  isGuest?: boolean;
  onRequestAuth?: () => void;
  onLoadTelegramFolder?: (url: string) => void | Promise<void>;
  telegramFolderLoading?: boolean;
  telegramFolderError?: string | null;
  telegramFolderResult?: TelegramFolderResponse | null;
  className?: string;
}

export function PlatformSourcePicker({
  open,
  platform,
  onClose,
  onConfirm,
  categories = [],
  activeCategory = null,
  onSelectCategory,
  searchQuery = '',
  onSearchQueryChange,
  candidates,
  selectedIds,
  onToggleCandidate,
  totalSelectedCount,
  maxActive,
  loading = false,
  error = null,
  noticeMessage = null,
  onRetry,
  isGuest = false,
  onRequestAuth,
  onLoadTelegramFolder,
  telegramFolderLoading = false,
  telegramFolderError = null,
  telegramFolderResult = null,
  className,
}: PlatformSourcePickerProps) {
  const [localQuery, setLocalQuery] = useState(searchQuery);
  const debounceTimerRef = useRef<number | null>(null);
  const isFirstRenderRef = useRef(true);

  useEffect(() => {
    setLocalQuery(searchQuery);
  }, [searchQuery, platform, open]);

  useEffect(() => {
    if (isFirstRenderRef.current) {
      isFirstRenderRef.current = false;
      return;
    }

    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
    }

    if (localQuery === searchQuery) {
      return;
    }

    // Immediate reset when clearing search so categories reappear without lag.
    if (localQuery === '') {
      onSearchQueryChange('');
      return;
    }

    debounceTimerRef.current = window.setTimeout(() => {
      onSearchQueryChange(localQuery);
    }, 400);

    return () => {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
      }
    };
  }, [localQuery, onSearchQueryChange, searchQuery]);

  const remaining = Math.max(0, maxActive - totalSelectedCount);
  const isLimitReached = totalSelectedCount >= maxActive;
  const selectedSet = new Set(selectedIds);
  const showCategories = localQuery.trim().length === 0 && categories.length > 0;
  const showTelegramFolder =
    platform === 'telegram' && (Boolean(onLoadTelegramFolder) || isGuest);

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={PLATFORM_TITLES[platform]}
      subtitle={`Осталось: ${remaining} из ${maxActive}`}
      className={cn('h-[92dvh] max-h-[92dvh]', className)}
      footer={
        <Button
          type="button"
          onClick={onConfirm}
          className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
        >
          Готово (выбрано {totalSelectedCount})
        </Button>
      }
    >
      <div className="flex flex-col gap-3">
        <SearchBar
          value={localQuery}
          onChange={setLocalQuery}
          onClear={() => {
            if (debounceTimerRef.current !== null) {
              window.clearTimeout(debounceTimerRef.current);
            }
            setLocalQuery('');
            onSearchQueryChange('');
          }}
          placeholder={PLATFORM_SEARCH_PLACEHOLDERS[platform]}
          ariaLabel={PLATFORM_SEARCH_PLACEHOLDERS[platform]}
        />

        {showTelegramFolder && (
          <TelegramFolderImportPanel
            isGuest={isGuest}
            onRequestAuth={onRequestAuth}
            onLoadFolder={onLoadTelegramFolder ?? (() => undefined)}
            loading={telegramFolderLoading}
            error={telegramFolderError}
            result={telegramFolderResult}
          />
        )}

        {showCategories && (
          <div
            role="group"
            aria-label="Категории источников"
            className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
          >
            {categories.map((cat) => {
              const active = activeCategory === cat.slug;
              return (
                <button
                  key={cat.slug}
                  type="button"
                  aria-pressed={active}
                  onClick={() => onSelectCategory?.(cat.slug)}
                  className={cn(
                    'min-h-11 shrink-0 rounded-full border px-3.5 py-2 text-ui-medium whitespace-nowrap transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
                    active
                      ? 'border-action-primary bg-action-primary text-text-on-action'
                      : 'border-border-default bg-surface-card text-text-secondary hover:border-border-strong hover:text-text-primary',
                  )}
                >
                  {cat.title}
                </button>
              );
            })}
          </div>
        )}

        {noticeMessage && (
          <InfoBanner
            tone="warning"
            description={noticeMessage}
          />
        )}

        {isLimitReached && (
          <InfoBanner
            tone="warning"
            description={`Достигнут лимит ${maxActive} источников. Снимите лишние галочки, чтобы добавить новые.`}
          />
        )}

        {error && (
          <InfoBanner
            tone="danger"
            description={error}
            action={
              onRetry ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={onRetry}
                  className="h-9 rounded-input border-border-danger bg-surface-elevated text-caption-semibold text-status-danger hover:bg-surface-danger"
                >
                  Повторить
                </Button>
              ) : undefined
            }
          />
        )}

        {loading ? (
          <div
            role="status"
            aria-label="Загрузка источников"
            className="flex flex-col gap-2"
          >
            {Array.from({ length: 5 }).map((_, index) => (
              <div
                key={index}
                className="flex items-center gap-3 rounded-card border border-border-default bg-surface-card p-3"
              >
                <Skeleton className="size-5 shrink-0 rounded-[6px]" />
                <Skeleton className="size-9 shrink-0 rounded-full" />
                <div className="flex flex-1 flex-col gap-1.5">
                  <Skeleton className="h-4 w-3/5 rounded" />
                  <Skeleton className="h-3 w-2/5 rounded" />
                </div>
              </div>
            ))}
          </div>
        ) : !error && candidates.length === 0 ? (
          <EmptyState
            variant="search"
            title="Ничего не найдено"
            description={
              localQuery.trim().length > 0
                ? 'Попробуйте изменить запрос или выберите категорию.'
                : 'В этой категории пока нет доступных источников.'
            }
            actionLabel={localQuery.trim().length > 0 ? 'Очистить поиск' : undefined}
            onAction={
              localQuery.trim().length > 0
                ? () => {
                    setLocalQuery('');
                    onSearchQueryChange('');
                  }
                : undefined
            }
          />
        ) : (
          <ul
            className="m-0 flex list-none flex-col gap-2 p-0"
            aria-label={`Список источников ${PLATFORM_TITLES[platform]}`}
          >
            {candidates.map((candidate) => {
              const checked = selectedSet.has(candidate.external_id);
              const rowDisabled = isLimitReached && !checked;
              const subscribersText = formatSubscribersCount(candidate.subscribers_count);

              return (
                <li key={candidate.external_id}>
                  <div
                    className={cn(
                      'rounded-card border px-3 py-2 transition-colors',
                      checked
                        ? 'border-action-primary-border bg-action-primary-soft/50'
                        : 'border-border-default bg-surface-card',
                      rowDisabled && 'opacity-65',
                    )}
                  >
                    <CheckboxRow
                      checked={checked}
                      disabled={rowDisabled}
                      onCheckedChange={(nextChecked) =>
                        onToggleCandidate(candidate, nextChecked)
                      }
                      className="items-center py-1"
                      label={
                        <div className="flex min-w-0 items-center gap-2.5">
                          <CandidateAvatar candidate={candidate} />
                          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                            <span className="truncate text-body-semibold text-text-primary">
                              {candidate.title}
                            </span>
                            <div className="flex flex-wrap items-center gap-1.5">
                              {candidate.subtitle ? (
                                <SourceBadge
                                  sourceType={candidate.platform}
                                  sourceName={candidate.subtitle}
                                  className="h-5 px-1.5 text-micro"
                                />
                              ) : (
                                <SourceBadge
                                  sourceType={candidate.platform}
                                  className="h-5 px-1.5 text-micro"
                                />
                              )}
                              {subscribersText && (
                                <span className="text-micro text-text-muted tabular-nums">
                                  {subscribersText}
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      }
                    />
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </BottomSheet>
  );
}
