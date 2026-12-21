import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Check, Link2, Trash2 } from 'lucide-react';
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
  loadGuestState,
  nextGuestNegativeId,
  updateGuestState,
  type GuestSource,
} from '@/guest/guestStorage';
import { useAppDispatch, useAppSelector } from '@/store';
import { selectAuthSession, selectSourcesItems } from '@/store/selectors';
import {
  addSourceThunk,
  deleteSourceThunk,
  loadSourcesThunk,
} from '@/store/sourcesSlice';
import type { SourceType } from '@/types/api';
import { parseLocalSourceUrl } from '@/utils/sourceUrl';

interface DisplaySourceItem {
  id: number;
  name: string;
  url: string;
  type: SourceType;
}

export function OnboardingSourcesPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const session = useAppSelector(selectAuthSession);
  const authSources = useAppSelector(selectSourcesItems);
  const isGuest = !session;

  const [guestSources, setGuestSources] = useState<GuestSource[]>(() =>
    isGuest ? loadGuestState().sources : [],
  );
  const [urlInput, setUrlInput] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const previewAbortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      previewAbortRef.current?.abort();
      previewAbortRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (isGuest) {
      return;
    }
    const promise = dispatch(loadSourcesThunk());
    return () => {
      promise.abort();
    };
  }, [dispatch, isGuest]);

  const items: DisplaySourceItem[] = isGuest
    ? guestSources.map((source) => ({
        id: source.id,
        name: source.name,
        url: source.url,
        type: source.type,
      }))
    : authSources.map((source) => ({
        id: source.source_id,
        name: source.name,
        url: source.canonical_url,
        type: source.type,
      }));

  const handleAdd = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    if (isGuest) {
      const parsed = parseLocalSourceUrl(urlInput);
      if (!parsed.ok) {
        setError(parsed.error);
        return;
      }

      const duplicate = guestSources.some(
        (source) =>
          source.url.toLowerCase() === parsed.value.canonicalUrl.toLowerCase(),
      );
      if (duplicate) {
        setError('Этот источник уже добавлен');
        return;
      }

      const nextState = updateGuestState((current) => {
        const nextSource: GuestSource = {
          id: nextGuestNegativeId(current.sources),
          type: parsed.value.platform,
          url: parsed.value.canonicalUrl,
          name: parsed.value.name,
          enabled: true,
          status: 'active',
          createdAt: new Date().toISOString(),
        };
        return {
          ...current,
          sources: [nextSource, ...current.sources],
        };
      });
      setGuestSources(nextState.sources);
      setUrlInput('');
      return;
    }

    const trimmed = urlInput.trim();
    if (!trimmed) {
      setError('Введите ссылку на источник');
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
      } else if (!result.meta.aborted) {
        setError(result.payload ?? 'Не удалось добавить источник');
      }
    } catch (err: unknown) {
      if (isAbortError(err) || !mountedRef.current || controller.signal.aborted) {
        return;
      }
      if (err instanceof ApiError) {
        setError(
          err.status === 422
            ? 'Поддерживаются ссылки Telegram, Habr, Reddit и YouTube'
            : err.detail,
        );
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

  const handleRemove = async (itemId: number) => {
    setError(null);
    if (isGuest) {
      const nextState = updateGuestState((current) => ({
        ...current,
        sources: current.sources.filter((source) => source.id !== itemId),
      }));
      setGuestSources(nextState.sources);
      return;
    }

    const result = await dispatch(deleteSourceThunk(itemId));
    if (deleteSourceThunk.rejected.match(result) && !result.meta.aborted) {
      setError(result.payload ?? 'Не удалось удалить источник');
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Источники"
        onBack={() => navigate(isGuest ? '/' : '/register')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <div className="flex flex-col gap-2">
          <span className="text-caption-medium text-text-secondary">
            {isGuest ? 'Шаг 1 из 2' : 'Шаг 2 из 3'}
          </span>
          <div className="flex items-center gap-1.5" aria-hidden="true">
            {isGuest ? (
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
            type="url"
            inputMode="url"
            leftElement={<Link2 className="size-4" strokeWidth={1.8} aria-hidden="true" />}
            placeholder="t.me/channel или habr.com/..."
            value={urlInput}
            error={error}
            disabled={submitting}
            onChange={(event) => {
              setUrlInput(event.target.value);
              if (error) setError(null);
            }}
          />
          <Button
            type="submit"
            disabled={submitting}
            className="h-12 min-h-11 w-full rounded-button border-0 bg-surface-subtle px-4 text-body-semibold text-text-primary shadow-none hover:bg-surface-muted"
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
                    <SourceBadge
                      sourceType={item.type}
                      sourceName={item.name}
                      className="w-fit"
                    />
                    <span className="truncate text-caption text-text-muted">
                      {item.url}
                    </span>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => {
                      void handleRemove(item.id);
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
          <Button
            type="button"
            disabled={items.length === 0 || submitting}
            aria-disabled={items.length === 0 || submitting}
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed disabled:opacity-50"
            onClick={() => navigate('/onboarding/interests')}
          >
            Продолжить
          </Button>
        </div>
      </main>
    </MobileShell>
  );
}
