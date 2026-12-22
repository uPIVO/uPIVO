import { useEffect, useRef, useState } from 'react';
import { Check, Folder, FolderPlus, Trash2 } from 'lucide-react';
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
  submitLabel?: string;
  saving?: boolean;
  removing?: boolean;
  loadingSelection?: boolean;
  onRemove?: () => void;
  removeLabel?: string;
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
  submitLabel = 'Сохранить',
  saving = false,
  removing = false,
  loadingSelection = false,
  onRemove,
  removeLabel = 'Убрать из избранного',
  onCreateFolder,
}: FolderPickerSheetProps) {
  const [draftFolderId, setDraftFolderId] = useState<number | null>(
    selectedFolderId,
  );
  const hasUserPickedRef = useRef(false);
  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      hasUserPickedRef.current = false;
      return;
    }

    if (!wasOpenRef.current) {
      wasOpenRef.current = true;
      hasUserPickedRef.current = false;
      setDraftFolderId(selectedFolderId);
      return;
    }

    if (!hasUserPickedRef.current) {
      setDraftFolderId(selectedFolderId);
    }
  }, [open, selectedFolderId]);

  const isBusy = saving || removing;

  const handlePickFolder = (folderId: number | null) => {
    hasUserPickedRef.current = true;
    setDraftFolderId(folderId);
  };

  const handleSave = () => {
    onSelect(draftFolderId);
  };

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={title}
      subtitle={subtitle}
      dismissible={!isBusy}
      footer={
        <div className="flex flex-col gap-2">
          <Button
            type="button"
            disabled={isBusy || loadingSelection}
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            onClick={handleSave}
          >
            {saving ? 'Сохраняем…' : submitLabel}
          </Button>
          {onCreateFolder && (
            <Button
              type="button"
              variant="outline"
              disabled={isBusy}
              className="h-11 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-medium text-text-primary shadow-none hover:bg-surface-subtle"
              onClick={onCreateFolder}
            >
              <FolderPlus className="size-[18px]" strokeWidth={1.8} />
              <span>Создать папку</span>
            </Button>
          )}
          {onRemove && (
            <Button
              type="button"
              variant="outline"
              disabled={isBusy || loadingSelection}
              className="h-11 min-h-11 w-full rounded-button border-border-danger bg-surface-elevated text-body-medium text-status-danger shadow-none hover:bg-surface-danger"
              onClick={onRemove}
            >
              <Trash2
                className="size-[18px]"
                strokeWidth={1.8}
                aria-hidden="true"
              />
              <span>{removing ? 'Убираем…' : removeLabel}</span>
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
        {loadingSelection && (
          <p className="m-0 text-caption text-text-muted" role="status">
            Уточняем текущую папку…
          </p>
        )}
        <button
          type="button"
          disabled={isBusy}
          aria-pressed={draftFolderId === null}
          onClick={() => handlePickFolder(null)}
          className={cn(
            'flex min-h-12 w-full items-center gap-3 rounded-card border px-3.5 py-2.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus disabled:opacity-60',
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
              disabled={isBusy}
              aria-pressed={isSelected}
              onClick={() => handlePickFolder(folder.id)}
              className={cn(
                'flex min-h-12 w-full items-center gap-3 rounded-card border px-3.5 py-2.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus disabled:opacity-60',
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
