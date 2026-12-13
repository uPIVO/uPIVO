import { useState, type FormEvent } from 'react';
import { AlertCircle, Eye, EyeOff } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { MobileShell } from '../../components/MobileShell/MobileShell';
import { TopBar } from '../../components/TopBar/TopBar';
import { useAppDispatch, useAppSelector } from '../../store';
import { clearAuthError, loginThunk } from '../../store/authSlice';
import {
  selectAuthError,
  selectAuthErrorField,
  selectAuthStatus,
  selectSessionNotice,
} from '../../store/selectors';
import { showToast } from '../../store/uiSlice';
import {
  validateLoginForm,
  type LoginFieldErrors,
} from '../../utils/authErrors';
import styles from './LoginPage.module.scss';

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

      <main className={styles.page}>
        {sessionNotice && (
          <div className={styles.notice} role="status">
            {sessionNotice}
          </div>
        )}

        <form className={styles.form} onSubmit={handleSubmit} noValidate>
          <div className={styles.formContent}>
            <div className={styles.field}>
              <label htmlFor="login-email" className={styles.label}>
                Электронная почта
              </label>
              <input
                id="login-email"
                name="email"
                type="email"
                autoComplete="email"
                placeholder="name@example.com"
                className={`${styles.input} ${
                  emailError ? styles.inputError : ''
                }`}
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
              <div className={styles.errorSlot}>
                {emailError && (
                  <span className={styles.fieldError} role="alert">
                    <AlertCircle size={14} strokeWidth={2} aria-hidden="true" />
                    <span>{emailError}</span>
                  </span>
                )}
              </div>
            </div>

            <div className={styles.field}>
              <label htmlFor="login-password" className={styles.label}>
                Пароль
              </label>
              <div className={styles.inputWrap}>
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="Введите пароль"
                  className={`${styles.input} ${styles.passwordInput} ${
                    passwordError ? styles.inputError : ''
                  }`}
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
                <button
                  type="button"
                  className={styles.eyeBtn}
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={
                    showPassword ? 'Скрыть пароль' : 'Показать пароль'
                  }
                >
                  {showPassword ? (
                    <EyeOff size={16} strokeWidth={1.8} />
                  ) : (
                    <Eye size={16} strokeWidth={1.8} />
                  )}
                </button>
              </div>
              <div className={styles.errorSlot}>
                {passwordError && (
                  <span className={styles.fieldError} role="alert">
                    <AlertCircle size={14} strokeWidth={2} aria-hidden="true" />
                    <span>{passwordError}</span>
                  </span>
                )}
              </div>
            </div>

            <div className={styles.forgotRow}>
              <button
                type="button"
                className={styles.forgotBtn}
                onClick={() => handleStub('Восстановление пароля')}
              >
                Забыли пароль?
              </button>
            </div>
          </div>

          <div className={styles.bottomBlock}>
            {bannerError && (
              <div className={styles.errorBox} role="alert">
                <AlertCircle size={16} strokeWidth={2} aria-hidden="true" />
                <span>{bannerError}</span>
              </div>
            )}

            <button
              type="submit"
              className={styles.submitBtn}
              disabled={isLoading}
            >
              {isLoading ? 'Входим…' : 'Войти'}
            </button>

            <div className={styles.oauthBlock}>
              <div className={styles.divider}>или</div>

              <div className={styles.oauthRow}>
                <button
                  type="button"
                  className={styles.oauthBtn}
                  onClick={() => handleStub('Вход через Яндекс')}
                >
                  <span className={styles.yandexIcon} aria-hidden="true">
                    Я
                  </span>
                  <span>Яндекс</span>
                </button>
                <button
                  type="button"
                  className={styles.oauthBtn}
                  onClick={() => handleStub('Вход через VK')}
                >
                  <span className={styles.vkIcon} aria-hidden="true">
                    VK
                  </span>
                  <span>VK</span>
                </button>
              </div>
            </div>
          </div>
        </form>
      </main>
    </MobileShell>
  );
}
