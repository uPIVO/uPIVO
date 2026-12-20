import { useEffect, useState } from 'react';
import { Check } from 'lucide-react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import {
  SUPPORTED_PLATFORMS,
  type SourceType,
  type SupportedPlatform,
} from '@/types/api';

const PLATFORM_LABELS: Record<SupportedPlatform, string> = {
  telegram: 'Telegram',
  habr: 'Habr',
  reddit: 'Reddit',
  youtube: 'YouTube',
};

export interface FilterSourceOption {
  id: number;
  name: string;
  type: SourceType;
}

export interface FilterSheetProps {
  open: boolean;
  onClose: () => void;
  selectedPlatforms: SupportedPlatform[];
  selectedSourceIds: number[];
  sources: FilterSourceOption[];
  onApply: (filters: {
    sourceTypes: SupportedPlatform[];
    sourceIds: number[];
  }) => void;
  onReset: () => void;
}

const SOURCE_DOT_CLASSES: Record<SourceType, string> = {
  telegram: 'bg-source-telegram',
  habr: 'bg-source-habr',
  reddit: 'bg-source-reddit',
  youtube: 'bg-source-youtube',
  rss: 'bg-text-muted',
  website: 'bg-text-muted',
};

export function FilterSheet({
  open,
  onClose,
  selectedPlatforms,
  selectedSourceIds,
  sources,
  onApply,
  onReset,
}: FilterSheetProps) {
  const [draftPlatforms, setDraftPlatforms] = useState<SupportedPlatform[]>(
    selectedPlatforms,
  );
  const [draftSourceIds, setDraftSourceIds] = useState<number[]>(
    selectedSourceIds,
  );

  useEffect(() => {
    if (open) {
      setDraftPlatforms(selectedPlatforms);
      setDraftSourceIds(selectedSourceIds);
    }
  }, [open, selectedPlatforms, selectedSourceIds]);

  const togglePlatform = (platform: SupportedPlatform) => {
    setDraftPlatforms((prev) =>
      prev.includes(platform)
        ? prev.filter((item) => item !== platform)
        : [...prev, platform],
    );
  };

  const toggleSource = (sourceId: number) => {
    setDraftSourceIds((prev) =>
      prev.includes(sourceId)
        ? prev.filter((id) => id !== sourceId)
        : [...prev, sourceId],
    );
  };

  const handleReset = () => {
    setDraftPlatforms([]);
    setDraftSourceIds([]);
    onReset();
    onClose();
  };

  const handleApply = () => {
    onApply({
      sourceTypes: draftPlatforms,
      sourceIds: draftSourceIds,
    });
    onClose();
  };

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Фильтры ленты"
      hideCloseButton
      hideFooterBorder
      footer={
        <div className="flex items-center gap-2.5">
          <Button
            type="button"
            className="h-[52px] min-h-11 rounded-button border-0 bg-surface-subtle px-4 text-body-medium text-text-primary shadow-none hover:bg-surface-muted"
            onClick={handleReset}
          >
            Сбросить
          </Button>
          <Button
            type="button"
            className="h-[52px] min-h-11 flex-1 rounded-button bg-action-primary px-5 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            onClick={handleApply}
          >
            Применить фильтры
          </Button>
        </div>
      }
    >
      <section className="flex flex-col gap-2.5" aria-label="Платформы">
        <h3 className="m-0 text-body-semibold text-text-primary">Платформы</h3>
        <div
          role="group"
          aria-label="Фильтр по платформам"
          className="flex flex-wrap gap-2"
        >
          {SUPPORTED_PLATFORMS.map((platform) => {
            const active = draftPlatforms.includes(platform);
            return (
              <button
                key={platform}
                type="button"
                aria-pressed={active}
                onClick={() => togglePlatform(platform)}
                className={cn(
                  'inline-flex min-h-10 items-center gap-1.5 rounded-full border px-3.5 py-2 text-body-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
                  active
                    ? 'border-action-primary-border bg-action-primary-soft text-action-primary font-semibold'
                    : 'border-border-default bg-surface-elevated text-text-primary hover:border-border-strong',
                )}
              >
                {active && (
                  <Check
                    className="size-3.5 shrink-0"
                    strokeWidth={2.5}
                    aria-hidden="true"
                  />
                )}
                <span>{PLATFORM_LABELS[platform]}</span>
              </button>
            );
          })}
        </div>
      </section>

      <section className="flex flex-col gap-2.5" aria-label="Источники">
        <h3 className="m-0 text-body-semibold text-text-primary">Источники</h3>
        {sources.length === 0 ? (
          <p className="m-0 rounded-card border border-border-default bg-surface-card px-4 py-3 text-ui text-text-muted">
            Источники ещё не добавлены
          </p>
        ) : (
          <div
            role="group"
            aria-label="Фильтр по источникам"
            className="flex flex-col gap-2"
          >
            {sources.map((source) => {
              const checked = draftSourceIds.includes(source.id);
              return (
                <button
                  key={source.id}
                  type="button"
                  aria-pressed={checked}
                  onClick={() => toggleSource(source.id)}
                  className={cn(
                    'flex min-h-12 w-full items-center gap-3 rounded-input border px-3.5 py-2.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
                    checked
                      ? 'border-action-primary bg-action-primary-soft text-text-primary'
                      : 'border-border-default bg-surface-card text-text-primary hover:border-border-strong',
                  )}
                >
                  <span
                    className={cn(
                      'inline-flex size-5 shrink-0 items-center justify-center rounded-xs border',
                      checked
                        ? 'border-action-primary bg-action-primary text-text-on-action'
                        : 'border-border-strong bg-surface-elevated',
                    )}
                    aria-hidden="true"
                  >
                    {checked && <Check className="size-3.5" strokeWidth={2.5} />}
                  </span>
                  <span
                    className={cn(
                      'size-2 shrink-0 rounded-full',
                      SOURCE_DOT_CLASSES[source.type],
                    )}
                    aria-hidden="true"
                  />
                  <span className="min-w-0 flex-1 truncate text-body-medium">
                    {source.name}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </section>
    </BottomSheet>
  );
}
