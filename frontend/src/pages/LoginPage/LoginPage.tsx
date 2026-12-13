import { useState, type FormEvent } from 'react';
import { AlertCircle, Eye, EyeOff } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Separator } from '@/components/ui/separator';
import { cn } from '@/lib/utils';
import { useAppDispatch, useAppSelector } from '@/store';
import { clearAuthError, loginThunk } from '@/store/authSlice';
import {
  selectAuthError,
  selectAuthErrorField,
  selectAuthStatus,
  selectSessionNotice,
} from '@/store/selectors';
import { showToast } from '@/store/uiSlice';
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
  const [showPassword, setShowPassword] = useState(false);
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

  const handleStub = (label: string) => {
    dispatch(showToast(`${label} скоро появится`));
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Вход в аккаунт"
        onBack={() => navigate('/')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        {sessionNotice && (
          <div
            className="rounded-xl border border-border-strong bg-secondary px-3.5 py-3 text-sm leading-5 text-foreground"
            role="status"
          >
            {sessionNotice}
          </div>
        )}

        <form
          className="flex flex-1 flex-col gap-4"
          onSubmit={handleSubmit}
          noValidate
        >
          <div className="flex flex-col gap-2">
            <div className="flex flex-col gap-1.5">
              <Label
                htmlFor="login-email"
                className="text-sm leading-5 font-medium text-foreground"
              >
                Электронная почта
              </Label>
              <Input
                id="login-email"
                name="email"
                type="email"
                autoComplete="email"
                placeholder="name@example.com"
                className={cn(
                  'h-12 rounded-xl border-border-strong bg-card px-3 text-sm leading-5 text-foreground shadow-none placeholder:text-muted-foreground focus-visible:border-primary focus-visible:ring-ring/30',
                  emailError && 'border-destructive',
                )}
                value={email}
                onChange={(event) => {
                  setEmail(event.target.value);
                  if (fieldErrors.email) {
                    setFieldErrors((prev) => ({ ...prev, email: undefined }));
                  }
                  if (serverError) dispatch(clearAuthError());
                }}
                aria-invalid={Boolean(emailError)}
                disabled={isLoading}
              />
              <div className="flex min-h-4 items-center">
                {emailError && (
                  <span
                    className="inline-flex items-center gap-1 text-xs leading-4 font-medium text-destructive"
                    role="alert"
                  >
                    <AlertCircle
                      className="size-3.5 shrink-0"
                      strokeWidth={2}
                      aria-hidden="true"
                    />
                    <span>{emailError}</span>
                  </span>
                )}
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <Label
                htmlFor="login-password"
                className="text-sm leading-5 font-medium text-foreground"
              >
                Пароль
              </Label>
              <div className="relative flex items-center">
                <Input
                  id="login-password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="Введите пароль"
                  className={cn(
                    'h-12 rounded-xl border-border-strong bg-card py-0.5 pr-12 pl-4 text-sm leading-5 text-foreground shadow-none placeholder:text-muted-foreground focus-visible:border-primary focus-visible:ring-ring/30',
                    passwordError && 'border-destructive',
                  )}
                  value={password}
                  onChange={(event) => {
                    setPassword(event.target.value);
                    if (fieldErrors.password) {
                      setFieldErrors((prev) => ({
                        ...prev,
                        password: undefined,
                      }));
                    }
                    if (serverError) dispatch(clearAuthError());
                  }}
                  aria-invalid={Boolean(passwordError)}
                  disabled={isLoading}
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="absolute right-0.5 size-11 rounded-lg text-zinc-600 hover:bg-transparent hover:text-foreground"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={
                    showPassword ? 'Скрыть пароль' : 'Показать пароль'
                  }
                >
                  {showPassword ? (
                    <EyeOff className="size-4" strokeWidth={1.8} />
                  ) : (
                    <Eye className="size-4" strokeWidth={1.8} />
                  )}
                </Button>
              </div>
              <div className="flex min-h-4 items-center">
                {passwordError && (
                  <span
                    className="inline-flex items-center gap-1 text-xs leading-4 font-medium text-destructive"
                    role="alert"
                  >
                    <AlertCircle
                      className="size-3.5 shrink-0"
                      strokeWidth={2}
                      aria-hidden="true"
                    />
                    <span>{passwordError}</span>
                  </span>
                )}
              </div>
            </div>

            <div className="flex justify-center">
              <Button
                type="button"
                variant="ghost"
                className="h-[52px] rounded-button px-6 text-sm leading-5 font-semibold text-foreground hover:bg-secondary"
                onClick={() => handleStub('Восстановление пароля')}
              >
                Забыли пароль?
              </Button>
            </div>
          </div>

          <div className="mt-auto flex flex-col gap-4">
            {bannerError && (
              <div
                className="flex items-center gap-2 rounded-xl border border-destructive-border bg-destructive-bg px-3 py-2.5 text-[13px] leading-[18px] font-medium text-destructive"
                role="alert"
              >
                <AlertCircle
                  className="size-4 shrink-0"
                  strokeWidth={2}
                  aria-hidden="true"
                />
                <span>{bannerError}</span>
              </div>
            )}

            <Button
              type="submit"
              className="h-[52px] w-full rounded-button px-6 text-sm leading-5 font-semibold disabled:opacity-60"
              disabled={isLoading}
            >
              {isLoading ? 'Входим…' : 'Войти'}
            </Button>

            <div className="flex flex-col gap-4">
              <div className="flex items-center gap-3 text-xs leading-4 font-medium text-zinc-600">
                <Separator className="flex-1" />
                <span>или</span>
                <Separator className="flex-1" />
              </div>

              <div className="flex gap-3">
                <Button
                  type="button"
                  variant="outline"
                  className="h-12 flex-1 rounded-button border-border-strong bg-card text-sm leading-5 font-semibold text-foreground shadow-none hover:bg-secondary"
                  onClick={() => handleStub('Вход через Яндекс')}
                >
                  <span
                    className="inline-flex size-[22px] items-center justify-center rounded-full bg-[#dc2626] text-xs font-bold text-white"
                    aria-hidden="true"
                  >
                    Я
                  </span>
                  <span>Яндекс</span>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  className="h-12 flex-1 rounded-button border-border-strong bg-card text-sm leading-5 font-semibold text-foreground shadow-none hover:bg-secondary"
                  onClick={() => handleStub('Вход через VK')}
                >
                  <span
                    className="inline-flex size-[22px] items-center justify-center rounded-full bg-[#0077ff] text-[10px] font-bold text-white"
                    aria-hidden="true"
                  >
                    VK
                  </span>
                  <span>VK</span>
                </Button>
              </div>
            </div>
          </div>
        </form>
      </main>
    </MobileShell>
  );
}
