import { FileDown, Link2 } from 'lucide-react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';

export interface ShareExportSheetProps {
  open: boolean;
  onClose: () => void;
  /** Необязателен; сохранён для совместимости вызовов (не выводится в subtitle). */
  title?: string;
  shareUrl: string;
  markdownContent: string;
  markdownFilename: string;
  onCopied?: () => void;
  onExported?: () => void;
  onCopyError?: () => void;
}

function sanitizeMarkdownFilename(rawName: string): string {
  const cleaned = rawName
    .trim()
    .replace(/[\\/:*?"<>|]+/g, '-')
    .replace(/\s+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '');
  const base = cleaned || 'upivo-material';
  return base.toLowerCase().endsWith('.md') ? base : `${base}.md`;
}

function triggerMarkdownDownload(content: string, filename: string): void {
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = sanitizeMarkdownFilename(filename);
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => {
    URL.revokeObjectURL(objectUrl);
  }, 1000);
}

export function ShareExportSheet({
  open,
  onClose,
  shareUrl,
  markdownContent,
  markdownFilename,
  onCopied,
  onExported,
  onCopyError,
}: ShareExportSheetProps) {
  const handleCopyLink = async () => {
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        await navigator.clipboard.writeText(shareUrl);
        onCopied?.();
        onClose();
        return;
      }
      onCopyError?.();
    } catch {
      onCopyError?.();
    }
  };

  const handleExportMarkdown = () => {
    triggerMarkdownDownload(markdownContent, markdownFilename);
    onExported?.();
    onClose();
  };

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Поделиться и экспорт"
    >
      <div className="flex flex-col gap-2">
        <button
          type="button"
          onClick={() => void handleCopyLink()}
          className="flex min-h-14 w-full items-center gap-3 rounded-card border border-border-default bg-surface-card px-4 py-3 text-left text-text-primary transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
        >
          <span
            className="inline-flex size-10 shrink-0 items-center justify-center rounded-input border border-border-default bg-surface-elevated text-text-secondary"
            aria-hidden="true"
          >
            <Link2 className="size-[18px]" strokeWidth={1.8} />
          </span>
          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span className="text-body-medium text-text-primary">
              Скопировать ссылку
            </span>
            <span className="truncate text-caption text-text-muted">
              {shareUrl}
            </span>
          </span>
        </button>

        <button
          type="button"
          onClick={handleExportMarkdown}
          className="flex min-h-14 w-full items-center gap-3 rounded-card border border-border-default bg-surface-card px-4 py-3 text-left text-text-primary transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
        >
          <span
            className="inline-flex size-10 shrink-0 items-center justify-center rounded-input border border-border-default bg-surface-elevated text-text-secondary"
            aria-hidden="true"
          >
            <FileDown className="size-[18px]" strokeWidth={1.8} />
          </span>
          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span className="text-body-medium text-text-primary">
              Экспортировать в Markdown (.md)
            </span>
            <span className="truncate text-caption text-text-muted">
              {sanitizeMarkdownFilename(markdownFilename)}
            </span>
          </span>
        </button>
      </div>
    </BottomSheet>
  );
}
