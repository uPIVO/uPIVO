import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Link2, Power, RefreshCw } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { InfoBanner } from '@/components/InfoBanner/InfoBanner';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { DetailSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import {
  getGuestSourceLinks,
  updateGuestSourceLink,
} from '@/guest/guestSandboxHelpers';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  selectIsGuestMode,
  selectSourceCooldownUntil,
  selectSourcesItems,
  selectSourcesLoading,
} from '@/store/selectors';
import {
  checkSourceThunk,
  loadSourcesThunk,
  setSources,
  updateSourceThunk,
} from '@/store/sourcesSlice';
import { showToast } from '@/store/uiSlice';
import { formatFullDate, formatRelativeTime } from '@/utils/formatTime';
import { AddSourceSheet } from '../SourcesPage/AddSourceSheet';

export function BrokenSourcePage() {
  const { sourceId: sourceIdParam } = useParams<{ sourceId: string }>();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const sourceId = Number(sourceIdParam);
  const validId = Number.isInteger(sourceId) && sourceId !== 0;

  const isGuest = useAppSelector(selectIsGuestMode);
  const sources = useAppSelector(selectSourcesItems);
  const sourcesLoading = useAppSelector(selectSourcesLoading);
  const cooldownUntil = useAppSelector((state) =>
    validId ? selectSourceCooldownUntil(state, sourceId) : 0,
  );

  const [nowMs, setNowMs] = useState(() => Date.now());
  const [replaceOpen, setReplaceOpen] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [checking, setChecking] = useState(false);
  const [initialResolved, setInitialResolved] = useState(
    () => !validId || isGuest || sources.length > 0,
  );

  const reqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (!validId) {
      setInitialResolved(true);
      return;
    }
    if (isGuest) {
      dispatch(setSources(getGuestSourceLinks()));
      setInitialResolved(true);
      return;
    }
    if (sources.length > 0) {
      setInitialResolved(true);
      return;
    }
    const promise = dispatch(loadSourcesThunk());
    reqRef.current = promise;
    void promise.then((action) => {
      if (!loadSourcesThunk.rejected.match(action) || !action.meta.aborted) {
        setInitialResolved(true);
      }
    });
    return () => {
      reqRef.current?.abort();
    };
  }, [dispatch, isGuest, validId, sources.length]);

  const remainingSeconds = Math.max(
    0,
    Math.ceil((cooldownUntil - nowMs) / 1000),
  );

  useEffect(() => {
    if (cooldownUntil <= Date.now()) {
      return;
    }
    setNowMs(Date.now());
    const timer = window.setInterval(() => {
      const current = Date.now();
      setNowMs(current);
      if (current >= cooldownUntil) {
        window.clearInterval(timer);
      }
    }, 1000);
    return () => {
      window.clearInterval(timer);
    };
  }, [cooldownUntil]);

  const source = useMemo(
    () => sources.find((item) => item.source_id === sourceId) ?? null,
    [sources, sourceId],
  );

  const handleToggleEnabled = async () => {
    if (!source) return;
    const nextEnabled = !source.enabled;

    if (isGuest) {
      updateGuestSourceLink(source.source_id, { enabled: nextEnabled });
      dispatch(setSources(getGuestSourceLinks()));
      dispatch(
        showToast({
          message: nextEnabled ? 'Источник включён' : 'Источник отключён',
          tone: 'info',
        }),
      );
      return;
    }

    setToggling(true);
    try {
      const result = await dispatch(
        updateSourceThunk({
          sourceId: source.source_id,
          payload: { enabled: nextEnabled },
        }),
      );
      if (updateSourceThunk.fulfilled.match(result)) {
        dispatch(
          showToast({
            message: nextEnabled ? 'Источник включён' : 'Источник отключён',
            tone: 'info',
          }),
        );
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message: result.payload?.message ?? 'Не удалось обновить источник',
            tone: 'error',
          }),
        );
      }
    } finally {
      setToggling(false);
    }
  };

  const handleCheckAgain = async () => {
    if (!source) return;
    if (isGuest) {
      dispatch(
        showToast({
          message: 'Проверка источника доступна после создания аккаунта',
          tone: 'info',
        }),
      );
      return;
    }

    setChecking(true);
    try {
      const result = await dispatch(checkSourceThunk(source.source_id));
      if (checkSourceThunk.fulfilled.match(result)) {
        setNowMs(Date.now());
        dispatch(
          showToast({ message: 'Проверка источника запущена', tone: 'success' }),
        );
      } else if (!result.meta.aborted) {
        if (result.payload?.retryAfterSeconds) {
          setNowMs(Date.now());
        } else {
          dispatch(
            showToast({
              message:
                result.payload?.message ?? 'Не удалось проверить источник',
              tone: 'error',
            }),
          );
        }
      }
    } finally {
      setChecking(false);
    }
  };

  if (validId && !source && (sourcesLoading || !initialResolved)) {
    return (
      <MobileShell>
        <TopBar
          variant="back"
          title="Источник"
          onBack={() => navigate('/sources')}
        />
        <main className="flex flex-1 flex-col gap-4 p-4">
          <DetailSkeleton />
        </main>
      </MobileShell>
    );
  }

  if (!source) {
    return (
      <MobileShell>
        <TopBar
          variant="back"
          title="Источник"
          onBack={() => navigate('/sources')}
        />
        <main className="flex flex-1 flex-col justify-center p-4">
          <EmptyState
            variant="error"
            title="Источник не найден"
            description="Возможно, он был удалён из вашего списка."
            actionLabel="К списку источников"
            onAction={() => navigate('/sources')}
          />
        </main>
      </MobileShell>
    );
  }

  const lastSyncIso = source.last_synced_at ?? source.created_at;
  const lastSyncFormatted = formatFullDate(lastSyncIso);
  const lastSyncRelative = formatRelativeTime(lastSyncIso);

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title={source.name}
        onBack={() => navigate('/sources')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <Card className="gap-3 rounded-card border-border-danger bg-surface-danger p-4 shadow-none">
          <div className="flex items-start gap-2.5 text-status-danger">
            <AlertCircle
              className="mt-0.5 size-5 shrink-0"
              strokeWidth={1.9}
              aria-hidden="true"
            />
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <h2 className="m-0 text-h3 text-status-danger">Причина сбоя</h2>
              <p className="m-0 text-body text-text-primary">
                {source.error_reason ??
                  'Не удалось получить публикации из этого источника.'}
              </p>
            </div>
          </div>

          <div className="flex flex-col gap-0.5 border-t border-border-danger pt-3 text-caption text-text-secondary">
            <span className="break-all">{source.canonical_url}</span>
            <span>
              Последняя синхронизация: {lastSyncRelative}
              {lastSyncFormatted ? ` (${lastSyncFormatted})` : ''}
            </span>
          </div>
        </Card>

        {remainingSeconds > 0 && (
          <InfoBanner
            tone="warning"
            title="Слишком частые проверки"
            description={`Повторить проверку можно через ${remainingSeconds} сек.`}
          />
        )}

        <div className="flex flex-col gap-2.5 pt-1">
          <Button
            type="button"
            disabled={checking || remainingSeconds > 0}
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed disabled:opacity-60"
            onClick={() => {
              void handleCheckAgain();
            }}
          >
            <RefreshCw className="size-[18px]" strokeWidth={1.9} aria-hidden="true" />
            <span>
              {remainingSeconds > 0
                ? `Повторить через ${remainingSeconds} сек`
                : checking
                  ? 'Проверяем…'
                  : 'Проверить снова'}
            </span>
          </Button>

          <Button
            type="button"
            variant="outline"
            className="h-[52px] min-h-11 w-full rounded-button border-border-default bg-surface-elevated px-6 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
            onClick={() => setReplaceOpen(true)}
          >
            <Link2 className="size-[18px]" strokeWidth={1.8} aria-hidden="true" />
            <span>Заменить ссылку</span>
          </Button>

          <Button
            type="button"
            variant="outline"
            disabled={toggling}
            className="h-[52px] min-h-11 w-full rounded-button border-border-default bg-surface-elevated px-6 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
            onClick={() => {
              void handleToggleEnabled();
            }}
          >
            <Power className="size-[18px]" strokeWidth={1.8} aria-hidden="true" />
            <span>
              {source.enabled ? 'Отключить источник' : 'Включить источник'}
            </span>
          </Button>
        </div>
      </main>

      <AddSourceSheet
        open={replaceOpen}
        onClose={() => setReplaceOpen(false)}
        isGuest={isGuest}
        mode="replace"
        sourceIdToReplace={source.source_id}
        initialUrl={source.canonical_url}
        initialName={source.name}
        onSuccess={(updated, meta) => {
          if (isGuest) {
            dispatch(setSources(getGuestSourceLinks()));
          }
          const isReenable = meta?.action === 'reenable';
          dispatch(
            showToast({
              message: isReenable ? 'Источник включён' : 'Ссылка обновлена',
              tone: 'success',
            }),
          );
          if (!isReenable && updated.source_id !== source.source_id) {
            navigate('/sources', { replace: true });
          }
        }}
      />
    </MobileShell>
  );
}
