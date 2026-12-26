import { useEffect, useRef, useState } from 'react';
import { Check, ChevronRight, Folder, FolderPlus, Trash2 } from 'lucide-react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import {
  CreateFolderSheet,
  type CreateFolderPayload,
} from './CreateFolderSheet';

export interface FolderPickerOption {
  id: number;
  name: string;
  count?: number;
}

export interface CreatedFolderResult {
  id: number;
  name: string;
}

export interface FolderPickerSheetProps {
  open: boolean;
  onClose: () => void;
  folders: FolderPickerOption[];
  selectedFolderId: number | null;
  onSelect: (
    folderId: number | null,
    folderName?: string,
  ) => void | Promise<void>;
  title?: string;
  subtitle?: string;
  submitLabel?: string;
  saving?: boolean;
  removing?: boolean;
  loadingSelection?: boolean;
  onRemove?: () => void;
  removeLabel?: string;
  onCreateFolder?: (
    payload: CreateFolderPayload,
  ) => Promise<CreatedFolderResult>;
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
  const [isCreatingFolder, setIsCreatingFolder] = useState(false);
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const hasUserPickedRef = useRef(false);
  const wasOpenRef = useRef(false);
  const creatingFolderRef = useRef(false);
  const createSessionRef = useRef(0);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      createSessionRef.current += 1;
      creatingFolderRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      hasUserPickedRef.current = false;
      createSessionRef.current += 1;
      creatingFolderRef.current = false;
      setIsCreatingFolder(false);
      setCreatingFolder(false);
      setCreateError(null);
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

  const isBusy = saving || removing || creatingFolder;

  const handlePickFolder = (folderId: number | null) => {
    hasUserPickedRef.current = true;
    setDraftFolderId(folderId);
  };

  const handleSave = () => {
    void onSelect(draftFolderId);
  };

  const handleOpenCreateSheet = () => {
    if (isBusy || loadingSelection) {
      return;
    }
    setCreateError(null);
    setIsCreatingFolder(true);
  };

  const handleCloseCreateSheet = () => {
    if (creatingFolderRef.current) {
      return;
    }
    createSessionRef.current += 1;
    setCreateError(null);
    setIsCreatingFolder(false);
  };

  const handleCreateFolderSubmit = async (payload: CreateFolderPayload) => {
    if (!onCreateFolder || creatingFolderRef.current) {
      return;
    }

    const requestSession = createSessionRef.current;
    creatingFolderRef.current = true;
    setCreatingFolder(true);
    setCreateError(null);
    try {
      const created = await onCreateFolder(payload);
      if (!isMountedRef.current || createSessionRef.current !== requestSession) {
        return;
      }
      hasUserPickedRef.current = true;
      setDraftFolderId(created.id);
      setIsCreatingFolder(false);
      creatingFolderRef.current = false;
      setCreatingFolder(false);
      try {
        await onSelect(created.id, created.name);
      } catch {
        // Ошибку сохранения обрабатывает вызывающая сторона; новая папка уже выбрана в пикере.
      }
    } catch (err: unknown) {
      if (!isMountedRef.current || createSessionRef.current !== requestSession) {
        return;
      }
      const message =
        err instanceof Error && err.message.trim()
          ? err.message
          : 'Не удалось создать папку';
      setCreateError(message);
    } finally {
      if (isMountedRef.current && createSessionRef.current === requestSession) {
        creatingFolderRef.current = false;
        setCreatingFolder(false);
      }
    }
  };

  return (
    <>
      <BottomSheet
        open={open && !isCreatingFolder}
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

          {onCreateFolder && (
            <button
              type="button"
              disabled={isBusy || loadingSelection}
              onClick={handleOpenCreateSheet}
              className="flex min-h-12 w-full items-center gap-3 rounded-card border border-dashed border-action-primary-border bg-surface-elevated px-3.5 py-2.5 text-left transition-colors hover:border-action-primary hover:bg-action-primary-soft/40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus disabled:opacity-60"
            >
              <span
                className="inline-flex size-9 shrink-0 items-center justify-center rounded-input border border-action-primary-border bg-action-primary-soft text-action-primary"
                aria-hidden="true"
              >
                <FolderPlus className="size-[18px]" strokeWidth={1.8} />
              </span>
              <span className="min-w-0 flex-1 truncate text-body-medium text-action-primary">
                Новая папка
              </span>
              <ChevronRight
                className="size-[18px] shrink-0 text-action-primary"
                strokeWidth={1.8}
                aria-hidden="true"
              />
            </button>
          )}
        </div>
      </BottomSheet>

      {onCreateFolder && (
        <CreateFolderSheet
          open={open && isCreatingFolder}
          mode="create"
          saving={creatingFolder}
          error={createError}
          onClose={handleCloseCreateSheet}
          onSubmit={handleCreateFolderSubmit}
        />
      )}
    </>
  );
}
