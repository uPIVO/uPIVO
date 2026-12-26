import { useEffect, useState, type FormEvent } from 'react';
import { AlertCircle } from 'lucide-react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { CheckboxRow } from '@/components/CheckboxRow/CheckboxRow';
import { FormField, PasswordField } from '@/components/FormField/FormField';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { loadGuestState } from '@/guest/guestStorage';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  clearAuthError,
  completeDeferredRegistrationThunk,
  exitDemoMode,
  upgradeGuestThunk,
} from '@/store/authSlice';
import {
  setDraftAcceptedPrivacy,
  setDraftAcceptedTerms,
  setDraftConfirmPassword,
  setDraftEmail,
  setDraftPassword,
  setRegistrationFlow,
} from '@/store/onboardingDraftSlice';
import {
  selectAuthError,
  selectAuthErrorField,
  selectAuthMode,
  selectAuthPartialSignup,
  selectAuthSession,
  selectAuthStatus,
  selectOnboardingCompleting,
  selectOnboardingDraftAcceptedPrivacy,
  selectOnboardingDraftAcceptedTerms,
  selectOnboardingDraftConfirmPassword,
  selectOnboardingDraftEmail,
  selectOnboardingDraftPassword,
} from '@/store/selectors';
import { showToast } from '@/store/uiSlice';
import {
  MAX_PASSWORD_LENGTH,
  MIN_PASSWORD_LENGTH,
  validateRegisterForm,
  type RegisterFieldErrors,
} from '@/utils/authErrors';

type RegisterOrigin = 'live_guest' | 'blocked_draft' | 'fresh_or_demo';

interface RegisterLocationState {
  fromBlockedDraft?: boolean;
  notice?: string;
  focusEmail?: boolean;
}

export function RegisterPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const dispatch = useAppDispatch();
  const session = useAppSelector(selectAuthSession);
  const authMode = useAppSelector(selectAuthMode);
  const status = useAppSelector(selectAuthStatus);
  const serverError = useAppSelector(selectAuthError);
  const serverErrorField = useAppSelector(selectAuthErrorField);
  const partialSignup = useAppSelector(selectAuthPartialSignup);
  const onboardingCompleting = useAppSelector(selectOnboardingCompleting);

  const email = useAppSelector(selectOnboardingDraftEmail);
  const password = useAppSelector(selectOnboardingDraftPassword);
  const confirmPassword = useAppSelector(selectOnboardingDraftConfirmPassword);
  const acceptedTerms = useAppSelector(selectOnboardingDraftAcceptedTerms);
  const acceptedPrivacy = useAppSelector(selectOnboardingDraftAcceptedPrivacy);

  const routeState = location.state as RegisterLocationState | null;

  // Capture at mount so switching auth.mode -> 'authenticated' during submit
  // doesn't flicker "Шаг 1 из 3" or back link before navigation completes.
  const [origin] = useState<RegisterOrigin>(() => {
    if (session?.isGuest === true) {
      return 'live_guest';
    }
    if (
      !session &&
      routeState?.fromBlockedDraft === true &&
      loadGuestState().sources.length > 0
    ) {
      return 'blocked_draft';
    }
    return 'fresh_or_demo';
  });
  const isFreshOrDemo = origin === 'fresh_or_demo';

  const [fieldErrors, setFieldErrors] = useState<RegisterFieldErrors>({});
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (routeState?.focusEmail) {
      document.getElementById('register-email')?.focus();
    }
  }, [routeState?.focusEmail]);

  const validationErrors = validateRegisterForm({
    email,
    password,
    confirmPassword,
    acceptedTerms,
    acceptedPrivacy,
  });
  const isFormReady =
    !validationErrors.email &&
    !validationErrors.password &&
    !validationErrors.confirmPassword &&
    !validationErrors.acceptedTerms &&
    !validationErrors.acceptedPrivacy;

  const isLoading = status === 'loading' || onboardingCompleting || submitting;
  const emailError =
    fieldErrors.email ??
    (serverErrorField === 'email' ? serverError : null) ??
    null;
  const passwordError =
    fieldErrors.password ??
    (serverErrorField === 'password' ? serverError : null) ??
    null;
  const bannerError = !serverErrorField ? serverError : null;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isLoading) {
      return;
    }
    const errors = validateRegisterForm({
      email,
      password,
      confirmPassword,
      acceptedTerms,
      acceptedPrivacy,
    });
    setFieldErrors(errors);

    if (
      errors.email ||
      errors.password ||
      errors.confirmPassword ||
      errors.acceptedTerms ||
      errors.acceptedPrivacy
    ) {
      if (serverError) {
        dispatch(clearAuthError());
      }
      const firstInvalidId = errors.email
        ? 'register-email'
        : errors.password
          ? 'register-password'
          : errors.confirmPassword
            ? 'register-confirm-password'
            : errors.acceptedTerms
              ? 'register-terms'
              : 'register-privacy';
      document.getElementById(firstInvalidId)?.focus();
      return;
    }

    if (origin === 'fresh_or_demo') {
      if (authMode === 'demo') {
        dispatch(exitDemoMode());
      }
      dispatch(setRegistrationFlow(true));
      navigate('/onboarding/sources');
      return;
    }

    setSubmitting(true);
    let navigated = false;
    try {
      if (origin === 'live_guest') {
        const upgradeResult = await dispatch(
          upgradeGuestThunk({
            email: email.trim(),
            password,
          }),
        );
        if (upgradeGuestThunk.fulfilled.match(upgradeResult)) {
          dispatch(
            showToast({
              message: 'Аккаунт создан, ваши данные сохранены',
              tone: 'success',
            }),
          );
          navigated = true;
          navigate('/feed', { replace: true });
        }
        return;
      }

      const guest = loadGuestState();
      const result = await dispatch(
        completeDeferredRegistrationThunk({
          email: email.trim(),
          password,
          sources: guest.sources
            .filter((source) => source.enabled)
            .map((source) => ({
              type: source.type,
              url: source.url,
              name: source.name,
            })),
          interests: guest.interests.map((interest) => ({
            text: interest.text,
          })),
        }),
      );

      if (completeDeferredRegistrationThunk.fulfilled.match(result)) {
        dispatch(
          showToast({
            message: 'Аккаунт создан, настройки перенесены',
            tone: 'success',
          }),
        );
        navigated = true;
        navigate('/feed', { replace: true });
      }
    } finally {
      if (!navigated) {
        setSubmitting(false);
      }
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Регистрация"
        onBack={() =>
          navigate(
            origin === 'live_guest'
              ? '/profile'
              : origin === 'blocked_draft'
                ? '/onboarding/interests'
                : '/',
          )
        }
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        {isFreshOrDemo && (
          <div className="flex flex-col gap-2">
            <span className="text-caption-medium text-text-secondary">
              Шаг 1 из 3
            </span>
            <div className="flex items-center gap-1.5" aria-hidden="true">
              <span className="h-[3px] flex-1 rounded-full bg-action-primary" />
              <span className="h-[3px] flex-1 rounded-full bg-surface-muted" />
              <span className="h-[3px] flex-1 rounded-full bg-surface-muted" />
            </div>
          </div>
        )}

        {routeState?.notice && (
          <InfoBanner tone="warning" description={routeState.notice} />
        )}

        <form
          className="flex flex-1 flex-col gap-4"
          onSubmit={handleSubmit}
          noValidate
        >
          <div className="flex flex-col gap-3">
            <FormField
              id="register-email"
              name="email"
              type="email"
              label="Электронная почта"
              autoComplete="email"
              placeholder="name@example.com"
              value={email}
              error={emailError}
              disabled={isLoading}
              onChange={(event) => {
                dispatch(setDraftEmail(event.target.value));
                if (fieldErrors.email) {
                  setFieldErrors((prev) => ({ ...prev, email: undefined }));
                }
                if (serverError) dispatch(clearAuthError());
              }}
            />

            <PasswordField
              id="register-password"
              name="password"
              label="Пароль"
              autoComplete="new-password"
              placeholder={`От ${MIN_PASSWORD_LENGTH} до ${MAX_PASSWORD_LENGTH} символов`}
              hint={`Минимум ${MIN_PASSWORD_LENGTH} символов`}
              value={password}
              error={passwordError}
              disabled={isLoading}
              onChange={(event) => {
                dispatch(setDraftPassword(event.target.value));
                if (fieldErrors.password) {
                  setFieldErrors((prev) => ({ ...prev, password: undefined }));
                }
                if (serverError) dispatch(clearAuthError());
              }}
            />

            <PasswordField
              id="register-confirm-password"
              name="confirmPassword"
              label="Повторите пароль"
              autoComplete="new-password"
              placeholder="Введите пароль ещё раз"
              value={confirmPassword}
              error={fieldErrors.confirmPassword ?? null}
              disabled={isLoading}
              onChange={(event) => {
                dispatch(setDraftConfirmPassword(event.target.value));
                if (fieldErrors.confirmPassword) {
                  setFieldErrors((prev) => ({
                    ...prev,
                    confirmPassword: undefined,
                  }));
                }
              }}
            />
          </div>

          <div className="flex flex-col gap-2.5">
            <div className="rounded-card border border-border-default bg-surface-elevated p-3.5">
              <CheckboxRow
                id="register-terms"
                checked={acceptedTerms}
                error={Boolean(fieldErrors.acceptedTerms)}
                disabled={isLoading}
                className="items-center"
                onCheckedChange={(checked) => {
                  dispatch(setDraftAcceptedTerms(checked));
                  if (fieldErrors.acceptedTerms) {
                    setFieldErrors((prev) => ({
                      ...prev,
                      acceptedTerms: undefined,
                    }));
                  }
                }}
                label={
                  <span>
                    Принимаю{' '}
                    <Link
                      to="/documents?tab=terms"
                      onClick={(event) => event.stopPropagation()}
                      className="font-medium text-accent-secondary underline underline-offset-2 hover:opacity-80"
                    >
                      условия сервиса
                    </Link>
                  </span>
                }
              />
              {fieldErrors.acceptedTerms && (
                <span
                  role="alert"
                  className="inline-flex items-center gap-1.5 pl-9 text-caption-medium text-status-danger"
                >
                  <AlertCircle
                    className="size-3.5 shrink-0"
                    strokeWidth={2}
                    aria-hidden="true"
                  />
                  <span>{fieldErrors.acceptedTerms}</span>
                </span>
              )}
            </div>

            <div className="rounded-card border border-border-default bg-surface-elevated p-3.5">
              <CheckboxRow
                id="register-privacy"
                checked={acceptedPrivacy}
                error={Boolean(fieldErrors.acceptedPrivacy)}
                disabled={isLoading}
                className="items-center"
                onCheckedChange={(checked) => {
                  dispatch(setDraftAcceptedPrivacy(checked));
                  if (fieldErrors.acceptedPrivacy) {
                    setFieldErrors((prev) => ({
                      ...prev,
                      acceptedPrivacy: undefined,
                    }));
                  }
                }}
                label={
                  <span>
                    Даю согласие на обработку{' '}
                    <Link
                      to="/documents?tab=privacy"
                      onClick={(event) => event.stopPropagation()}
                      className="font-medium text-accent-secondary underline underline-offset-2 hover:opacity-80"
                    >
                      персональных данных
                    </Link>
                  </span>
                }
              />
              {fieldErrors.acceptedPrivacy && (
                <span
                  role="alert"
                  className="inline-flex items-center gap-1.5 pl-9 text-caption-medium text-status-danger"
                >
                  <AlertCircle
                    className="size-3.5 shrink-0"
                    strokeWidth={2}
                    aria-hidden="true"
                  />
                  <span>{fieldErrors.acceptedPrivacy}</span>
                </span>
              )}
            </div>
          </div>

          <div className="mt-auto flex flex-col gap-3 pb-1">
            {bannerError && (
              <InfoBanner
                tone="danger"
                description={bannerError}
                action={
                  partialSignup ? (
                    <Link
                      to="/login"
                      className="inline-flex min-h-11 items-center text-ui-medium font-semibold text-status-danger underline underline-offset-2"
                    >
                      Перейти ко входу
                    </Link>
                  ) : undefined
                }
              />
            )}

            <Button
              type="submit"
              variant="primary"
              aria-disabled={!isFormReady || isLoading}
              className="h-[52px] min-h-11 w-full rounded-button px-6 text-body-semibold disabled:opacity-60"
              disabled={isLoading}
            >
              {isLoading
                ? 'Создаём аккаунт…'
                : isFreshOrDemo
                  ? 'Продолжить'
                  : 'Создать аккаунт'}
            </Button>

            <p className="m-0 flex min-h-11 items-center justify-center text-center text-body text-text-secondary">
              Уже есть аккаунт?{' '}
              <Link
                to="/login"
                className="ml-1 font-semibold text-action-primary hover:text-action-primary-pressed hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
              >
                Войти
              </Link>
            </p>
          </div>
        </form>
      </main>
    </MobileShell>
  );
}
