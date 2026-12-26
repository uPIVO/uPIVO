import { useId, useState, type FormEvent } from 'react';
import { ChevronDown, FolderInput, Loader2, LogIn } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { FormField } from '@/components/FormField/FormField';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { cn } from '@/lib/utils';
import type { TelegramFolderResponse } from '@/types/api';

const TELEGRAM_FOLDER_URL_RE =
  /^(?:https?:\/\/)?(?:www\.)?(?:t\.me|telegram\.me)\/addlist\/[A-Za-z0-9_-]+(?:\?.*)?$/i;

export interface TelegramFolderImportPanelProps {
  isGuest?: boolean;
  onRequestAuth?: () => void;
  onLoadFolder: (url: string) => void | Promise<void>;
  loading?: boolean;
  error?: string | null;
  result?: TelegramFolderResponse | null;
  defaultExpanded?: boolean;
  className?: string;
}

export function TelegramFolderImportPanel({
  isGuest = false,
  onRequestAuth,
  onLoadFolder,
  loading = false,
  error = null,
  result = null,
  defaultExpanded = false,
  className,
}: TelegramFolderImportPanelProps) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [url, setUrl] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);
  const panelId = useId();

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = url.trim();
    if (!trimmed) {
      setValidationError('Вставьте ссылку вида t.me/addlist/...');
      return;
    }
    if (!TELEGRAM_FOLDER_URL_RE.test(trimmed)) {
      setValidationError('Нужна ссылка на папку формата t.me/addlist/...');
      return;
    }
    setValidationError(null);
    void onLoadFolder(trimmed);
  };

  return (
    <section
      aria-label="Импорт из папки Telegram"
      className={cn(
        'overflow-hidden rounded-card border border-border-default bg-surface-card',
        className,
      )}
    >
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={panelId}
        onClick={() => setExpanded((prev) => !prev)}
        className="flex min-h-12 w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left transition-colors hover:bg-surface-subtle focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-border-focus"
      >
        <span className="flex min-w-0 items-center gap-2.5">
          <span
            className="flex size-8 shrink-0 items-center justify-center rounded-input bg-accent-secondary-soft text-source-telegram"
            aria-hidden="true"
          >
            <FolderInput className="size-4" strokeWidth={1.9} />
          </span>
          <span className="truncate text-body-semibold text-text-primary">
            Импорт из папки Telegram
          </span>
        </span>
        <ChevronDown
          className={cn(
            'size-4 shrink-0 text-text-muted transition-transform duration-150 motion-reduce:transition-none',
            expanded && 'rotate-180',
          )}
          strokeWidth={2}
          aria-hidden="true"
        />
      </button>

      {expanded && (
        <div
          id={panelId}
          className="flex flex-col gap-3 border-t border-border-default px-3.5 py-3"
        >
          {isGuest ? (
            <div className="flex flex-col gap-2.5 rounded-input border border-border-default bg-surface-elevated p-3">
              <p className="m-0 text-ui leading-[19px] text-text-secondary">
                Войдите или зарегистрируйтесь, чтобы импортировать папку Telegram
              </p>
              {onRequestAuth && (
                <Button
                  type="button"
                  variant="outline"
                  onClick={onRequestAuth}
                  className="h-11 w-full gap-2 rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary hover:bg-surface-subtle"
                >
                  <LogIn className="size-4" strokeWidth={1.9} aria-hidden="true" />
                  <span>Войти или зарегистрироваться</span>
                </Button>
              )}
            </div>
          ) : (
            <>
              <ol className="m-0 flex list-none flex-col gap-1.5 p-0 text-caption leading-[17px] text-text-secondary">
                <li className="flex items-start gap-2">
                  <span className="font-semibold text-text-primary tabular-nums">1.</span>
                  <span>Откройте папку в Telegram</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="font-semibold text-text-primary tabular-nums">2.</span>
                  <span>Нажмите «Поделиться папкой»</span>
                </li>
                <li className="flex items-start gap-2">
                  <span className="font-semibold text-text-primary tabular-nums">3.</span>
                  <span>
                    Вставьте ссылку{' '}
                    <code className="rounded bg-surface-subtle px-1 py-0.5 font-mono text-[11px] text-text-primary">
                      t.me/addlist/...
                    </code>
                  </span>
                </li>
              </ol>

              <form onSubmit={handleSubmit} className="flex flex-col gap-2.5" noValidate>
                <FormField
                  label="Ссылка на папку"
                  type="url"
                  inputMode="url"
                  autoComplete="off"
                  placeholder="https://t.me/addlist/..."
                  value={url}
                  onChange={(event) => {
                    setUrl(event.target.value);
                    if (validationError) {
                      setValidationError(null);
                    }
                  }}
                  error={validationError}
                  disabled={loading}
                />

                <Button
                  type="submit"
                  disabled={loading}
                  className="h-11 w-full gap-2 rounded-button bg-action-primary text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
                >
                  {loading && (
                    <Loader2
                      className="size-4 animate-spin motion-reduce:animate-none"
                      strokeWidth={2}
                      aria-hidden="true"
                    />
                  )}
                  <span>{loading ? 'Загружаем каналы…' : 'Загрузить каналы'}</span>
                </Button>
              </form>

              {error && (
                <InfoBanner
                  tone="danger"
                  description={error}
                />
              )}

              {result && (
                <div
                  role="status"
                  aria-live="polite"
                  className="flex flex-wrap items-center gap-2 rounded-input border border-border-success bg-surface-success px-3 py-2"
                >
                  <Badge
                    variant="secondary"
                    className="h-6 rounded-sm border border-border-success bg-surface-elevated px-2 text-caption-semibold text-status-success"
                  >
                    {result.folder_title}
                  </Badge>
                  <span className="text-caption text-status-success tabular-nums">
                    Найдено каналов: {result.candidates.length}
                  </span>
                  {result.skipped_non_channel_count > 0 && (
                    <Badge
                      variant="secondary"
                      className="h-6 rounded-sm border border-border-default bg-surface-elevated px-2 text-caption-medium text-text-secondary tabular-nums"
                    >
                      Пропущено не-каналов: {result.skipped_non_channel_count}
                    </Badge>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}
