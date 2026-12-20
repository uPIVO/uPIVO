import { useEffect, useState } from 'react';
import { Check, Folder, FolderPlus } from 'lucide-react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export interface FolderPickerOption {
  id: number;
  name: string;
  count?: number;
}

export interface FolderPickerSheetProps {
  open: boolean;
  onClose: () => void;
  folders: FolderPickerOption[];
  selectedFolderId: number | null;
  onSelect: (folderId: number | null) => void;
  title?: string;
  subtitle?: string;
  saving?: boolean;
  onCreateFolder?: () => void;
}

export function FolderPickerSheet({
  open,
  onClose,
  folders,
  selectedFolderId,
  onSelect,
  title = 'Выбор папки',
  subtitle = 'Выберите папку для сохранения материала',
  saving = false,
  onCreateFolder,
}: FolderPickerSheetProps) {
  const [draftFolderId, setDraftFolderId] = useState<number | null>(
    selectedFolderId,
  );

  useEffect(() => {
    if (open) {
      setDraftFolderId(selectedFolderId);
    }
  }, [open, selectedFolderId]);

  const handleSave = () => {
    onSelect(draftFolderId);
  };

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={title}
      subtitle={subtitle}
      dismissible={!saving}
      footer={
        <div className="flex flex-col gap-2">
          <Button
            type="button"
            disabled={saving}
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            onClick={handleSave}
          >
            {saving ? 'Сохраняем…' : 'Сохранить'}
          </Button>
          {onCreateFolder && (
            <Button
              type="button"
              variant="outline"
              className="h-11 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-medium text-text-primary shadow-none hover:bg-surface-subtle"
              onClick={onCreateFolder}
            >
              <FolderPlus className="size-[18px]" strokeWidth={1.8} />
              <span>Создать папку</span>
            </Button>
          )}
        </div>
      }
    >
      <div
        role="group"
        aria-label="Список папок"
        className="flex flex-col gap-2"
      >
        <button
          type="button"
          aria-pressed={draftFolderId === null}
          onClick={() => setDraftFolderId(null)}
          className={cn(
            'flex min-h-12 w-full items-center gap-3 rounded-card border px-3.5 py-2.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
            draftFolderId === null
              ? 'border-action-primary bg-action-primary-soft text-text-primary'
              : 'border-border-default bg-surface-card text-text-primary hover:border-border-strong',
          )}
        >
          <span
            className={cn(
              'inline-flex size-9 shrink-0 items-center justify-center rounded-input border bg-surface-elevated',
              draftFolderId === null
                ? 'border-action-primary-border text-action-primary'
                : 'border-border-default text-text-secondary',
            )}
            aria-hidden="true"
          >
            <Folder className="size-[18px]" strokeWidth={1.8} />
          </span>
          <span className="min-w-0 flex-1 truncate text-body-medium">
            Без папки
          </span>
          {draftFolderId === null && (
            <Check
              className="size-[18px] shrink-0 text-action-primary"
              strokeWidth={2.2}
              aria-hidden="true"
            />
          )}
        </button>

        {folders.map((folder) => {
          const isSelected = draftFolderId === folder.id;
          return (
            <button
              key={folder.id}
              type="button"
              aria-pressed={isSelected}
              onClick={() => setDraftFolderId(folder.id)}
              className={cn(
                'flex min-h-12 w-full items-center gap-3 rounded-card border px-3.5 py-2.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus',
                isSelected
                  ? 'border-action-primary bg-action-primary-soft text-text-primary'
                  : 'border-border-default bg-surface-card text-text-primary hover:border-border-strong',
              )}
            >
              <span
                className={cn(
                  'inline-flex size-9 shrink-0 items-center justify-center rounded-input border bg-surface-elevated',
                  isSelected
                    ? 'border-action-primary-border text-action-primary'
                    : 'border-border-default text-text-secondary',
                )}
                aria-hidden="true"
              >
                <Folder className="size-[18px]" strokeWidth={1.8} />
              </span>
              <span className="min-w-0 flex-1 truncate text-body-medium">
                {folder.name}
              </span>
              {typeof folder.count === 'number' && (
                <span className="shrink-0 text-caption text-text-muted">
                  {folder.count}
                </span>
              )}
              {isSelected && (
                <Check
                  className="size-[18px] shrink-0 text-action-primary"
                  strokeWidth={2.2}
                  aria-hidden="true"
                />
              )}
            </button>
          );
        })}
      </div>
    </BottomSheet>
  );
}
