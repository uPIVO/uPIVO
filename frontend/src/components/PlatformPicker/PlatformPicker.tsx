import { cn } from '@/lib/utils';
import { SUPPORTED_PLATFORMS, type SupportedPlatform } from '@/types/api';

const PLATFORM_META: Record<
  SupportedPlatform,
  { label: string; dotClass: string; activeClass: string }
> = {
  telegram: {
    label: 'Telegram',
    dotClass: 'bg-source-telegram',
    activeClass: 'border-source-telegram bg-accent-secondary-soft text-source-telegram',
  },
  habr: {
    label: 'Habr',
    dotClass: 'bg-source-habr',
    activeClass: 'border-source-habr bg-surface-success text-source-habr',
  },
  reddit: {
    label: 'Reddit',
    dotClass: 'bg-source-reddit',
    activeClass: 'border-source-reddit bg-action-primary-soft text-source-reddit',
  },
  youtube: {
    label: 'YouTube',
    dotClass: 'bg-source-youtube',
    activeClass: 'border-source-youtube bg-surface-danger text-source-youtube',
  },
};

export interface PlatformPickerSingleProps {
  multiple?: false;
  value: SupportedPlatform | null;
  onChange: (platform: SupportedPlatform) => void;
  className?: string;
  ariaLabel?: string;
}

export interface PlatformPickerMultiProps {
  multiple: true;
  values: SupportedPlatform[];
  onChange: (platforms: SupportedPlatform[]) => void;
  className?: string;
  ariaLabel?: string;
}

export type PlatformPickerProps =
  | PlatformPickerSingleProps
  | PlatformPickerMultiProps;

export function PlatformPicker(props: PlatformPickerProps) {
  const { className, ariaLabel = 'Выбор платформы' } = props;

  const isSelected = (platform: SupportedPlatform) =>
    props.multiple
      ? props.values.includes(platform)
      : props.value === platform;

  const handleToggle = (platform: SupportedPlatform) => {
    if (props.multiple) {
      const exists = props.values.includes(platform);
      const next = exists
        ? props.values.filter((item) => item !== platform)
        : [...props.values, platform];
      props.onChange(next);
      return;
    }
    props.onChange(platform);
  };

  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={cn('grid grid-cols-2 gap-2', className)}
    >
      {SUPPORTED_PLATFORMS.map((platform) => {
        const meta = PLATFORM_META[platform];
        const active = isSelected(platform);
        return (
          <button
            key={platform}
            type="button"
            aria-pressed={active}
            onClick={() => handleToggle(platform)}
            className={cn(
              'flex min-h-12 items-center gap-2.5 rounded-input border px-3.5 py-2.5 text-body-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
              active
                ? cn(meta.activeClass, 'font-semibold')
                : 'border-border-default bg-surface-card text-text-secondary hover:border-border-strong hover:text-text-primary',
            )}
          >
            <span
              className={cn('size-2.5 shrink-0 rounded-full', meta.dotClass)}
              aria-hidden="true"
            />
            <span className="truncate">{meta.label}</span>
          </button>
        );
      })}
    </div>
  );
}
