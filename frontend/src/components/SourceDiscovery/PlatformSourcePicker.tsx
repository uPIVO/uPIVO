import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import {
  ArrowLeft,
  ChevronRight,
  Download,
  Loader2,
  ShieldCheck,
} from 'lucide-react';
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
  AccountImportPlatform,
  ImportCandidate,
  ImportSessionResponse,
  SourceCatalogCategory,
  SourceImportCapabilities,
  SupportedPlatform,
  TelegramFolderResponse,
  TelegramImportVerifyResponse,
} from '@/types/api';
import { TelegramAccountImportPanel } from './TelegramAccountImportPanel';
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

const OAUTH_CARD_COPY: Record<
  AccountImportPlatform,
  { title: string; subtitle: string; iconBg: string }
> = {
  youtube: {
    title: 'Загрузить мои подписки YouTube',
    subtitle: 'Войдите через Google — покажем ваши подписки для выбора. Токен не сохраняем.',
    iconBg: 'bg-surface-danger text-source-youtube',
  },
  reddit: {
    title: 'Загрузить мои сабреддиты Reddit',
    subtitle: 'Войдите через Reddit — покажем ваши подписки для выбора. Токен не сохраняем.',
    iconBg: 'bg-action-primary-soft text-source-reddit',
  },
};

type TelegramTabId = 'catalog' | 'folder' | 'account';

const TELEGRAM_TABS: { id: TelegramTabId; label: string }[] = [
  { id: 'catalog', label: 'Поиск и подборки' },
  { id: 'folder', label: 'Из папки' },
  { id: 'account', label: 'Из моих подписок' },
];

function isAccountImportPlatform(platform: SupportedPlatform): platform is AccountImportPlatform {
  return platform === 'youtube' || platform === 'reddit';
}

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
        referrerPolicy="no-referrer"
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

function CandidateList({
  candidates,
  selectedSet,
  isLimitReached,
  platform,
  onToggleCandidate,
}: {
  candidates: ImportCandidate[];
  selectedSet: Set<string>;
  isLimitReached: boolean;
  platform: SupportedPlatform;
  onToggleCandidate: (candidate: ImportCandidate, checked: boolean) => void;
}) {
  return (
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
  capabilities?: SourceImportCapabilities | null;
  onStartOAuth?: (platform: AccountImportPlatform) => void | Promise<void>;
  oauthStarting?: boolean;
  onTelegramAccountStart?: (phone: string) => Promise<{ handshake_id: string }>;
  onTelegramAccountVerifyCode?: (payload: {
    handshake_id: string;
    phone: string;
    code: string;
  }) => Promise<TelegramImportVerifyResponse>;
  onTelegramAccountVerifyPassword?: (payload: {
    handshake_id: string;
    password: string;
  }) => Promise<TelegramImportVerifyResponse>;
  onTelegramAccountCancel?: (handshakeId: string) => void | Promise<void>;
  onTelegramAccountCompleted?: (
    result: Extract<TelegramImportVerifyResponse, { status: 'completed' }>,
  ) => void;
  importSession?: ImportSessionResponse | null;
  importSessionLoading?: boolean;
  onClearImportSession?: () => void;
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
  capabilities = null,
  onStartOAuth,
  oauthStarting = false,
  onTelegramAccountStart,
  onTelegramAccountVerifyCode,
  onTelegramAccountVerifyPassword,
  onTelegramAccountCancel,
  onTelegramAccountCompleted,
  importSession = null,
  importSessionLoading = false,
  onClearImportSession,
  className,
}: PlatformSourcePickerProps) {
  const [localQuery, setLocalQuery] = useState(searchQuery);
  const [activeTelegramTab, setActiveTelegramTab] = useState<TelegramTabId>('catalog');
  const debounceTimerRef = useRef<number | null>(null);
  const isFirstRenderRef = useRef(true);
  const tabRefs = useRef<Record<TelegramTabId, HTMLButtonElement | null>>({
    catalog: null,
    folder: null,
    account: null,
  });
  const tabIdPrefix = useId();

  useEffect(() => {
    setLocalQuery(searchQuery);
  }, [searchQuery, platform, open]);

  useEffect(() => {
    if (!open) {
      setActiveTelegramTab('catalog');
      return;
    }
    if (platform === 'telegram' && importSession) {
      setActiveTelegramTab('account');
    }
  }, [open, platform, importSession]);

  useEffect(() => {
    if (isFirstRenderRef.current) {
      isFirstRenderRef.current = false;
      return;
    }

    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
    }

    if (importSession) {
      // Import session filtering happens synchronously in memory.
      return;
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
  }, [importSession, localQuery, onSearchQueryChange, searchQuery]);

  const remaining = Math.max(0, maxActive - totalSelectedCount);
  const isLimitReached = totalSelectedCount >= maxActive;
  const selectedSet = new Set(selectedIds);
  const showCategories =
    !importSession && localQuery.trim().length === 0 && categories.length > 0;

  const isOAuthPlatform = isAccountImportPlatform(platform);
  const oauthEnabled = isOAuthPlatform
    ? capabilities !== null
      ? platform === 'youtube'
        ? capabilities.youtube_oauth
        : capabilities.reddit_oauth
      : isGuest
        ? false
        : Boolean(onStartOAuth)
    : false;
  const showOAuthCard = isOAuthPlatform && oauthEnabled && !importSession;

  const telegramAccountEnabled = capabilities
    ? capabilities.telegram_mtproto
    : !isGuest;

  const filteredImportCandidates = useMemo(() => {
    if (!importSession) {
      return [];
    }
    const normalized = localQuery.trim().toLowerCase();
    if (!normalized) {
      return importSession.candidates;
    }
    return importSession.candidates.filter((candidate) => {
      const title = candidate.title.toLowerCase();
      const subtitle = (candidate.subtitle ?? '').toLowerCase();
      const externalId = candidate.external_id.toLowerCase();
      return (
        title.includes(normalized) ||
        subtitle.includes(normalized) ||
        externalId.includes(normalized)
      );
    });
  }, [importSession, localQuery]);

  const handleTelegramTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) => {
    let nextIndex = index;
    if (event.key === 'ArrowRight') {
      nextIndex = (index + 1) % TELEGRAM_TABS.length;
    } else if (event.key === 'ArrowLeft') {
      nextIndex = (index - 1 + TELEGRAM_TABS.length) % TELEGRAM_TABS.length;
    } else if (event.key === 'Home') {
      nextIndex = 0;
    } else if (event.key === 'End') {
      nextIndex = TELEGRAM_TABS.length - 1;
    } else {
      return;
    }
    event.preventDefault();
    const nextTab = TELEGRAM_TABS[nextIndex];
    setActiveTelegramTab(nextTab.id);
    tabRefs.current[nextTab.id]?.focus();
  };

  const handleOAuthCardClick = () => {
    if (!isOAuthPlatform) return;
    if (isGuest) {
      onRequestAuth?.();
      return;
    }
    void onStartOAuth?.(platform);
  };

  const renderImportSessionView = () => {
    if (!importSession) return null;
    const totalImported = importSession.candidates.length;

    return (
      <div className="flex flex-col gap-3">
        <div className="flex items-center justify-between gap-2 rounded-card border border-border-default bg-surface-card px-3.5 py-2.5">
          <div className="flex min-w-0 items-center gap-2">
            <h3 className="m-0 truncate text-body-semibold text-text-primary tabular-nums">
              Мои подписки ({totalImported})
            </h3>
          </div>
          {onClearImportSession && (
            <button
              type="button"
              onClick={() => {
                setLocalQuery('');
                setActiveTelegramTab('catalog');
                onClearImportSession();
              }}
              className="inline-flex min-h-10 shrink-0 items-center gap-1 rounded-input px-2.5 text-caption-semibold text-text-secondary transition-colors hover:bg-surface-subtle hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
            >
              <ArrowLeft className="size-3.5" strokeWidth={2} aria-hidden="true" />
              <span>К поиску</span>
            </button>
          )}
        </div>

        <SearchBar
          value={localQuery}
          onChange={setLocalQuery}
          onClear={() => setLocalQuery('')}
          placeholder="Фильтр по моим подпискам"
          ariaLabel="Фильтр по моим подпискам"
        />

        {importSession.truncated && (
          <InfoBanner
            tone="info"
            description="Показаны первые 200 подписок"
          />
        )}

        {importSession.skipped_count > 0 && (
          <p className="m-0 px-1 text-caption text-text-muted tabular-nums">
            Пропущено не-каналов и закрытых: {importSession.skipped_count}
          </p>
        )}

        {isLimitReached && (
          <InfoBanner
            tone="warning"
            description={`Достигнут лимит ${maxActive} источников. Снимите лишние галочки, чтобы добавить новые.`}
          />
        )}

        {totalImported === 0 ? (
          <EmptyState
            variant="sources"
            title="Подписок не найдено"
            description="Не найдено публичных каналов для импорта. Вы можете найти нужные через поиск."
            actionLabel={onClearImportSession ? 'Перейти к поиску' : undefined}
            onAction={
              onClearImportSession
                ? () => {
                    setLocalQuery('');
                    setActiveTelegramTab('catalog');
                    onClearImportSession();
                  }
                : undefined
            }
          />
        ) : filteredImportCandidates.length === 0 ? (
          <EmptyState
            variant="search"
            title="Ничего не найдено"
            description="Попробуйте изменить запрос, чтобы найти канал среди ваших подписок."
            actionLabel="Очистить поиск"
            onAction={() => setLocalQuery('')}
          />
        ) : (
          <CandidateList
            candidates={filteredImportCandidates}
            selectedSet={selectedSet}
            isLimitReached={isLimitReached}
            platform={platform}
            onToggleCandidate={onToggleCandidate}
          />
        )}
      </div>
    );
  };

  const renderCatalogSection = () => (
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
        <CandidateList
          candidates={candidates}
          selectedSet={selectedSet}
          isLimitReached={isLimitReached}
          platform={platform}
          onToggleCandidate={onToggleCandidate}
        />
      )}
    </div>
  );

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
        {importSessionLoading ? (
          <div
            role="status"
            aria-label="Загрузка ваших подписок"
            className="flex flex-col items-center gap-3 rounded-card border border-border-default bg-surface-card p-6 text-center"
          >
            <Loader2
              className="size-6 animate-spin text-action-primary motion-reduce:animate-none"
              strokeWidth={2}
              aria-hidden="true"
            />
            <p className="m-0 text-ui text-text-secondary">
              Загружаем ваши подписки…
            </p>
          </div>
        ) : importSession ? (
          renderImportSessionView()
        ) : platform === 'telegram' ? (
          <>
            <div
              role="tablist"
              aria-label="Способ добавления каналов Telegram"
              className="-mx-4 flex overflow-x-auto border-b border-border-default px-4 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
            >
              {TELEGRAM_TABS.map((tab, index) => {
                const selected = activeTelegramTab === tab.id;
                const tabId = `${tabIdPrefix}-tab-${tab.id}`;
                return (
                  <button
                    key={tab.id}
                    ref={(el) => {
                      tabRefs.current[tab.id] = el;
                    }}
                    id={tabId}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    tabIndex={selected ? 0 : -1}
                    onClick={() => setActiveTelegramTab(tab.id)}
                    onKeyDown={(event) => handleTelegramTabKeyDown(event, index)}
                    className={cn(
                      'relative min-h-11 shrink-0 px-3 py-2.5 text-ui-medium whitespace-nowrap transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-border-focus',
                      selected
                        ? 'text-action-primary after:absolute after:inset-x-1 after:bottom-0 after:border-b-2 after:border-action-primary after:content-[""]'
                        : 'text-text-secondary hover:text-text-primary',
                    )}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <div
              role="tabpanel"
              aria-labelledby={`${tabIdPrefix}-tab-catalog`}
              hidden={activeTelegramTab !== 'catalog'}
            >
              {activeTelegramTab === 'catalog' && renderCatalogSection()}
            </div>

            <div
              role="tabpanel"
              aria-labelledby={`${tabIdPrefix}-tab-folder`}
              hidden={activeTelegramTab !== 'folder'}
            >
              {activeTelegramTab === 'folder' && (
                <div className="flex flex-col gap-3">
                  <TelegramFolderImportPanel
                    defaultExpanded
                    isGuest={isGuest}
                    onRequestAuth={onRequestAuth}
                    onLoadFolder={onLoadTelegramFolder ?? (() => undefined)}
                    loading={telegramFolderLoading}
                    error={telegramFolderError}
                    result={telegramFolderResult}
                  />
                  {isLimitReached &&
                    telegramFolderResult &&
                    telegramFolderResult.candidates.length > 0 && (
                      <InfoBanner
                        tone="warning"
                        description={`Достигнут лимит ${maxActive} источников. Снимите лишние галочки, чтобы добавить новые.`}
                      />
                    )}
                  {telegramFolderResult &&
                    (telegramFolderResult.candidates.length > 0 ? (
                      <CandidateList
                        candidates={telegramFolderResult.candidates}
                        selectedSet={selectedSet}
                        isLimitReached={isLimitReached}
                        platform={platform}
                        onToggleCandidate={onToggleCandidate}
                      />
                    ) : (
                      <EmptyState
                        variant="sources"
                        title="Публичных каналов не найдено"
                        description="В этой папке нет публичных каналов, которые можно добавить."
                      />
                    ))}
                </div>
              )}
            </div>

            <div
              role="tabpanel"
              aria-labelledby={`${tabIdPrefix}-tab-account`}
              hidden={activeTelegramTab !== 'account'}
            >
              {activeTelegramTab === 'account' && (
                <TelegramAccountImportPanel
                  enabled={telegramAccountEnabled}
                  isGuest={isGuest}
                  onRequestAuth={onRequestAuth}
                  onStart={onTelegramAccountStart}
                  onVerifyCode={onTelegramAccountVerifyCode}
                  onVerifyPassword={onTelegramAccountVerifyPassword}
                  onCancel={onTelegramAccountCancel}
                  onCompleted={onTelegramAccountCompleted}
                />
              )}
            </div>
          </>
        ) : (
          <>
            {showOAuthCard && isOAuthPlatform && (
              <button
                type="button"
                disabled={oauthStarting}
                onClick={handleOAuthCardClick}
                className="flex min-h-11 w-full items-center gap-3 rounded-card border border-border-default bg-surface-card p-3.5 text-left transition-colors hover:border-border-strong hover:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus disabled:opacity-70"
              >
                <span
                  className={cn(
                    'flex size-10 shrink-0 items-center justify-center rounded-input',
                    OAUTH_CARD_COPY[platform].iconBg,
                  )}
                  aria-hidden="true"
                >
                  {oauthStarting ? (
                    <Loader2
                      className="size-5 animate-spin motion-reduce:animate-none"
                      strokeWidth={2}
                    />
                  ) : (
                    <Download className="size-5" strokeWidth={1.8} />
                  )}
                </span>
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="text-body-semibold text-text-primary">
                    {OAUTH_CARD_COPY[platform].title}
                  </span>
                  <span className="flex items-start gap-1 text-caption leading-[16px] text-text-secondary">
                    <ShieldCheck
                      className="mt-0.5 size-3.5 shrink-0 text-status-success"
                      strokeWidth={2}
                      aria-hidden="true"
                    />
                    <span>{OAUTH_CARD_COPY[platform].subtitle}</span>
                  </span>
                </span>
                <ChevronRight
                  className="size-4 shrink-0 text-text-muted"
                  strokeWidth={2}
                  aria-hidden="true"
                />
              </button>
            )}
            {renderCatalogSection()}
          </>
        )}
      </div>
    </BottomSheet>
  );
}
