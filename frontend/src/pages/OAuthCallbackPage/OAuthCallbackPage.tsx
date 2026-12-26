import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Loader2, ShieldAlert } from 'lucide-react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import type {
  AccountImportPlatform,
  OAuthCompleteRequest,
  OAuthCompleteResponse,
  OAuthReturnTo,
} from '@/types/api';

const ALLOWED_PLATFORMS = new Set<AccountImportPlatform>(['youtube', 'reddit']);
const ALLOWED_RETURN_PATHS = new Set<OAuthReturnTo>([
  '/onboarding/sources',
  '/sources',
]);
const OAUTH_RETURN_TO_STORAGE_KEY = 'upivo_oauth_return_to';

const PLATFORM_LABELS: Record<AccountImportPlatform, string> = {
  youtube: 'YouTube',
  reddit: 'Reddit',
};

function isAccountImportPlatform(value: string | undefined): value is AccountImportPlatform {
  return value !== undefined && ALLOWED_PLATFORMS.has(value as AccountImportPlatform);
}

function getSafeReturnTo(
  candidate: string | null | undefined,
  fallback: OAuthReturnTo,
): OAuthReturnTo {
  if (candidate && ALLOWED_RETURN_PATHS.has(candidate as OAuthReturnTo)) {
    return candidate as OAuthReturnTo;
  }
  return fallback;
}

function readStoredReturnTo(fallback: OAuthReturnTo): OAuthReturnTo {
  try {
    const stored = window.sessionStorage.getItem(OAUTH_RETURN_TO_STORAGE_KEY);
    return getSafeReturnTo(stored, fallback);
  } catch {
    return fallback;
  }
}

function clearStoredReturnTo(): void {
  try {
    window.sessionStorage.removeItem(OAUTH_RETURN_TO_STORAGE_KEY);
  } catch {
    // Storage may be unavailable in restricted contexts.
  }
}

export interface OAuthCallbackPageProps {
  completeOAuth?: (
    platform: AccountImportPlatform,
    payload: OAuthCompleteRequest,
  ) => Promise<OAuthCompleteResponse>;
  fallbackReturnTo?: OAuthReturnTo;
}

type CallbackViewState =
  | { kind: 'loading' }
  | { kind: 'cancelled' }
  | { kind: 'error'; message: string };

export function OAuthCallbackPage({
  completeOAuth,
  fallbackReturnTo = '/sources',
}: OAuthCallbackPageProps) {
  const { platform: rawPlatform } = useParams<{ platform?: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const didStartRef = useRef(false);
  const [safeFallbackReturnTo] = useState<OAuthReturnTo>(() =>
    readStoredReturnTo(fallbackReturnTo),
  );

  const platform = isAccountImportPlatform(rawPlatform) ? rawPlatform : null;
  const oauthError = searchParams.get('error');
  const code = searchParams.get('code');
  const state = searchParams.get('state');

  const [viewState, setViewState] = useState<CallbackViewState>(() => {
    if (oauthError) {
      return { kind: 'cancelled' };
    }
    if (!platform) {
      return {
        kind: 'error',
        message: 'Неизвестная платформа для подключения. Вернитесь к списку источников.',
      };
    }
    if (!code || !state) {
      return {
        kind: 'error',
        message: 'Не удалось завершить подключение: отсутствуют параметры авторизации.',
      };
    }
    return { kind: 'loading' };
  });

  useEffect(() => {
    if (didStartRef.current) {
      return;
    }

    if (oauthError) {
      didStartRef.current = true;
      clearStoredReturnTo();
      navigate(`${safeFallbackReturnTo}?oauth_cancelled=1`, { replace: true });
      return;
    }

    if (!platform || !code || !state) {
      return;
    }
    didStartRef.current = true;

    if (!completeOAuth) {
      setViewState({
        kind: 'error',
        message: `Не удалось получить подписки с ${PLATFORM_LABELS[platform]}. Попробуйте через пару минут или воспользуйтесь поиском.`,
      });
      return;
    }

    let cancelled = false;
    setViewState({ kind: 'loading' });

    void completeOAuth(platform, { code, state })
      .then((res) => {
        if (cancelled) return;
        const safeReturnTo = getSafeReturnTo(res.return_to, safeFallbackReturnTo);
        const query = new URLSearchParams({
          import_session: res.import_session_id,
          platform,
        });
        clearStoredReturnTo();
        navigate(`${safeReturnTo}?${query.toString()}`, { replace: true });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const message =
          err instanceof Error && err.message.trim().length > 0
            ? err.message
            : `Не удалось получить подписки с ${PLATFORM_LABELS[platform]}. Попробуйте через пару минут или воспользуйтесь поиском.`;
        setViewState({ kind: 'error', message });
      });

    return () => {
      cancelled = true;
    };
  }, [code, completeOAuth, navigate, oauthError, platform, safeFallbackReturnTo, state]);

  const pageTitle = platform
    ? `Подключение ${PLATFORM_LABELS[platform]}`
    : 'Подключение аккаунта';

  const handleReturn = () => {
    clearStoredReturnTo();
    navigate(safeFallbackReturnTo, { replace: true });
  };

  return (
    <MobileShell>
      <TopBar variant="main" title={pageTitle} />
      <main className="flex flex-1 flex-col justify-center p-4">
        {viewState.kind === 'loading' && (
          <section
            role="status"
            aria-live="polite"
            aria-label="Загрузка подписок"
            className="flex flex-col items-center gap-4 rounded-card border border-border-default bg-surface-card p-6 text-center"
          >
            <span className="flex size-12 items-center justify-center rounded-full border border-action-primary-border bg-action-primary-soft text-action-primary">
              <Loader2
                className="size-6 animate-spin motion-reduce:animate-none"
                strokeWidth={2}
                aria-hidden="true"
              />
            </span>
            <div className="flex flex-col gap-1">
              <h1 className="m-0 text-body-semibold text-text-primary">
                Загружаем ваши подписки…
              </h1>
              <p className="m-0 text-ui leading-[19px] text-text-secondary">
                {platform
                  ? `Получаем список публичных подписок ${PLATFORM_LABELS[platform]}. Токен доступа не сохраняется.`
                  : 'Получаем список публичных подписок. Токен доступа не сохраняется.'}
              </p>
            </div>
            <div className="flex w-full flex-col gap-2 pt-1" aria-hidden="true">
              <div className="flex items-center gap-3 rounded-input border border-border-default bg-surface-elevated p-3">
                <Skeleton className="size-8 shrink-0 rounded-full" />
                <div className="flex flex-1 flex-col gap-1.5">
                  <Skeleton className="h-3.5 w-3/5 rounded" />
                  <Skeleton className="h-3 w-2/5 rounded" />
                </div>
              </div>
              <div className="flex items-center gap-3 rounded-input border border-border-default bg-surface-elevated p-3">
                <Skeleton className="size-8 shrink-0 rounded-full" />
                <div className="flex flex-1 flex-col gap-1.5">
                  <Skeleton className="h-3.5 w-2/3 rounded" />
                  <Skeleton className="h-3 w-1/3 rounded" />
                </div>
              </div>
            </div>
          </section>
        )}

        {viewState.kind === 'cancelled' && (
          <EmptyState
            variant="sources"
            title="Подключение отменено"
            description="Подключение отменено. Вы можете выбрать каналы через поиск или подборки."
            actionLabel="Вернуться к источникам"
            onAction={handleReturn}
            icon={
              <ArrowLeft
                className="size-5 text-text-secondary"
                strokeWidth={1.8}
              />
            }
          />
        )}

        {viewState.kind === 'error' && (
          <div className="flex flex-col gap-3">
            <EmptyState
              variant="error"
              title="Не удалось подключить аккаунт"
              description={viewState.message}
              icon={
                <ShieldAlert
                  className="size-5 text-status-danger"
                  strokeWidth={1.8}
                />
              }
            />
            <Button
              type="button"
              onClick={handleReturn}
              className="h-11 min-h-11 w-full rounded-button bg-action-primary text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            >
              Вернуться к источникам
            </Button>
          </div>
        )}
      </main>
    </MobileShell>
  );
}
