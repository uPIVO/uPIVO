import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { FormField } from '@/components/FormField/FormField';
import { Button } from '@/components/ui/button';

export interface CreateFolderPayload {
  name: string;
}

export interface CreateFolderSheetProps {
  open: boolean;
  mode: 'create' | 'rename';
  initialName?: string;
  saving?: boolean;
  error?: string | null;
  onClose: () => void;
  onSubmit: (payload: CreateFolderPayload) => void | Promise<void>;
}

export function CreateFolderSheet({
  open,
  mode,
  initialName = '',
  saving = false,
  error = null,
  onClose,
  onSubmit,
}: CreateFolderSheetProps) {
  const formId = useId();
  const [name, setName] = useState(initialName);
  const [nameError, setNameError] = useState<string | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (open) {
      setName(initialName);
      setNameError(null);
    } else {
      submittingRef.current = false;
    }
  }, [open, initialName]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saving || submittingRef.current) {
      return;
    }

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
    submittingRef.current = true;
    void (async () => {
      try {
        await onSubmit({ name: trimmedName });
      } catch {
        // Ошибку сохранения обрабатывает вызывающая сторона.
      } finally {
        submittingRef.current = false;
      }
    })();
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
      dismissible={!saving}
      footer={
        <Button
          type="submit"
          form={formId}
          disabled={saving}
          className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
        >
          {submitLabel}
        </Button>
      }
    >
      <form
        id={formId}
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
      </form>
    </BottomSheet>
  );
}
