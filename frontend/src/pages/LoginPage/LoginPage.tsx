import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { FormField, PasswordField } from '@/components/FormField/FormField';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { useAppDispatch, useAppSelector } from '@/store';
import { clearAuthError, loginThunk } from '@/store/authSlice';
import {
  selectAuthError,
  selectAuthErrorField,
  selectAuthStatus,
  selectSessionNotice,
} from '@/store/selectors';
import {
  validateLoginForm,
  type LoginFieldErrors,
} from '@/utils/authErrors';

export function LoginPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const status = useAppSelector(selectAuthStatus);
  const serverError = useAppSelector(selectAuthError);
  const serverErrorField = useAppSelector(selectAuthErrorField);
  const sessionNotice = useAppSelector(selectSessionNotice);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fieldErrors, setFieldErrors] = useState<LoginFieldErrors>({});

  const isLoading = status === 'loading';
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
    const errors = validateLoginForm(email, password);
    setFieldErrors(errors);

    if (errors.email || errors.password) {
      if (serverError) {
        dispatch(clearAuthError());
      }
      return;
    }

    const result = await dispatch(
      loginThunk({ email: email.trim(), password }),
    );
    if (loginThunk.fulfilled.match(result)) {
      navigate('/feed', { replace: true });
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Вход в аккаунт"
        onBack={() => navigate('/')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <p className="m-0 text-body text-text-secondary">
          Войдите, чтобы продолжить чтение вашей ленты и дайджестов
        </p>

        {sessionNotice && (
          <InfoBanner tone="warning" description={sessionNotice} />
        )}

        <form
          className="flex flex-1 flex-col gap-4"
          onSubmit={handleSubmit}
          noValidate
        >
          <div className="flex flex-col gap-3">
            <FormField
              id="login-email"
              name="email"
              type="email"
              label="Электронная почта"
              autoComplete="email"
              placeholder="name@example.com"
              value={email}
              error={emailError}
              disabled={isLoading}
              onChange={(event) => {
                setEmail(event.target.value);
                if (fieldErrors.email) {
                  setFieldErrors((prev) => ({ ...prev, email: undefined }));
                }
                if (serverError) dispatch(clearAuthError());
              }}
            />

            <PasswordField
              id="login-password"
              name="password"
              label="Пароль"
              autoComplete="current-password"
              placeholder="Введите пароль"
              value={password}
              error={passwordError}
              disabled={isLoading}
              onChange={(event) => {
                setPassword(event.target.value);
                if (fieldErrors.password) {
                  setFieldErrors((prev) => ({ ...prev, password: undefined }));
                }
                if (serverError) dispatch(clearAuthError());
              }}
            />
          </div>

          <div className="mt-auto flex flex-col gap-3 pb-1">
            {bannerError && (
              <InfoBanner tone="danger" description={bannerError} />
            )}

            <p className="m-0 text-center text-body text-text-secondary">
              Нет аккаунта?{' '}
              <Link
                to="/register"
                className="font-semibold text-action-primary hover:text-action-primary-pressed hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
              >
                Создать аккаунт
              </Link>
            </p>

            <Button
              type="submit"
              className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed disabled:opacity-60"
              disabled={isLoading}
            >
              {isLoading ? 'Входим…' : 'Войти'}
            </Button>
          </div>
        </form>
      </main>
    </MobileShell>
  );
}
