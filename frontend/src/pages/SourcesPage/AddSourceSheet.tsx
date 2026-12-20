import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Loader2 } from 'lucide-react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { FormField } from '@/components/FormField/FormField';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { PlatformPicker } from '@/components/PlatformPicker/PlatformPicker';
import { Button } from '@/components/ui/button';
import { ApiError, isAbortError } from '@/api/client';
import { previewSource } from '@/api/sourcesApi';
import {
  addGuestSourceLink,
  updateGuestSourceLink,
} from '@/guest/guestSandboxHelpers';
import { useAppDispatch } from '@/store';
import {
  addSourceThunk,
  updateSourceThunk,
} from '@/store/sourcesSlice';
import type { SourceLinkResponse, SupportedPlatform } from '@/types/api';
import { parseLocalSourceUrl } from '@/utils/sourceUrl';

export interface AddSourceSheetProps {
  open: boolean;
  onClose: () => void;
  isGuest: boolean;
  mode?: 'add' | 'replace';
  sourceIdToReplace?: number;
  initialUrl?: string;
  initialName?: string;
  onSuccess?: (source: SourceLinkResponse) => void;
}

type SheetStep = 'input' | 'checking' | 'preview';

export function AddSourceSheet({
  open,
  onClose,
  isGuest,
  mode = 'add',
  sourceIdToReplace,
  initialUrl = '',
  initialName = '',
  onSuccess,
}: AddSourceSheetProps) {
  const dispatch = useAppDispatch();

  const [step, setStep] = useState<SheetStep>('input');
  const [url, setUrl] = useState(initialUrl);
  const [urlError, setUrlError] = useState<string | null>(null);
  const [platform, setPlatform] = useState<SupportedPlatform>('telegram');
  const [canonicalUrl, setCanonicalUrl] = useState('');
  const [displayName, setDisplayName] = useState(initialName);
  const [nameError, setNameError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const previewAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (open) {
      setStep('input');
      setUrl(initialUrl);
      setUrlError(null);
      setCanonicalUrl('');
      setDisplayName(initialName);
      setNameError(null);
      setFormError(null);
      setSaving(false);
    } else {
      previewAbortRef.current?.abort();
      previewAbortRef.current = null;
    }
  }, [open, initialUrl, initialName]);

  useEffect(() => {
    return () => {
      previewAbortRef.current?.abort();
      previewAbortRef.current = null;
    };
  }, []);

  const handleCheckUrl = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = url.trim();
    if (!trimmed) {
      setUrlError('Введите ссылку на источник');
      return;
    }
    setUrlError(null);

    if (isGuest) {
      const parsed = parseLocalSourceUrl(trimmed);
      if (!parsed.ok) {
        setUrlError(parsed.error);
        return;
      }
      setPlatform(parsed.value.platform);
      setCanonicalUrl(parsed.value.canonicalUrl);
      setDisplayName(
        mode === 'replace' && initialName.trim()
          ? initialName.trim()
          : parsed.value.name,
      );
      setStep('preview');
      return;
    }

    previewAbortRef.current?.abort();
    const controller = new AbortController();
    previewAbortRef.current = controller;
    setStep('checking');

    try {
      const preview = await previewSource({ url: trimmed }, controller.signal);
      setPlatform(preview.platform);
      setCanonicalUrl(preview.canonical_url);
      setDisplayName(
        mode === 'replace' && initialName.trim()
          ? initialName.trim()
          : preview.name,
      );
      setStep('preview');
    } catch (err: unknown) {
      if (isAbortError(err)) {
        return;
      }
      setUrlError(
        err instanceof ApiError
          ? err.detail
          : 'Не удалось проверить ссылку. Попробуйте снова.',
      );
      setStep('input');
    } finally {
      if (previewAbortRef.current === controller) {
        previewAbortRef.current = null;
      }
    }
  };

  const isUrlRelatedError = (message: string): boolean =>
    /url|ссылк|уже существует|уже добавлен|already exists|не поддержива/i.test(
      message,
    );

  const handleConfirmSave = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedName = displayName.trim();
    if (!trimmedName) {
      setNameError('Укажите название источника');
      return;
    }
    setNameError(null);
    setFormError(null);

    if (isGuest) {
      if (mode === 'replace' && sourceIdToReplace !== undefined) {
        const updated = updateGuestSourceLink(sourceIdToReplace, {
          url: canonicalUrl,
          name: trimmedName,
        });
        if (updated) {
          onSuccess?.(updated);
        }
      } else {
        const created = addGuestSourceLink(platform, canonicalUrl, trimmedName);
        onSuccess?.(created);
      }
      onClose();
      return;
    }

    setSaving(true);
    try {
      if (mode === 'replace' && sourceIdToReplace !== undefined) {
        const result = await dispatch(
          updateSourceThunk({
            sourceId: sourceIdToReplace,
            payload: { url: canonicalUrl, name: trimmedName },
          }),
        );
        if (updateSourceThunk.fulfilled.match(result)) {
          onSuccess?.(result.payload);
          onClose();
        } else if (!result.meta.aborted) {
          const message = result.payload ?? 'Не удалось обновить источник';
          if (isUrlRelatedError(message)) {
            setUrlError(message);
            setStep('input');
          } else {
            setFormError(message);
          }
        }
        return;
      }

      const result = await dispatch(
        addSourceThunk({
          type: platform,
          url: canonicalUrl,
          name: trimmedName,
        }),
      );
      if (addSourceThunk.fulfilled.match(result)) {
        onSuccess?.(result.payload);
        onClose();
      } else if (!result.meta.aborted) {
        const message = result.payload ?? 'Не удалось добавить источник';
        if (isUrlRelatedError(message)) {
          setUrlError(message);
          setStep('input');
        } else {
          setFormError(message);
        }
      }
    } finally {
      setSaving(false);
    }
  };

  const title =
    step === 'preview'
      ? 'Превью источника'
      : mode === 'replace'
        ? 'Заменить ссылку'
        : 'Добавление источника';

  const subtitle =
    step === 'preview'
      ? 'Платформа определена автоматически'
      : 'Поддерживаются Telegram, Habr, Reddit и YouTube';

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={title}
      subtitle={subtitle}
      footer={
        step === 'input' ? (
          <Button
            type="submit"
            form="source-url-form"
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
          >
            Проверить ссылку
          </Button>
        ) : step === 'preview' ? (
          <div className="flex flex-col gap-2">
            <Button
              type="submit"
              form="source-preview-form"
              disabled={saving}
              className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            >
              {saving
                ? 'Сохраняем…'
                : mode === 'replace'
                  ? 'Сохранить ссылку'
                  : 'Добавить источник'}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={saving}
              className="h-11 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-medium text-text-primary shadow-none hover:bg-surface-subtle"
              onClick={() => {
                setNameError(null);
                setFormError(null);
                setStep('input');
              }}
            >
              Изменить ссылку
            </Button>
          </div>
        ) : undefined
      }
    >
      {step === 'input' && (
        <form
          id="source-url-form"
          onSubmit={(event) => {
            void handleCheckUrl(event);
          }}
          className="flex flex-col gap-3"
          noValidate
        >
          <FormField
            label="Ссылка на канал или блог"
            type="url"
            inputMode="url"
            autoComplete="off"
            value={url}
            onChange={(event) => {
              setUrl(event.target.value);
              if (urlError) setUrlError(null);
            }}
            placeholder="https://t.me/channel"
            error={urlError}
            autoFocus
          />
        </form>
      )}

      {step === 'checking' && (
        <div
          className="flex flex-col items-center justify-center gap-3 py-8 text-center"
          role="status"
          aria-live="polite"
        >
          <Loader2
            className="size-6 animate-spin text-action-primary"
            aria-hidden="true"
          />
          <p className="m-0 text-body-medium text-text-primary">Проверяем…</p>
          <p className="m-0 text-caption text-text-muted">
            Определяем платформу и нормализуем адрес источника
          </p>
        </div>
      )}

      {step === 'preview' && (
        <form
          id="source-preview-form"
          onSubmit={(event) => {
            void handleConfirmSave(event);
          }}
          className="flex flex-col gap-4"
          noValidate
        >
          <div className="flex flex-col gap-2">
            <span className="text-body-medium text-text-primary">
              Платформа
            </span>
            <PlatformPicker
              value={platform}
              onChange={setPlatform}
              ariaLabel="Платформа источника"
            />
          </div>

          <div className="flex flex-col gap-1 rounded-card border border-border-default bg-surface-card px-3.5 py-2.5">
            <span className="text-caption text-text-muted">
              Нормализованная ссылка
            </span>
            <span className="break-all text-ui text-text-primary">
              {canonicalUrl}
            </span>
          </div>

          <FormField
            label="Название источника"
            value={displayName}
            onChange={(event) => {
              setDisplayName(event.target.value);
              if (nameError) setNameError(null);
            }}
            placeholder="Например, AI Newz"
            maxLength={255}
            error={nameError}
          />

          {formError && <InfoBanner tone="danger" description={formError} />}
        </form>
      )}
    </BottomSheet>
  );
}
