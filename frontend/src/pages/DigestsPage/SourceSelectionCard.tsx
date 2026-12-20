import { useState } from 'react';
import { Check, ChevronDown, Library } from 'lucide-react';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import type { SourceLinkResponse } from '@/types/api';

const PLATFORM_LABELS: Record<string, string> = {
  telegram: 'Telegram',
  habr: 'Habr',
  reddit: 'Reddit',
  youtube: 'YouTube',
};

export interface SourceSelectionCardProps {
  sources: SourceLinkResponse[];
  selectedIds: number[];
  onChange: (nextIds: number[]) => void;
  title?: string;
}

export function SourceSelectionCard({
  sources,
  selectedIds,
  onChange,
  title = 'Источники в выборке',
}: SourceSelectionCardProps) {
  const [expanded, setExpanded] = useState(true);
  const selectedSet = new Set(selectedIds);
  const allSelected =
    sources.length > 0 && sources.every((src) => selectedSet.has(src.source_id));

  const toggleSource = (sourceId: number) => {
    if (selectedSet.has(sourceId)) {
      onChange(selectedIds.filter((id) => id !== sourceId));
    } else {
      onChange([...selectedIds, sourceId]);
    }
  };

  const toggleAll = () => {
    if (allSelected) {
      onChange([]);
    } else {
      onChange(sources.map((src) => src.source_id));
    }
  };

  return (
    <section className="flex flex-col gap-2" aria-label={title}>
      <div className="flex items-center justify-between gap-2 rounded-card border border-border-default bg-surface-card px-3.5 py-2.5">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
          className="flex min-h-11 min-w-0 flex-1 items-center gap-3 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
        >
          <span
            className="inline-flex size-9 shrink-0 items-center justify-center rounded-input border border-border-default bg-surface-elevated text-text-secondary"
            aria-hidden="true"
          >
            <Library className="size-[18px]" strokeWidth={1.8} />
          </span>
          <h2 className="m-0 min-w-0 flex-1 truncate text-body-semibold text-text-primary">
            {title}
          </h2>
          <span className="inline-flex shrink-0 items-center rounded-full border border-border-default bg-surface-elevated px-2.5 py-0.5 text-caption-medium text-text-secondary tabular-nums">
            {selectedIds.length} из {sources.length}
          </span>
          <ChevronDown
            className={cn(
              'size-4 shrink-0 text-text-muted transition-transform',
              expanded && 'rotate-180',
            )}
            strokeWidth={1.8}
            aria-hidden="true"
          />
        </button>
      </div>

      {expanded && (
        <>
          {sources.length > 1 && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={toggleAll}
                className="min-h-11 rounded-sm px-2 text-ui-medium text-action-primary hover:bg-action-primary-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
              >
                {allSelected ? 'Снять все' : 'Выбрать все'}
              </button>
            </div>
          )}

          {sources.length === 0 ? (
            <Card className="rounded-card border-border-default bg-surface-card p-4 shadow-none">
              <p className="m-0 text-ui text-text-secondary">
                Источники ещё не добавлены. Дайджест будет собираться по всем
                доступным публикациям после подключения каналов.
              </p>
            </Card>
          ) : (
            <div
              role="group"
              aria-label="Выбор источников"
              className="flex flex-col gap-2"
            >
              {sources.map((source) => {
                const checked = selectedSet.has(source.source_id);
                const platformLabel = PLATFORM_LABELS[source.type] ?? source.type;
                return (
                  <button
                    key={source.source_id}
                    type="button"
                    aria-pressed={checked}
                    onClick={() => toggleSource(source.source_id)}
                    className={cn(
                      'flex min-h-12 w-full items-center gap-3 rounded-card border px-3.5 py-2.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
                      checked
                        ? 'border-action-primary bg-action-primary-soft'
                        : 'border-border-default bg-surface-card hover:border-border-strong',
                    )}
                  >
                    <span
                      aria-hidden="true"
                      className={cn(
                        'flex size-5 shrink-0 items-center justify-center rounded-[6px] border transition-colors',
                        checked
                          ? 'border-action-primary bg-action-primary text-text-on-action'
                          : 'border-border-strong bg-surface-elevated',
                      )}
                    >
                      {checked && <Check className="size-3.5" strokeWidth={2.5} />}
                    </span>
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate text-body-medium text-text-primary">
                        {source.name}
                      </span>
                      <span className="truncate text-caption text-text-muted">
                        {platformLabel}
                        {!source.enabled ? ' · Отключён' : ''}
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </>
      )}
    </section>
  );
}
