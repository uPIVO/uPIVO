import { useEffect, useRef, useState, type FormEvent } from 'react';
import { AlertCircle, Check, Link2, Trash2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { ApiError, isAbortError } from '@/api/client';
import { previewSource } from '@/api/sourcesApi';
import { FormField } from '@/components/FormField/FormField';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { SourceBadge } from '@/components/SourceBadge/SourceBadge';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import {
  addGuestSourceLink,
  findGuestSourceDuplicate,
  updateGuestSourceLink,
} from '@/guest/guestSandboxHelpers';
import {
  loadGuestState,
  updateGuestState,
  type GuestSource,
} from '@/guest/guestStorage';
import { useAppDispatch, useAppSelector } from '@/store';
import { enterDemoMode, exitDemoMode } from '@/store/authSlice';
import {
  addDraftSource,
  removeDraftSource,
} from '@/store/onboardingDraftSlice';
import {
  selectAuthMode,
  selectAuthSession,
  selectIsDeferredRegistrationActive,
  selectOnboardingDraftSources,
  selectSourcesItems,
} from '@/store/selectors';
import {
  addSourceThunk,
  deleteSourceThunk,
  loadSourcesThunk,
  updateSourceThunk,
} from '@/store/sourcesSlice';
import {
  SOURCE_CONFLICT_CODES,
  type SourceType,
} from '@/types/api';
import {
  parseLocalSourceUrl,
  SOURCE_ERROR_MESSAGES,
} from '@/utils/sourceUrl';

interface DisplaySourceItem {
  id: number;
  name: string;
  url: string;
  type: SourceType;
  enabled: boolean;
}

export function OnboardingSourcesPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const session = useAppSelector(selectAuthSession);
  const authMode = useAppSelector(selectAuthMode);
  const authSources = useAppSelector(selectSourcesItems);
  const isDeferredRegistration = useAppSelector(
    selectIsDeferredRegistrationActive,
  );
  const draftSources = useAppSelector(selectOnboardingDraftSources);
  const isGuestOnboarding = !session && !isDeferredRegistration;

  const [guestSources, setGuestSources] = useState<GuestSource[]>(() =>
    isGuestOnboarding ? loadGuestState().sources : [],
  );
  const [urlInput, setUrlInput] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [continueError, setContinueError] = useState<string | null>(null);
  const [disabledDuplicateId, setDisabledDuplicateId] = useState<number | null>(
    null,
  );
  const [enablingDuplicate, setEnablingDuplicate] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const previewAbortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);
  const clearedDemoOnMountRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      previewAbortRef.current?.abort();
      previewAbortRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (clearedDemoOnMountRef.current) {
      return;
    }
    clearedDemoOnMountRef.current = true;
    if (authMode === 'demo') {
      dispatch(exitDemoMode());
      setGuestSources([]);
    }
  }, [authMode, dispatch]);

  useEffect(() => {
    if (!session) {
      return;
    }
    const promise = dispatch(loadSourcesThunk());
    return () => {
      promise.abort();
    };
  }, [dispatch, session]);

  const items: DisplaySourceItem[] = isDeferredRegistration
    ? draftSources.map((source, index) => ({
        id: -(index + 1),
        name: source.name,
        url: source.url,
        type: source.type,
        enabled: true,
      }))
    : isGuestOnboarding
      ? guestSources.map((source) => ({
          id: source.id,
          name: source.name,
          url: source.url,
          type: source.type,
          enabled: source.enabled,
        }))
      : authSources.map((source) => ({
          id: source.source_id,
          name: source.name,
          url: source.canonical_url,
          type: source.type,
          enabled: source.enabled,
        }));

  const handleAdd = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setDisabledDuplicateId(null);

    const trimmed = urlInput.trim();
    if (!trimmed) {
      setError(SOURCE_ERROR_MESSAGES.EMPTY);
      return;
    }

    const parsed = parseLocalSourceUrl(trimmed);
    if (!parsed.ok) {
      setError(parsed.error);
      return;
    }

    previewAbortRef.current?.abort();
    const controller = new AbortController();
    previewAbortRef.current = controller;

    setSubmitting(true);
    try {
      const preview = await previewSource({ url: trimmed }, controller.signal);
      if (!mountedRef.current || controller.signal.aborted) {
        return;
      }

      if (isDeferredRegistration) {
        const canonicalKey = preview.canonical_url.trim().toLowerCase();
        const duplicate = draftSources.some(
          (source) => source.url.trim().toLowerCase() === canonicalKey,
        );
        if (duplicate) {
          setError('Вы уже подписаны на этот источник');
          return;
        }
        dispatch(
          addDraftSource({
            type: preview.platform,
            url: preview.canonical_url,
            name: preview.name,
          }),
        );
        setUrlInput('');
        setContinueError(null);
        return;
      }

      if (isGuestOnboarding) {
        const duplicate = findGuestSourceDuplicate(
          preview.platform,
          preview.canonical_url,
        );
        if (duplicate) {
          if (duplicate.enabled) {
            setError('Вы уже подписаны на этот источник');
          } else {
            setError(
              'Этот источник уже добавлен, но отключён. Включите его повторно.',
            );
            setDisabledDuplicateId(duplicate.source_id);
          }
          return;
        }

        addGuestSourceLink(
          preview.platform,
          preview.canonical_url,
          preview.name,
        );
        setGuestSources(loadGuestState().sources);
        setUrlInput('');
        setContinueError(null);
        return;
      }

      const result = await dispatch(
        addSourceThunk({
          type: preview.platform,
          url: preview.canonical_url,
          name: preview.name,
        }),
      );
      if (!mountedRef.current || controller.signal.aborted) {
        return;
      }
      if (addSourceThunk.fulfilled.match(result)) {
        setUrlInput('');
        setContinueError(null);
      } else if (!result.meta.aborted) {
        const payload = result.payload;
        setError(payload?.message ?? 'Не удалось добавить источник');
        if (
          payload?.status === 409 &&
          (payload.existingEnabled === false ||
            payload.code === SOURCE_CONFLICT_CODES.ALREADY_EXISTS_DISABLED) &&
          payload.existingSourceId !== undefined
        ) {
          setDisabledDuplicateId(payload.existingSourceId);
        }
      }
    } catch (err: unknown) {
      if (isAbortError(err) || !mountedRef.current || controller.signal.aborted) {
        return;
      }
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError('Не удалось проверить ссылку');
      }
    } finally {
      if (previewAbortRef.current === controller) {
        previewAbortRef.current = null;
      }
      if (mountedRef.current && !controller.signal.aborted) {
        setSubmitting(false);
      }
    }
  };

  const handleEnableDuplicate = async () => {
    if (disabledDuplicateId === null) {
      return;
    }

    if (isGuestOnboarding) {
      const updated = updateGuestSourceLink(disabledDuplicateId, {
        enabled: true,
      });
      if (updated) {
        setGuestSources(loadGuestState().sources);
      }
      setError(null);
      setContinueError(null);
      setDisabledDuplicateId(null);
      setUrlInput('');
      return;
    }

    setEnablingDuplicate(true);
    try {
      const result = await dispatch(
        updateSourceThunk({
          sourceId: disabledDuplicateId,
          payload: { enabled: true },
        }),
      );
      if (updateSourceThunk.fulfilled.match(result)) {
        setError(null);
        setDisabledDuplicateId(null);
        setUrlInput('');
      } else if (!result.meta.aborted) {
        setError(result.payload?.message ?? 'Не удалось включить источник');
        setDisabledDuplicateId(null);
      }
    } finally {
      if (mountedRef.current) {
        setEnablingDuplicate(false);
      }
    }
  };

  const handleRemove = async (item: DisplaySourceItem) => {
    setError(null);
    setDisabledDuplicateId(null);
    if (isDeferredRegistration) {
      dispatch(removeDraftSource(item.url));
      return;
    }
    if (isGuestOnboarding) {
      const nextState = updateGuestState((current) => ({
        ...current,
        sources: current.sources.filter((source) => source.id !== item.id),
      }));
      setGuestSources(nextState.sources);
      return;
    }

    const result = await dispatch(deleteSourceThunk(item.id));
    if (deleteSourceThunk.rejected.match(result) && !result.meta.aborted) {
      setError(result.payload ?? 'Не удалось удалить источник');
    }
  };

  const handleContinue = () => {
    if (submitting) {
      return;
    }
    if (items.length === 0) {
      setContinueError('Добавьте хотя бы один источник, чтобы продолжить');
      document.getElementById('onboarding-source-url')?.focus();
      return;
    }
    setContinueError(null);
    navigate('/onboarding/interests');
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Источники"
        onBack={() => navigate(isGuestOnboarding ? '/' : '/register')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <div className="flex flex-col gap-2">
          <span className="text-caption-medium text-text-secondary">
            {isGuestOnboarding ? 'Шаг 1 из 2' : 'Шаг 2 из 3'}
          </span>
          <div className="flex items-center gap-1.5" aria-hidden="true">
            {isGuestOnboarding ? (
              <>
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-surface-muted" />
              </>
            ) : (
              <>
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-surface-muted" />
              </>
            )}
          </div>
        </div>

        <InfoBanner
          tone="success"
          className="items-center py-2.5"
          icon={<Check className="size-[18px]" strokeWidth={2} />}
          description="Добавьте первые каналы и блоги"
        />

        <form className="flex flex-col gap-2.5" onSubmit={handleAdd} noValidate>
          <FormField
            id="onboarding-source-url"
            label="Ссылка на источник"
            type="text"
            inputMode="url"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            leftElement={<Link2 className="size-4" strokeWidth={1.8} aria-hidden="true" />}
            placeholder="@channel, t.me/..., habr.com/..., r/..., youtube.com/@..."
            hint="Telegram (@channel или t.me/...), Habr, Reddit (r/name) и YouTube (@handle или /channel/UC...)"
            value={urlInput}
            error={error}
            disabled={submitting || enablingDuplicate}
            onChange={(event) => {
              setUrlInput(event.target.value);
              if (error) setError(null);
              if (disabledDuplicateId !== null) setDisabledDuplicateId(null);
            }}
          />
          {disabledDuplicateId !== null && (
            <Button
              type="button"
              variant="outline"
              disabled={enablingDuplicate}
              onClick={() => {
                void handleEnableDuplicate();
              }}
              className="h-11 min-h-11 w-full rounded-button border-border-default bg-surface-elevated px-4 text-body-medium text-text-primary shadow-none hover:bg-surface-subtle"
            >
              {enablingDuplicate ? 'Включаем…' : 'Включить источник'}
            </Button>
          )}
          <Button
            type="submit"
            variant="secondaryAccent"
            disabled={submitting || enablingDuplicate}
            className="h-12 min-h-11 w-full rounded-button px-4 text-body-semibold"
          >
            {submitting ? 'Проверяем…' : 'Добавить источник'}
          </Button>
        </form>

        <section className="flex flex-col gap-2" aria-label="Добавленные источники">
          <div className="flex items-center justify-between">
            <h2 className="m-0 text-body-semibold text-text-primary">
              Добавленные источники
            </h2>
            <span className="text-caption text-text-muted tabular-nums">
              {items.length}
            </span>
          </div>

          {items.length === 0 ? (
            <p className="m-0 rounded-card border border-border-default bg-surface-card p-4 text-ui text-text-secondary">
              Пока ничего не добавлено. Добавьте хотя бы один источник, чтобы
              продолжить настройку ленты.
            </p>
          ) : (
            <ul className="m-0 flex list-none flex-col gap-2 p-0">
              {items.map((item) => (
                <li
                  key={item.id}
                  className="flex items-center justify-between gap-2 rounded-card border border-border-default bg-surface-card px-3.5 py-2.5"
                >
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <SourceBadge
                        sourceType={item.type}
                        sourceName={item.name}
                        className="w-fit"
                      />
                      {!item.enabled && (
                        <span className="text-caption text-text-muted">
                          Отключён
                        </span>
                      )}
                    </div>
                    <span className="truncate text-caption text-text-muted">
                      {item.url}
                    </span>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => {
                      void handleRemove(item);
                    }}
                    aria-label={`Удалить источник ${item.name}`}
                    className="size-11 shrink-0 rounded-input text-text-secondary hover:bg-surface-danger hover:text-status-danger"
                  >
                    <Trash2 className="size-4" strokeWidth={1.8} />
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="mt-auto flex flex-col gap-2 pt-2 pb-1">
          {continueError && items.length === 0 && (
            <span
              role="alert"
              className="inline-flex items-center gap-1.5 text-caption-medium text-status-danger"
            >
              <AlertCircle
                className="size-3.5 shrink-0"
                strokeWidth={2}
                aria-hidden="true"
              />
              <span>{continueError}</span>
            </span>
          )}
          <Button
            type="button"
            variant="primary"
            disabled={submitting}
            aria-disabled={items.length === 0 || submitting}
            className="h-[52px] min-h-11 w-full rounded-button px-6 text-body-semibold disabled:opacity-50"
            onClick={handleContinue}
          >
            Продолжить
          </Button>
          {isGuestOnboarding && (
            <Button
              type="button"
              variant="neutral"
              className="h-12 min-h-11 w-full rounded-button px-6 text-body-semibold"
              onClick={() => {
                dispatch(enterDemoMode());
                navigate('/feed', { replace: true });
              }}
            >
              Открыть демо без настройки
            </Button>
          )}
        </div>
      </main>
    </MobileShell>
  );
}
