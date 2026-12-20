import { useId, type ReactNode } from 'react';
import { Check } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface CheckboxRowProps {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  label: ReactNode;
  error?: boolean;
  disabled?: boolean;
  id?: string;
  className?: string;
}

export function CheckboxRow({
  checked,
  onCheckedChange,
  label,
  error = false,
  disabled = false,
  id,
  className,
}: CheckboxRowProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;

  return (
    <label
      htmlFor={inputId}
      className={cn(
        'flex min-h-11 cursor-pointer items-start gap-3 py-1 select-none',
        disabled && 'cursor-not-allowed opacity-60',
        className,
      )}
    >
      <span className="relative mt-0.5 flex size-6 shrink-0 items-center justify-center">
        <input
          id={inputId}
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(event) => onCheckedChange(event.target.checked)}
          className="peer sr-only"
          aria-invalid={error}
        />
        <span
          aria-hidden="true"
          className={cn(
            'flex size-5 items-center justify-center rounded-[6px] border transition-colors peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-border-focus',
            checked
              ? 'border-action-primary bg-action-primary text-text-on-action'
              : error
                ? 'border-status-danger bg-surface-danger'
                : 'border-border-strong bg-surface-elevated',
          )}
        >
          {checked && <Check className="size-3.5" strokeWidth={2.5} />}
        </span>
      </span>
      <span className="min-w-0 flex-1 text-ui leading-[19px] text-text-secondary">
        {label}
      </span>
    </label>
  );
}
