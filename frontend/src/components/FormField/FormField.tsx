import { useId, useState, type InputHTMLAttributes, type ReactNode } from 'react';
import { AlertCircle, Eye, EyeOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { cn } from '@/lib/utils';

export interface FormFieldProps
  extends Omit<InputHTMLAttributes<HTMLInputElement>, 'id'> {
  id?: string;
  label: string;
  error?: string | null;
  hint?: string;
  leftElement?: ReactNode;
  rightElement?: ReactNode;
  containerClassName?: string;
}

export function FormField({
  id,
  label,
  error,
  hint,
  leftElement,
  rightElement,
  containerClassName,
  className,
  ...inputProps
}: FormFieldProps) {
  const generatedId = useId();
  const fieldId = id ?? generatedId;
  const errorId = `${fieldId}-error`;
  const hintId = `${fieldId}-hint`;

  return (
    <div className={cn('flex flex-col gap-1.5', containerClassName)}>
      <Label
        htmlFor={fieldId}
        className="text-body-medium text-text-primary"
      >
        {label}
      </Label>
      <div className="relative flex items-center">
        {leftElement && (
          <div className="pointer-events-none absolute left-3.5 flex items-center text-text-muted">
            {leftElement}
          </div>
        )}
        <Input
          id={fieldId}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? errorId : hint ? hintId : undefined}
          className={cn(
            'h-12 w-full rounded-input border-border-default bg-surface-elevated px-3.5 text-body text-text-primary shadow-none placeholder:text-text-muted focus-visible:border-border-focus focus-visible:ring-border-focus/20',
            leftElement ? 'pl-10' : '',
            rightElement ? 'pr-12' : '',
            error && 'border-status-danger focus-visible:border-status-danger focus-visible:ring-status-danger/20',
            className,
          )}
          {...inputProps}
        />
        {rightElement && (
          <div className="absolute right-0.5 flex items-center">
            {rightElement}
          </div>
        )}
      </div>
      {error ? (
        <span
          id={errorId}
          role="alert"
          className="inline-flex items-center gap-1.5 text-caption-medium text-status-danger"
        >
          <AlertCircle className="size-3.5 shrink-0" strokeWidth={2} aria-hidden="true" />
          <span>{error}</span>
        </span>
      ) : (
        hint && (
          <span id={hintId} className="text-caption text-text-muted">
            {hint}
          </span>
        )
      )}
    </div>
  );
}

export type PasswordFieldProps = Omit<FormFieldProps, 'type' | 'rightElement'>;

export function PasswordField(props: PasswordFieldProps) {
  const [visible, setVisible] = useState(false);

  return (
    <FormField
      {...props}
      type={visible ? 'text' : 'password'}
      rightElement={
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={() => setVisible((prev) => !prev)}
          aria-label={visible ? 'Скрыть пароль' : 'Показать пароль'}
          className="size-11 rounded-input text-text-secondary hover:bg-transparent hover:text-text-primary"
        >
          {visible ? (
            <EyeOff className="size-[18px]" strokeWidth={1.8} />
          ) : (
            <Eye className="size-[18px]" strokeWidth={1.8} />
          )}
        </Button>
      }
    />
  );
}
