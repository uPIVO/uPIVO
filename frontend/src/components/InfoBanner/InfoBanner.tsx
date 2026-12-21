import type { ReactNode } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Info,
  Sparkles,
} from 'lucide-react';
import { cn } from '@/lib/utils';

export type InfoBannerTone =
  | 'info'
  | 'success'
  | 'warning'
  | 'danger'
  | 'primary';

export interface InfoBannerProps {
  tone?: InfoBannerTone;
  title?: string;
  description: ReactNode;
  icon?: ReactNode;
  action?: ReactNode;
  className?: string;
}

const TONE_CLASSES: Record<InfoBannerTone, string> = {
  info: 'border-accent-secondary-border bg-accent-secondary-soft text-accent-secondary',
  success: 'border-border-success bg-surface-success text-status-success',
  warning: 'border-border-warning bg-surface-warning text-status-warning',
  danger: 'border-border-danger bg-surface-danger text-status-danger',
  primary: 'border-action-primary-border bg-action-primary-soft text-action-primary',
};

function renderDefaultIcon(tone: InfoBannerTone): ReactNode {
  switch (tone) {
    case 'success':
      return <CheckCircle2 className="size-[18px]" strokeWidth={1.9} />;
    case 'warning':
      return <AlertTriangle className="size-[18px]" strokeWidth={1.9} />;
    case 'danger':
      return <AlertCircle className="size-[18px]" strokeWidth={1.9} />;
    case 'primary':
      return <Sparkles className="size-[18px]" strokeWidth={1.9} />;
    case 'info':
    default:
      return <Info className="size-[18px]" strokeWidth={1.9} />;
  }
}

export function InfoBanner({
  tone = 'info',
  title,
  description,
  icon,
  action,
  className,
}: InfoBannerProps) {
  return (
    <div
      role={tone === 'danger' ? 'alert' : 'status'}
      className={cn(
        'flex items-start gap-3 rounded-card border px-4 py-3',
        TONE_CLASSES[tone],
        className,
      )}
    >
      <span className="mt-0.5 shrink-0" aria-hidden="true">
        {icon ?? renderDefaultIcon(tone)}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {title && (
          <p className="m-0 text-body-semibold">{title}</p>
        )}
        <div className="text-ui leading-[18px]">{description}</div>
        {action && <div className="pt-1">{action}</div>}
      </div>
    </div>
  );
}
