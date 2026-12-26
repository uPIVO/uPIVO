import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Plus, X } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { FormField } from '@/components/FormField/FormField';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import {
  loadGuestState,
  nextGuestNegativeId,
  updateGuestState,
  type GuestInterest,
} from '@/guest/guestStorage';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  completeDeferredRegistrationThunk,
  completeGuestOnboardingThunk,
  enterDemoMode,
} from '@/store/authSlice';
import {
  addInterestThunk,
  deleteInterestThunk,
  loadInterestsThunk,
} from '@/store/interestsSlice';
import {
  addDraftInterest,
  removeDraftInterest,
} from '@/store/onboardingDraftSlice';
import { completeOnboardingThunk } from '@/store/onboardingSlice';
import {
  selectAuthSession,
  selectInterestsItems,
  selectIsDeferredRegistrationActive,
  selectOnboardingCompleting,
  selectOnboardingDraftEmail,
  selectOnboardingDraftInterests,
  selectOnboardingDraftPassword,
  selectOnboardingDraftSources,
} from '@/store/selectors';

interface BlockedNoticeState {
  status: number;
  message: string;
  retryAfterSeconds?: number;
}

interface DisplayInterestItem {
  id: number;
  text: string;
}

export function OnboardingInterestsPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const session = useAppSelector(selectAuthSession);
  const authInterests = useAppSelector(selectInterestsItems);
  const completing = useAppSelector(selectOnboardingCompleting);
  const isDeferredRegistration = useAppSelector(
    selectIsDeferredRegistrationActive,
  );
  const draftEmail = useAppSelector(selectOnboardingDraftEmail);
  const draftPassword = useAppSelector(selectOnboardingDraftPassword);
  const draftSources = useAppSelector(selectOnboardingDraftSources);
  const draftInterests = useAppSelector(selectOnboardingDraftInterests);
  const isGuestOnboarding = !session && !isDeferredRegistration;

  const [guestInterests, setGuestInterests] = useState<GuestInterest[]>(() =>
    isGuestOnboarding ? loadGuestState().interests : [],
  );
  const [inputValue, setInputValue] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [blockedNotice, setBlockedNotice] = useState<BlockedNoticeState | null>(
    null,
  );
  const [emailConflictError, setEmailConflictError] = useState<string | null>(
    null,
  );
  const [completionError, setCompletionError] = useState<string | null>(null);
  const finishingRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!session || finishingRef.current) {
      return;
    }
    const promise = dispatch(loadInterestsThunk());
    return () => {
      promise.abort();
    };
  }, [dispatch, session]);

  const items: DisplayInterestItem[] = isDeferredRegistration
    ? draftInterests.map((item) => ({ id: item.localId, text: item.text }))
    : isGuestOnboarding
      ? guestInterests
      : authInterests;

  const handleAdd = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    const trimmed = inputValue.trim();
    if (!trimmed) {
      setError('Введите тему или ключевую фразу');
      return;
    }

    const exists = items.some(
      (item) => item.text.trim().toLowerCase() === trimmed.toLowerCase(),
    );
    if (exists) {
      setError('Эта тема уже есть в вашем списке');
      return;
    }

    if (isDeferredRegistration) {
      dispatch(addDraftInterest(trimmed));
      setInputValue('');
      return;
    }

    if (isGuestOnboarding) {
      const nextState = updateGuestState((current) => {
        const nextItem: GuestInterest = {
          id: nextGuestNegativeId(current.interests),
          text: trimmed,
        };
        return {
          ...current,
          interests: [...current.interests, nextItem],
        };
      });
      setGuestInterests(nextState.interests);
      setInputValue('');
      return;
    }

    setSubmitting(true);
    try {
      const result = await dispatch(addInterestThunk(trimmed));
      if (addInterestThunk.fulfilled.match(result)) {
        setInputValue('');
      } else if (!result.meta.aborted) {
        setError(
          result.payload?.status === 409
            ? 'Эта тема уже есть в вашем списке'
            : result.payload?.message ?? 'Не удалось добавить тему',
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleRemove = async (id: number) => {
    setError(null);
    if (isDeferredRegistration) {
      dispatch(removeDraftInterest(id));
      return;
    }
    if (isGuestOnboarding) {
      const nextState = updateGuestState((current) => ({
        ...current,
        interests: current.interests.filter((item) => item.id !== id),
      }));
      setGuestInterests(nextState.interests);
      return;
    }

    const result = await dispatch(deleteInterestThunk(id));
    if (deleteInterestThunk.rejected.match(result) && !result.meta.aborted) {
      setError(result.payload ?? 'Не удалось удалить тему');
    }
  };

  const isFinishing = finishing || completing;

  const finishOnboarding = async () => {
    if (finishingRef.current || isFinishing) {
      return;
    }
    finishingRef.current = true;
    setBlockedNotice(null);
    setEmailConflictError(null);
    setCompletionError(null);

    if (isDeferredRegistration) {
      if (!draftEmail.trim() || !draftPassword) {
        finishingRef.current = false;
        navigate('/register', {
          state: {
            notice:
              'Введите почту и пароль заново после перезагрузки страницы',
            focusEmail: true,
          },
        });
        return;
      }

      setFinishing(true);
      try {
        const result = await dispatch(
          completeDeferredRegistrationThunk({
            email: draftEmail.trim(),
            password: draftPassword,
            sources: draftSources.map((source) => ({
              type: source.type,
              url: source.url,
              name: source.name,
            })),
            interests: draftInterests.map((interest) => ({
              text: interest.text,
            })),
          }),
        );

        if (completeDeferredRegistrationThunk.fulfilled.match(result)) {
          if (mountedRef.current) {
            navigate('/feed', { replace: true });
          }
          return;
        }

        if (!result.meta.aborted && mountedRef.current) {
          const payload = result.payload;
          if (payload?.status === 409) {
            setEmailConflictError(
              payload.message ||
                'Аккаунт с такой почтой уже зарегистрирован',
            );
          } else {
            setCompletionError(
              payload?.message ??
                'Не удалось создать аккаунт. Попробуйте ещё раз.',
            );
          }
        }
      } finally {
        finishingRef.current = false;
        if (mountedRef.current) {
          setFinishing(false);
        }
      }
      return;
    }

    if (isGuestOnboarding) {
      const draft = loadGuestState();
      setFinishing(true);
      try {
        const result = await dispatch(
          completeGuestOnboardingThunk({
            client_key: draft.draftClientKey,
            sources: draft.sources
              .filter((source) => source.enabled)
              .map((source) => ({
                type: source.type,
                url: source.url,
                name: source.name,
              })),
            interests: draft.interests.map((interest) => ({
              text: interest.text,
            })),
          }),
        );

        if (completeGuestOnboardingThunk.fulfilled.match(result)) {
          if (mountedRef.current) {
            navigate('/feed', { replace: true });
          }
          return;
        }

        if (!result.meta.aborted && mountedRef.current) {
          const payload = result.payload;
          if (payload?.status === 429 || payload?.status === 503) {
            const fallback =
              payload.status === 503
                ? 'Живой гостевой запуск временно приостановлен. Создайте аккаунт, войдите или откройте демо.'
                : 'Превышен лимит гостевых запусков с вашей сети. Создайте аккаунт, войдите или откройте демо.';
            setBlockedNotice({
              status: payload.status,
              message: payload.message || fallback,
              retryAfterSeconds: payload.retryAfterSeconds,
            });
          } else {
            setCompletionError(
              payload?.message ??
                'Не удалось запустить живой гостевой режим. Попробуйте ещё раз.',
            );
          }
        }
      } finally {
        finishingRef.current = false;
        if (mountedRef.current) {
          setFinishing(false);
        }
      }
      return;
    }

    setFinishing(true);
    try {
      await dispatch(completeOnboardingThunk());
    } finally {
      finishingRef.current = false;
      if (mountedRef.current) {
        navigate('/feed', { replace: true });
      }
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Интересы"
        onBack={() => navigate('/onboarding/sources')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <div className="flex flex-col gap-2">
          <span className="text-caption-medium text-text-secondary">
            {isGuestOnboarding ? 'Шаг 2 из 2' : 'Шаг 3 из 3'}
          </span>
          <div className="flex items-center gap-1.5" aria-hidden="true">
            {isGuestOnboarding ? (
              <>
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
              </>
            ) : (
              <>
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
                <span className="h-[3px] flex-1 rounded-full bg-text-primary" />
              </>
            )}
          </div>
        </div>

        <p className="m-0 text-body text-text-secondary">
          Выберите темы — поднимем важное в ленте и дайджесте.
        </p>

        <form className="flex flex-col gap-2.5" onSubmit={handleAdd} noValidate>
          <FormField
            id="onboarding-interest-input"
            label="Новая тема"
            placeholder="Например: базы данных, Rust"
            value={inputValue}
            error={error}
            disabled={submitting}
            onChange={(event) => {
              setInputValue(event.target.value);
              if (error) setError(null);
            }}
          />
          <Button
            type="submit"
            variant="outline"
            disabled={submitting}
            className="h-12 min-h-11 w-full rounded-button border-border-strong bg-surface-elevated px-4 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
          >
            <Plus className="size-4" strokeWidth={2} aria-hidden="true" />
            <span>Добавить</span>
          </Button>
        </form>

        <section className="flex flex-col gap-2" aria-label="Выбранные темы">
          <div className="flex items-center justify-between">
            <h2 className="m-0 text-body-semibold text-text-primary">
              Ваши темы
            </h2>
            <span className="text-caption text-text-muted tabular-nums">
              {items.length}
            </span>
          </div>

          {items.length === 0 ? (
            <p className="m-0 rounded-card border border-border-default bg-surface-card p-4 text-ui text-text-secondary">
              Пока список пуст. Вы можете пропустить этот шаг и добавить темы
              позже.
            </p>
          ) : (
            <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
              {items.map((item) => (
                <li
                  key={item.id}
                  className="inline-flex min-h-11 max-w-full items-center gap-1 rounded-full border border-border-default bg-surface-card pl-3.5 pr-0.5 text-ui-medium text-text-primary"
                >
                  <span className="truncate">{item.text}</span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() => {
                      void handleRemove(item.id);
                    }}
                    aria-label={`Удалить тему ${item.text}`}
                    className="size-11 shrink-0 rounded-full text-text-secondary hover:bg-surface-danger hover:text-status-danger"
                  >
                    <X className="size-4" strokeWidth={2} />
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>

        {blockedNotice && (
          <Card className="gap-3 rounded-card border-border-warning bg-surface-warning p-4 shadow-none">
            <div className="flex flex-col gap-1">
              <p className="m-0 text-body-semibold text-text-primary">
                {blockedNotice.status === 503
                  ? 'Живой гостевой запуск временно недоступен'
                  : 'Слишком много запусков'}
              </p>
              <p className="m-0 text-ui text-text-secondary">
                {blockedNotice.message}
              </p>
              {blockedNotice.retryAfterSeconds !== undefined &&
                blockedNotice.retryAfterSeconds > 0 && (
                  <p className="m-0 text-caption text-text-muted">
                    Повторить можно примерно через{' '}
                    {blockedNotice.retryAfterSeconds} сек.
                  </p>
                )}
            </div>
            <div className="flex flex-col gap-2">
              <Button
                type="button"
                className="h-12 min-h-11 w-full rounded-button bg-action-primary px-4 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
                onClick={() =>
                  navigate('/register', { state: { fromBlockedDraft: true } })
                }
              >
                Создать аккаунт
              </Button>
              <Button
                type="button"
                variant="outline"
                className="h-12 min-h-11 w-full rounded-button border-border-default bg-surface-elevated px-4 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
                onClick={() => navigate('/login')}
              >
                Войти
              </Button>
              <Button
                type="button"
                variant="outline"
                className="h-12 min-h-11 w-full rounded-button border-border-default bg-surface-elevated px-4 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
                onClick={() => {
                  dispatch(enterDemoMode());
                  navigate('/feed', { replace: true });
                }}
              >
                Открыть демо
              </Button>
            </div>
          </Card>
        )}

        {emailConflictError && (
          <Card
            role="alert"
            className="gap-3 rounded-card border-border-danger bg-surface-danger p-4 shadow-none"
          >
            <div className="flex flex-col gap-1">
              <p className="m-0 text-body-semibold text-status-danger">
                {emailConflictError}
              </p>
              <p className="m-0 text-ui text-text-secondary">
                Выбранные источники и темы сохранены — укажите другую почту или
                войдите в существующий аккаунт.
              </p>
            </div>
            <div className="flex flex-col gap-2">
              <Button
                type="button"
                variant="primary"
                className="h-12 min-h-11 w-full rounded-button px-4 text-body-semibold"
                onClick={() =>
                  navigate('/register', { state: { focusEmail: true } })
                }
              >
                Изменить почту
              </Button>
              <Button
                type="button"
                variant="neutral"
                className="h-12 min-h-11 w-full rounded-button px-4 text-body-semibold"
                onClick={() => navigate('/login')}
              >
                Войти
              </Button>
            </div>
          </Card>
        )}

        {completionError && !blockedNotice && !emailConflictError && (
          <InfoBanner tone="danger" description={completionError} />
        )}

        <div className="mt-auto flex flex-col gap-2 pt-2 pb-1">
          <Button
            type="button"
            disabled={isFinishing}
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed disabled:opacity-50"
            onClick={() => {
              void finishOnboarding();
            }}
          >
            Перейти в ленту
          </Button>
          <Button
            type="button"
            variant="ghost"
            disabled={isFinishing}
            className="h-11 min-h-11 w-full rounded-button bg-transparent px-6 text-body-semibold text-accent-secondary shadow-none hover:bg-surface-subtle hover:text-accent-secondary disabled:opacity-50"
            onClick={() => {
              void finishOnboarding();
            }}
          >
            Пропустить
          </Button>
        </div>
      </main>
    </MobileShell>
  );
}
