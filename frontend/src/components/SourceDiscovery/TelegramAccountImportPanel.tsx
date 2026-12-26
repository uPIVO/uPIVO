import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import {
  CheckCircle2,
  Loader2,
  LogIn,
  ShieldCheck,
  UserPlus,
} from 'lucide-react';
import { FormField, PasswordField } from '@/components/FormField/FormField';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import type { TelegramImportVerifyResponse } from '@/types/api';

export type TelegramAccountImportStep = 'phone' | 'code' | 'password' | 'done';

export interface TelegramAccountImportPanelProps {
  enabled?: boolean;
  isGuest?: boolean;
  onRequestAuth?: () => void;
  onStart?: (phone: string) => Promise<{ handshake_id: string }>;
  onVerifyCode?: (payload: {
    handshake_id: string;
    phone: string;
    code: string;
  }) => Promise<TelegramImportVerifyResponse>;
  onVerifyPassword?: (payload: {
    handshake_id: string;
    password: string;
  }) => Promise<TelegramImportVerifyResponse>;
  onCancel?: (handshakeId: string) => void | Promise<void>;
  onCompleted?: (
    result: Extract<TelegramImportVerifyResponse, { status: 'completed' }>,
  ) => void;
  className?: string;
}

const PHONE_CLEAN_RE = /[\s()-]+/g;
const PHONE_VALID_RE = /^\+?\d{7,15}$/;

function extractErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message.trim().length > 0) {
    return err.message;
  }
  return fallback;
}

function StepPill({
  index,
  label,
  active,
  completed,
}: {
  index: number;
  label: string;
  active: boolean;
  completed: boolean;
}) {
  return (
    <li
      aria-current={active ? 'step' : undefined}
      className={cn(
        'flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-caption-medium transition-colors',
        active && 'border-action-primary-border bg-action-primary-soft text-action-primary',
        completed && !active && 'border-border-success bg-surface-success text-status-success',
        !active && !completed && 'border-border-default bg-surface-elevated text-text-muted',
      )}
    >
      <span
        className={cn(
          'flex size-4 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold tabular-nums',
          active && 'bg-action-primary text-text-on-action',
          completed && !active && 'bg-status-success text-text-on-action',
          !active && !completed && 'bg-surface-muted text-text-secondary',
        )}
        aria-hidden="true"
      >
        {index}
      </span>
      <span className="whitespace-nowrap">{label}</span>
    </li>
  );
}

export function TelegramAccountImportPanel({
  enabled = true,
  isGuest = false,
  onRequestAuth,
  onStart,
  onVerifyCode,
  onVerifyPassword,
  onCancel,
  onCompleted,
  className,
}: TelegramAccountImportPanelProps) {
  const [step, setStep] = useState<TelegramAccountImportStep>('phone');
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [handshakeId, setHandshakeId] = useState<string | null>(null);
  const [passwordHint, setPasswordHint] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [completedSummary, setCompletedSummary] = useState<{
    channelsCount: number;
    skippedCount: number;
    sessionLoggedOut: boolean;
  } | null>(null);

  const phoneInputId = useId();
  const codeInputId = useId();
  const passwordInputId = useId();
  const codeInputRef = useRef<HTMLInputElement | null>(null);
  const passwordInputRef = useRef<HTMLInputElement | null>(null);
  const handshakeIdRef = useRef<string | null>(null);
  const stepRef = useRef<TelegramAccountImportStep>('phone');
  const onCancelRef = useRef(onCancel);

  useEffect(() => {
    handshakeIdRef.current = handshakeId;
  }, [handshakeId]);

  useEffect(() => {
    stepRef.current = step;
  }, [step]);

  useEffect(() => {
    onCancelRef.current = onCancel;
  }, [onCancel]);

  useEffect(() => {
    return () => {
      const activeHandshake = handshakeIdRef.current;
      if (activeHandshake && stepRef.current !== 'done' && onCancelRef.current) {
        void Promise.resolve(onCancelRef.current(activeHandshake)).catch(() => {
          // Best-effort cancellation on unmount; avoid unhandled rejections.
        });
      }
    };
  }, []);

  useEffect(() => {
    if (step === 'code') {
      codeInputRef.current?.focus();
    } else if (step === 'password') {
      passwordInputRef.current?.focus();
    }
  }, [step]);

  const resetToPhone = () => {
    handshakeIdRef.current = null;
    stepRef.current = 'phone';
    setStep('phone');
    setCode('');
    setPassword('');
    setHandshakeId(null);
    setPasswordHint(null);
    setValidationError(null);
    setSubmitError(null);
    setCompletedSummary(null);
  };

  const handleCancel = async () => {
    const activeHandshake = handshakeId;
    resetToPhone();
    if (activeHandshake && onCancel) {
      try {
        await onCancel(activeHandshake);
      } catch {
        // Cancellation is best-effort; UI already resets cleanly.
      }
    }
  };

  const handleStartSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleanedPhone = phone.trim().replace(PHONE_CLEAN_RE, '');

    if (!cleanedPhone) {
      setValidationError('Введите номер телефона Telegram, например +79991234567.');
      return;
    }
    if (!PHONE_VALID_RE.test(cleanedPhone)) {
      setValidationError('Проверьте номер телефона: нужны код страны и цифры.');
      return;
    }
    if (!onStart) {
      setSubmitError('Подключение Telegram сейчас недоступно.');
      return;
    }

    setValidationError(null);
    setSubmitError(null);
    setLoading(true);
    try {
      const response = await onStart(cleanedPhone);
      handshakeIdRef.current = response.handshake_id;
      stepRef.current = 'code';
      setPhone(cleanedPhone);
      setHandshakeId(response.handshake_id);
      setCode('');
      setPassword('');
      setPasswordHint(null);
      setStep('code');
    } catch (err) {
      setSubmitError(
        extractErrorMessage(
          err,
          'Не удалось отправить код в Telegram. Попробуйте ещё раз через минуту.',
        ),
      );
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyResult = (result: TelegramImportVerifyResponse) => {
    if (result.status === 'password_required') {
      stepRef.current = 'password';
      setCode('');
      setPassword('');
      setPasswordHint(result.password_hint);
      setStep('password');
      return;
    }

    // Clear sensitive inputs immediately after successful import.
    handshakeIdRef.current = null;
    stepRef.current = 'done';
    setCode('');
    setPassword('');
    setHandshakeId(null);
    setPasswordHint(null);
    setCompletedSummary({
      channelsCount: result.channels_count,
      skippedCount: result.skipped_non_channel_count,
      sessionLoggedOut: result.session_logged_out !== false,
    });
    setStep('done');
    onCompleted?.(result);
  };

  const handleCodeSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedCode = code.trim().replace(/\s+/g, '');

    if (!trimmedCode) {
      setValidationError('Введите код подтверждения из Telegram.');
      return;
    }
    if (!handshakeId || !onVerifyCode) {
      setSubmitError('Сессия входа истекла. Запросите код заново.');
      return;
    }

    setValidationError(null);
    setSubmitError(null);
    setLoading(true);
    try {
      const result = await onVerifyCode({
        handshake_id: handshakeId,
        phone,
        code: trimmedCode,
      });
      handleVerifyResult(result);
    } catch (err) {
      setSubmitError(
        extractErrorMessage(
          err,
          'Неверный код подтверждения. Проверьте сообщение от Telegram и попробуйте снова.',
        ),
      );
    } finally {
      setLoading(false);
    }
  };

  const handlePasswordSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    if (!password) {
      setValidationError('Введите облачный пароль 2FA Telegram.');
      return;
    }
    if (!handshakeId || !onVerifyPassword) {
      setSubmitError('Сессия входа истекла. Запросите код заново.');
      return;
    }

    setValidationError(null);
    setSubmitError(null);
    setLoading(true);
    try {
      const result = await onVerifyPassword({
        handshake_id: handshakeId,
        password,
      });
      handleVerifyResult(result);
    } catch (err) {
      setSubmitError(
        extractErrorMessage(
          err,
          'Неверный облачный пароль Telegram. Попробуйте ещё раз.',
        ),
      );
    } finally {
      setLoading(false);
    }
  };

  if (!enabled) {
    return (
      <div className={cn('flex flex-col gap-3', className)}>
        <InfoBanner
          tone="info"
          title="Импорт через аккаунт недоступен"
          description="Импорт подписок из аккаунта Telegram сейчас отключён. Вы можете найти каналы через поиск или загрузить папку Telegram."
        />
      </div>
    );
  }

  if (isGuest) {
    return (
      <section
        aria-label="Импорт подписок Telegram"
        className={cn(
          'flex flex-col gap-3 rounded-card border border-border-default bg-surface-card p-4',
          className,
        )}
      >
        <div className="flex items-start gap-3">
          <span
            className="flex size-10 shrink-0 items-center justify-center rounded-input bg-accent-secondary-soft text-source-telegram"
            aria-hidden="true"
          >
            <UserPlus className="size-5" strokeWidth={1.8} />
          </span>
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <h3 className="m-0 text-body-semibold text-text-primary">
              Нужен аккаунт Upivo
            </h3>
            <p className="m-0 text-ui leading-[19px] text-text-secondary">
              Чтобы загрузить подписки из вашего аккаунта, сначала создайте аккаунт Upivo — это займёт 20 секунд.
            </p>
          </div>
        </div>
        <Button
          type="button"
          onClick={onRequestAuth}
          className="h-11 min-h-11 w-full gap-2 rounded-button bg-action-primary text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
        >
          <LogIn className="size-4" strokeWidth={1.9} aria-hidden="true" />
          <span>Создать аккаунт</span>
        </Button>
      </section>
    );
  }

  return (
    <section
      aria-label="Импорт из моих подписок Telegram"
      className={cn('flex flex-col gap-3', className)}
    >
      {/* Honest privacy notice always visible before any input */}
      <div className="flex items-start gap-3 rounded-card border border-accent-secondary-border bg-accent-secondary-soft p-3.5">
        <span
          className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-input bg-surface-elevated text-accent-secondary"
          aria-hidden="true"
        >
          <ShieldCheck className="size-4" strokeWidth={2} />
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <p className="m-0 text-caption-semibold text-text-primary">
            Разовое подключение без сохранения сессии
          </p>
          <p className="m-0 text-caption leading-[18px] text-text-secondary">
            Мы временно подключаемся к Telegram только чтобы прочитать список ваших публичных каналов. Личные чаты и группы игнорируются. Сразу после загрузки списка сессия закрывается и удаляется.
          </p>
        </div>
      </div>

      {/* Compact stepper */}
      <ol
        aria-label="Шаги подключения Telegram"
        className="m-0 flex list-none flex-wrap items-center gap-1.5 p-0"
      >
        <StepPill
          index={1}
          label="Номер"
          active={step === 'phone'}
          completed={step === 'code' || step === 'password' || step === 'done'}
        />
        <StepPill
          index={2}
          label="Код"
          active={step === 'code'}
          completed={step === 'password' || step === 'done'}
        />
        {(step === 'password' || passwordHint !== null) && (
          <StepPill
            index={3}
            label="Пароль"
            active={step === 'password'}
            completed={false}
          />
        )}
      </ol>

      {submitError && (
        <InfoBanner
          tone="danger"
          description={submitError}
        />
      )}

      {step === 'phone' && (
        <form
          onSubmit={(event) => void handleStartSubmit(event)}
          className="flex flex-col gap-3 rounded-card border border-border-default bg-surface-card p-3.5"
          noValidate
        >
          <FormField
            id={phoneInputId}
            label="Номер телефона"
            type="tel"
            inputMode="tel"
            autoComplete="tel"
            placeholder="+7 999 123-45-67"
            value={phone}
            onChange={(event) => {
              setPhone(event.target.value);
              if (validationError) setValidationError(null);
              if (submitError) setSubmitError(null);
            }}
            error={validationError}
            disabled={loading}
            className="text-base"
          />

          <Button
            type="submit"
            disabled={loading}
            className="h-11 min-h-11 w-full gap-2 rounded-button bg-action-primary text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
          >
            {loading && (
              <Loader2
                className="size-4 animate-spin motion-reduce:animate-none"
                strokeWidth={2}
                aria-hidden="true"
              />
            )}
            <span>{loading ? 'Отправляем код…' : 'Получить код'}</span>
          </Button>
        </form>
      )}

      {step === 'code' && (
        <form
          onSubmit={(event) => void handleCodeSubmit(event)}
          className="flex flex-col gap-3 rounded-card border border-border-default bg-surface-card p-3.5"
          noValidate
        >
          <p className="m-0 text-ui leading-[19px] text-text-secondary">
            Мы отправили код подтверждения в Telegram. Введите его ниже, чтобы загрузить список публичных каналов.
          </p>

          <FormField
            id={codeInputId}
            label="Код из Telegram"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="123456"
            value={code}
            onChange={(event) => {
              setCode(event.target.value);
              if (validationError) setValidationError(null);
              if (submitError) setSubmitError(null);
            }}
            error={validationError}
            disabled={loading}
            className="font-mono text-base tracking-[0.2em]"
            {...({ ref: codeInputRef } as Record<string, unknown>)}
          />

          <div className="flex flex-col gap-2">
            <Button
              type="submit"
              disabled={loading}
              className="h-11 min-h-11 w-full gap-2 rounded-button bg-action-primary text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            >
              {loading && (
                <Loader2
                  className="size-4 animate-spin motion-reduce:animate-none"
                  strokeWidth={2}
                  aria-hidden="true"
                />
              )}
              <span>{loading ? 'Проверяем код…' : 'Подтвердить'}</span>
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={loading}
              onClick={() => void handleCancel()}
              className="h-11 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary hover:bg-surface-subtle"
            >
              Отменить
            </Button>
          </div>
        </form>
      )}

      {step === 'password' && (
        <form
          onSubmit={(event) => void handlePasswordSubmit(event)}
          className="flex flex-col gap-3 rounded-card border border-border-default bg-surface-card p-3.5"
          noValidate
        >
          <p className="m-0 text-ui leading-[19px] text-text-secondary">
            На вашем аккаунте включена двухфакторная аутентификация. Введите облачный пароль Telegram.
          </p>

          <PasswordField
            id={passwordInputId}
            label="Облачный пароль 2FA"
            autoComplete="current-password"
            placeholder="Введите пароль"
            hint={passwordHint ? `Подсказка: ${passwordHint}` : undefined}
            value={password}
            onChange={(event) => {
              setPassword(event.target.value);
              if (validationError) setValidationError(null);
              if (submitError) setSubmitError(null);
            }}
            error={validationError}
            disabled={loading}
            className="text-base"
            {...({ ref: passwordInputRef } as Record<string, unknown>)}
          />

          <div className="flex flex-col gap-2">
            <Button
              type="submit"
              disabled={loading}
              className="h-11 min-h-11 w-full gap-2 rounded-button bg-action-primary text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            >
              {loading && (
                <Loader2
                  className="size-4 animate-spin motion-reduce:animate-none"
                  strokeWidth={2}
                  aria-hidden="true"
                />
              )}
              <span>{loading ? 'Загружаем каналы…' : 'Войти'}</span>
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={loading}
              onClick={() => void handleCancel()}
              className="h-11 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary hover:bg-surface-subtle"
            >
              Отменить
            </Button>
          </div>
        </form>
      )}

      {step === 'done' && completedSummary && (
        completedSummary.sessionLoggedOut ? (
          <InfoBanner
            tone="success"
            icon={<CheckCircle2 className="size-[18px]" strokeWidth={1.9} />}
            title="Список каналов загружен"
            description={
              <span className="tabular-nums">
                Найдено публичных каналов: {completedSummary.channelsCount}.
                {completedSummary.skippedCount > 0
                  ? ` Пропущено чатов и закрытых групп: ${completedSummary.skippedCount}.`
                  : ''}{' '}
                Временная сессия Telegram закрыта.
              </span>
            }
            action={
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={resetToPhone}
                className="h-10 min-h-10 rounded-input border-border-success bg-surface-elevated text-caption-semibold text-status-success hover:bg-surface-success"
              >
                Загрузить снова
              </Button>
            }
          />
        ) : (
          <InfoBanner
            tone="warning"
            title="Список каналов загружен, но сессия не закрылась"
            description={
              <span className="tabular-nums">
                Найдено публичных каналов: {completedSummary.channelsCount}.
                {completedSummary.skippedCount > 0
                  ? ` Пропущено чатов и закрытых групп: ${completedSummary.skippedCount}.`
                  : ''}{' '}
                Автоматически закрыть временную сессию не удалось — рекомендуем завершить её вручную в «Telegram → Настройки → Устройства».
              </span>
            }
            action={
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={resetToPhone}
                className="h-10 min-h-10 rounded-input border-border-warning bg-surface-elevated text-caption-semibold text-status-warning hover:bg-surface-warning"
              >
                Загрузить снова
              </Button>
            }
          />
        )
      )}
    </section>
  );
}
