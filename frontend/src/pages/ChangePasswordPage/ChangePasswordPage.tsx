import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { PasswordField } from '@/components/FormField/FormField';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { useAppDispatch } from '@/store';
import { changePasswordThunk } from '@/store/authSlice';
import { showToast } from '@/store/uiSlice';
import {
  MIN_PASSWORD_LENGTH,
  validateChangePasswordForm,
  type ChangePasswordFieldErrors,
} from '@/utils/authErrors';

export function ChangePasswordPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [fieldErrors, setFieldErrors] = useState<ChangePasswordFieldErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setServerError(null);

    const errors = validateChangePasswordForm({
      currentPassword,
      newPassword,
      confirmPassword,
    });
    setFieldErrors(errors);

    if (errors.currentPassword || errors.newPassword || errors.confirmPassword) {
      return;
    }

    setSubmitting(true);
    try {
      const result = await dispatch(
        changePasswordThunk({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      );
      if (changePasswordThunk.fulfilled.match(result)) {
        dispatch(showToast({ message: 'Пароль обновлён', tone: 'success' }));
        navigate('/profile', { replace: true });
      } else if (!result.meta.aborted) {
        setServerError(result.payload ?? 'Не удалось изменить пароль');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Смена пароля"
        onBack={() => navigate('/profile')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <InfoBanner
          tone="info"
          description={`Минимум ${MIN_PASSWORD_LENGTH} символов. Новый пароль должен отличаться от текущего.`}
        />

        <form
          className="flex flex-1 flex-col gap-4"
          onSubmit={handleSubmit}
          noValidate
        >
          <div className="flex flex-col gap-3">
            <PasswordField
              id="current-password"
              name="currentPassword"
              label="Текущий пароль"
              autoComplete="current-password"
              placeholder="Введите текущий пароль"
              value={currentPassword}
              error={fieldErrors.currentPassword ?? null}
              disabled={submitting}
              onChange={(event) => {
                setCurrentPassword(event.target.value);
                if (fieldErrors.currentPassword) {
                  setFieldErrors((prev) => ({
                    ...prev,
                    currentPassword: undefined,
                  }));
                }
                if (serverError) setServerError(null);
              }}
            />

            <PasswordField
              id="new-password"
              name="newPassword"
              label="Новый пароль"
              autoComplete="new-password"
              placeholder="Придумайте новый пароль"
              value={newPassword}
              error={fieldErrors.newPassword ?? null}
              disabled={submitting}
              onChange={(event) => {
                setNewPassword(event.target.value);
                if (fieldErrors.newPassword) {
                  setFieldErrors((prev) => ({
                    ...prev,
                    newPassword: undefined,
                  }));
                }
                if (serverError) setServerError(null);
              }}
            />

            <PasswordField
              id="confirm-new-password"
              name="confirmPassword"
              label="Повторите новый пароль"
              autoComplete="new-password"
              placeholder="Введите новый пароль ещё раз"
              value={confirmPassword}
              error={fieldErrors.confirmPassword ?? null}
              disabled={submitting}
              onChange={(event) => {
                setConfirmPassword(event.target.value);
                if (fieldErrors.confirmPassword) {
                  setFieldErrors((prev) => ({
                    ...prev,
                    confirmPassword: undefined,
                  }));
                }
                if (serverError) setServerError(null);
              }}
            />
          </div>

          <div className="mt-auto flex flex-col gap-3 pb-1">
            {serverError && (
              <InfoBanner tone="danger" description={serverError} />
            )}

            <Button
              type="submit"
              disabled={submitting}
              className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed disabled:opacity-60"
            >
              {submitting ? 'Сохраняем…' : 'Обновить пароль'}
            </Button>
          </div>
        </form>
      </main>
    </MobileShell>
  );
}
