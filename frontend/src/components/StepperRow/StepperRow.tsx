import { Minus, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export interface StepperRowProps {
  label: string;
  description?: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  unit?: string;
  onChange: (nextValue: number) => void;
  className?: string;
}

export function StepperRow({
  label,
  description,
  value,
  min,
  max,
  step = 1,
  unit,
  onChange,
  className,
}: StepperRowProps) {
  const canDecrement = value - step >= min;
  const canIncrement = value + step <= max;

  return (
    <div
      className={cn(
        'flex min-h-[76px] w-full items-center justify-between gap-3 rounded-card border border-border-default bg-surface-card px-4 py-3',
        className,
      )}
    >
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="text-body-semibold text-text-primary">{label}</span>
        {description && (
          <span className="text-caption text-text-muted">{description}</span>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="icon"
          disabled={!canDecrement}
          onClick={() => onChange(Math.max(min, value - step))}
          aria-label={`Уменьшить: ${label}`}
          className="size-11 rounded-input border border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle disabled:opacity-40"
        >
          <Minus className="size-4" strokeWidth={2} />
        </Button>

        <span className="min-w-[44px] text-center text-body-semibold text-text-primary tabular-nums">
          {unit ? `${value}\u00A0${unit}` : value}
        </span>

        <Button
          type="button"
          variant="outline"
          size="icon"
          disabled={!canIncrement}
          onClick={() => onChange(Math.min(max, value + step))}
          aria-label={`Увеличить: ${label}`}
          className="size-11 rounded-input border border-border-default bg-surface-elevated text-text-primary shadow-none hover:bg-surface-subtle disabled:opacity-40"
        >
          <Plus className="size-4" strokeWidth={2} />
        </Button>
      </div>
    </div>
  );
}
