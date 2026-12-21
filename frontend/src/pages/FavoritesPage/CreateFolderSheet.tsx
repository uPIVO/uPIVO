import { useEffect, useState, type FormEvent } from 'react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { FormField } from '@/components/FormField/FormField';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';

export interface CreateFolderSheetProps {
  open: boolean;
  mode: 'create' | 'rename';
  initialName?: string;
  initialDescription?: string | null;
  saving?: boolean;
  error?: string | null;
  onClose: () => void;
  onSubmit: (payload: { name: string; description: string | null }) => void;
}

export function CreateFolderSheet({
  open,
  mode,
  initialName = '',
  initialDescription = '',
  saving = false,
  error = null,
  onClose,
  onSubmit,
}: CreateFolderSheetProps) {
  const [name, setName] = useState(initialName);
  const [description, setDescription] = useState(initialDescription ?? '');
  const [nameError, setNameError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initialName);
      setDescription(initialDescription ?? '');
      setNameError(null);
    }
  }, [open, initialName, initialDescription]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedName = name.trim();
    if (!trimmedName) {
      setNameError('Введите название папки');
      return;
    }
    if (trimmedName.length > 255) {
      setNameError('Название должно быть не длиннее 255 символов');
      return;
    }
    setNameError(null);
    onSubmit({
      name: trimmedName,
      description: description.trim() || null,
    });
  };

  const title = mode === 'rename' ? 'Переименовать папку' : 'Создание папки';
  const submitLabel =
    mode === 'rename'
      ? saving
        ? 'Сохраняем…'
        : 'Сохранить'
      : saving
        ? 'Создаём…'
        : 'Создать папку';

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={title}
      subtitle="Группируйте сохранённые статьи и дайджесты"
      footer={
        <Button
          type="submit"
          form="create-folder-form"
          disabled={saving}
          className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
        >
          {submitLabel}
        </Button>
      }
    >
      <form
        id="create-folder-form"
        onSubmit={handleSubmit}
        className="flex flex-col gap-4"
        noValidate
      >
        <FormField
          label="Название папки"
          value={name}
          onChange={(event) => {
            setName(event.target.value);
            if (nameError) setNameError(null);
          }}
          placeholder="Например, Почитать на выходных"
          maxLength={255}
          error={nameError ?? error}
          autoFocus
        />

        <div className="flex flex-col gap-1.5">
          <Label
            htmlFor="folder-description-input"
            className="text-body-medium text-text-primary"
          >
            Описание (необязательно)
          </Label>
          <textarea
            id="folder-description-input"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Короткая подсказка, что хранить в этой папке"
            rows={3}
            maxLength={500}
            className="w-full resize-none rounded-input border border-border-default bg-surface-elevated px-3.5 py-2.5 text-body text-text-primary outline-none placeholder:text-text-muted focus-visible:border-border-focus focus-visible:ring-2 focus-visible:ring-border-focus/20"
          />
        </div>
      </form>
    </BottomSheet>
  );
}
