import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { FormField } from '@/components/FormField/FormField';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import {
  getGuestInterestResponses,
  replaceGuestInterests,
} from '@/guest/guestSandboxHelpers';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  addInterestThunk,
  deleteInterestThunk,
  loadInterestsThunk,
  setInterests,
} from '@/store/interestsSlice';
import { selectIsGuestMode } from '@/store/selectors';
import { showToast } from '@/store/uiSlice';

interface DraftInterest {
  key: string;
  id: number | null;
  text: string;
}

export function EditInterestsPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsGuestMode);

  const [draft, setDraft] = useState<DraftInterest[]>([]);
  const [initialSnapshot, setInitialSnapshot] = useState<DraftInterest[]>([]);

  const [inputText, setInputText] = useState('');
  const [inputError, setInputError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [exitDialogOpen, setExitDialogOpen] = useState(false);

  const reqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (isGuest) {
      const items = getGuestInterestResponses();
      dispatch(setInterests(items));
      const mapped = items.map((item) => ({
        key: `existing-${item.id}`,
        id: item.id,
        text: item.text,
      }));
      setInitialSnapshot(mapped);
      setDraft(mapped);
      return;
    }

    const promise = dispatch(loadInterestsThunk());
    reqRef.current = promise;
    void promise.then((action) => {
      if (loadInterestsThunk.fulfilled.match(action)) {
        const mapped = action.payload.map((item) => ({
          key: `existing-${item.id}`,
          id: item.id,
          text: item.text,
        }));
        setInitialSnapshot(mapped);
        setDraft(mapped);
      }
    });
    return () => {
      promise.abort();
      if (reqRef.current === promise) {
        reqRef.current = null;
      }
    };
  }, [dispatch, isGuest]);

  const isDirty = useMemo(() => {
    if (draft.length !== initialSnapshot.length) {
      return true;
    }
    for (let i = 0; i < draft.length; i++) {
      if (draft[i].text.toLowerCase() !== initialSnapshot[i].text.toLowerCase()) {
        return true;
      }
    }
    return false;
  }, [draft, initialSnapshot]);

  const handleAdd = (event?: FormEvent<HTMLFormElement>) => {
    event?.preventDefault();
    const trimmed = inputText.trim();
    if (!trimmed) {
      setInputError('Введите тему');
      return;
    }
    const lower = trimmed.toLowerCase();
    if (draft.some((item) => item.text.toLowerCase() === lower)) {
      setInputError('Эта тема уже есть в вашем списке');
      return;
    }
    setInputError(null);
    setDraft((prev) => [
      ...prev,
      {
        key: `new-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        id: null,
        text: trimmed,
      },
    ]);
    setInputText('');
  };

  const handleRemove = (key: string) => {
    setDraft((prev) => prev.filter((item) => item.key !== key));
  };

  const handleBack = () => {
    if (isDirty) {
      setExitDialogOpen(true);
      return;
    }
    navigate('/interests');
  };

  const handleSave = async () => {
    if (isGuest) {
      const saved = replaceGuestInterests(draft.map((item) => item.text));
      dispatch(setInterests(saved));
      setExitDialogOpen(false);
      dispatch(
        showToast({
          message: 'Интересы обновлены — лента и дайджесты перестроены',
          tone: 'success',
        }),
      );
      navigate('/interests', { replace: true });
      return;
    }

    setSaving(true);
    setInputError(null);
    try {
      let nextInitialSnapshot = [...initialSnapshot];
      let nextDraft = [...draft];

      const keptExistingIds = new Set(
        nextDraft.map((item) => item.id).filter((id): id is number => id !== null),
      );
      const removedIds = nextInitialSnapshot
        .map((item) => item.id)
        .filter((id): id is number => id !== null && !keptExistingIds.has(id));

      const addedItems = nextDraft.filter((item) => item.id === null);

      for (const removeId of removedIds) {
        const result = await dispatch(deleteInterestThunk(removeId));
        if (deleteInterestThunk.rejected.match(result)) {
          setInitialSnapshot(nextInitialSnapshot);
          setDraft(nextDraft);
          if (!result.meta.aborted) {
            dispatch(
              showToast({
                message: result.payload ?? 'Не удалось удалить интерес',
                tone: 'error',
              }),
            );
          }
          setExitDialogOpen(false);
          return;
        }
        nextInitialSnapshot = nextInitialSnapshot.filter(
          (item) => item.id !== removeId,
        );
      }

      for (const item of addedItems) {
        const result = await dispatch(addInterestThunk(item.text));
        if (addInterestThunk.rejected.match(result)) {
          setInitialSnapshot(nextInitialSnapshot);
          setDraft(nextDraft);
          if (!result.meta.aborted) {
            if (result.payload?.status === 409) {
              setInputError('Эта тема уже есть в вашем списке');
            } else {
              dispatch(
                showToast({
                  message:
                    result.payload?.message ?? 'Не удалось сохранить интерес',
                  tone: 'error',
                }),
              );
            }
          }
          setExitDialogOpen(false);
          return;
        }
        const created: DraftInterest = {
          key: `existing-${result.payload.id}`,
          id: result.payload.id,
          text: result.payload.text,
        };
        nextDraft = nextDraft.map((entry) =>
          entry.key === item.key ? created : entry,
        );
        nextInitialSnapshot = [...nextInitialSnapshot, created];
      }

      setInitialSnapshot(nextInitialSnapshot);
      setDraft(nextDraft);
      setExitDialogOpen(false);
      dispatch(
        showToast({
          message: 'Интересы обновлены — лента и дайджесты перестроены',
          tone: 'success',
        }),
      );
      navigate('/interests', { replace: true });
    } finally {
      setSaving(false);
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Редактирование интересов"
        onBack={handleBack}
        rightSlot={
          <Button
            type="button"
            disabled={saving}
            className="h-11 min-h-11 shrink-0 rounded-input bg-action-primary px-3.5 text-ui-medium text-text-on-action hover:bg-action-primary-pressed"
            onClick={() => {
              void handleSave();
            }}
          >
            {saving ? 'Сохраняем…' : 'Сохранить'}
          </Button>
        }
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <form onSubmit={handleAdd} className="flex items-start gap-2" noValidate>
          <div className="min-w-0 flex-1">
            <FormField
              label="Новая тема"
              value={inputText}
              onChange={(event) => {
                setInputText(event.target.value);
                if (inputError) setInputError(null);
              }}
              placeholder="Например, Rust или дизайн-системы"
              maxLength={120}
              error={inputError}
            />
          </div>
          <Button
            type="submit"
            variant="outline"
            size="icon"
            aria-label="Добавить интерес"
            className="mt-[26px] size-12 shrink-0 rounded-input border-border-default bg-surface-elevated text-action-primary shadow-none hover:bg-action-primary-soft"
          >
            <Plus className="size-5" strokeWidth={2} />
          </Button>
        </form>

        <section className="flex flex-col gap-2" aria-label="Список интересов">
          <h2 className="m-0 text-body-semibold text-text-primary">
            Темы ({draft.length})
          </h2>

          {draft.length === 0 ? (
            <p className="m-0 rounded-card border border-border-default bg-surface-card p-4 text-ui text-text-secondary">
              Пока нет тем. Добавьте фразу выше и нажмите «Сохранить».
            </p>
          ) : (
            <ul className="m-0 flex list-none flex-col gap-2 p-0">
              {draft.map((item) => (
                <li
                  key={item.key}
                  className="flex min-h-14 items-center gap-2 rounded-card border border-border-default bg-surface-card py-1.5 pr-2 pl-4"
                >
                  <span className="min-w-0 flex-1 break-words text-body-medium text-text-primary">
                    {item.text}
                  </span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="size-11 shrink-0 rounded-input text-text-muted hover:bg-surface-danger hover:text-status-danger"
                    aria-label={`Удалить интерес ${item.text}`}
                    onClick={() => handleRemove(item.key)}
                  >
                    <Trash2 className="size-[18px]" strokeWidth={1.8} />
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </main>

      <ConfirmDialog
        open={exitDialogOpen}
        title="Выход без сохранения"
        description="В списке интересов есть несохранённые изменения. Сохранить их перед выходом?"
        confirmLabel="Сохранить"
        cancelLabel="Не сохранять"
        loading={saving}
        onConfirm={() => {
          void handleSave();
        }}
        onCancel={() => {
          setExitDialogOpen(false);
          navigate('/interests');
        }}
        onDismiss={() => setExitDialogOpen(false)}
      />
    </MobileShell>
  );
}
