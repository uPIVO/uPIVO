import { useState, type FormEvent } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { MobileShell } from '../../components/MobileShell/MobileShell';
import { TopBar } from '../../components/TopBar/TopBar';
import { useAppDispatch, useAppSelector } from '../../store';
import { clearAuthError, loginThunk } from '../../store/authSlice';
import { showToast } from '../../store/uiSlice';
import styles from './LoginPage.module.scss';

export function LoginPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const { status, error: serverError, sessionNotice } = useAppSelector(
    (state) => state.auth,
  );

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  const isLoading = status === 'loading';
  const displayError = validationError ?? serverError;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setValidationError(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setValidationError('Введите почту и\u00A0пароль');
      return;
    }

    const result = await dispatch(
      loginThunk({ email: trimmedEmail, password }),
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
        title="Вход по почте"
        onBack={() => navigate('/')}
      />

      <main className={styles.page}>
        <h2 className={styles.heading}>С возвращением</h2>

        {sessionNotice && (
          <div className={styles.notice} role="status">
            {sessionNotice}
          </div>
        )}

        <form className={styles.form} onSubmit={handleSubmit} noValidate>
          <div className={styles.field}>
            <label htmlFor="login-email" className={styles.label}>
              Почта
            </label>
            <input
              id="login-email"
              name="email"
              type="email"
              autoComplete="email"
              placeholder="name@example.com"
              className={`${styles.input} ${
                displayError ? styles.inputError : ''
              }`}
              value={email}
              onChange={(event) => {
                setEmail(event.target.value);
                if (validationError) setValidationError(null);
                if (serverError) dispatch(clearAuthError());
              }}
              disabled={isLoading}
            />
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
                className={`${styles.input} ${styles.inputWithIcon} ${
                  displayError ? styles.inputError : ''
                }`}
                value={password}
                onChange={(event) => {
                  setPassword(event.target.value);
                  if (validationError) setValidationError(null);
                  if (serverError) dispatch(clearAuthError());
                }}
                disabled={isLoading}
              />
              <button
                type="button"
                className={styles.eyeBtn}
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? 'Скрыть пароль' : 'Показать пароль'}
              >
                {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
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

          {displayError && (
            <div className={styles.errorBox} role="alert">
              {displayError}
            </div>
          )}

          <button
            type="submit"
            className={styles.submitBtn}
            disabled={isLoading}
          >
            {isLoading ? 'Входим…' : 'Войти'}
          </button>
        </form>

        <div className={styles.divider}>или</div>

        <div className={styles.oauthRow}>
          <button
            type="button"
            className={styles.oauthBtn}
            onClick={() => handleStub('Вход через Яндекс')}
          >
            Яндекс
          </button>
          <button
            type="button"
            className={styles.oauthBtn}
            onClick={() => handleStub('Вход через VK')}
          >
            VK
          </button>
        </div>
      </main>
    </MobileShell>
  );
}
