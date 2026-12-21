import { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { CardSkeleton, RowSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { useAppDispatch, useAppSelector } from '@/store';
import { generateDigestThunk } from '@/store/digestsSlice';
import { selectIsGuestMode } from '@/store/selectors';
import type { DigestType } from '@/types/api';

interface GenerationParams {
  type: DigestType;
  topic?: string | null;
  period_hours: number;
  max_items?: number | null;
  source_ids?: number[] | null;
}

function parseLocationParams(rawState: unknown): GenerationParams {
  if (typeof rawState !== 'object' || rawState === null) {
    return { type: 'general', period_hours: 24 };
  }
  const obj = rawState as Record<string, unknown>;
  return {
    type: obj.type === 'topic' ? 'topic' : 'general',
    topic: typeof obj.topic === 'string' ? obj.topic : null,
    period_hours:
      typeof obj.period_hours === 'number' && obj.period_hours > 0
        ? obj.period_hours
        : 24,
    max_items:
      typeof obj.max_items === 'number' && obj.max_items > 0
        ? obj.max_items
        : undefined,
    source_ids: Array.isArray(obj.source_ids)
      ? obj.source_ids.filter((id): id is number => typeof id === 'number')
      : null,
  };
}

type GeneratingViewState = 'loading' | 'empty' | 'error';

export function DigestGeneratingPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const dispatch = useAppDispatch();
  const isGuest = useAppSelector(selectIsGuestMode);

  const [params, setParams] = useState<GenerationParams>(() =>
    parseLocationParams(location.state),
  );
  const [viewState, setViewState] = useState<GeneratingViewState>('loading');
  const [errorMessage, setErrorMessage] = useState<string>(
    'Не удалось собрать дайджест. Попробуйте ещё раз.',
  );

  const requestRef = useRef<{ abort: () => void } | null>(null);

  const runGeneration = useCallback(
    (targetParams: GenerationParams) => {
      requestRef.current?.abort();
      setViewState('loading');
      setErrorMessage('Не удалось собрать дайджест. Попробуйте ещё раз.');

      const promise = dispatch(
        generateDigestThunk({
          type: targetParams.type,
          topic: targetParams.topic ?? null,
          period_hours: targetParams.period_hours,
          max_items: targetParams.max_items ?? undefined,
          source_ids: targetParams.source_ids ?? null,
        }),
      );
      requestRef.current = promise;

      void promise.then((action) => {
        if (generateDigestThunk.fulfilled.match(action)) {
          if (action.payload.items_count > 0) {
            navigate(`/digests/${action.payload.id}`, { replace: true });
          } else {
            setViewState('empty');
          }
          return;
        }
        if (!action.meta.aborted) {
          setErrorMessage(
            action.payload ?? 'Не удалось собрать дайджест. Попробуйте ещё раз.',
          );
          setViewState('error');
        }
      });
    },
    [dispatch, navigate],
  );

  useEffect(() => {
    if (isGuest) {
      navigate('/digests', { replace: true });
      return;
    }
    runGeneration(params);
    return () => {
      requestRef.current?.abort();
      requestRef.current = null;
    };
  }, [isGuest, params, runGeneration, navigate]);

  const handleRetryForWeek = () => {
    setParams((prev) => ({ ...prev, period_hours: 168 }));
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Сборка дайджеста"
        onBack={() => navigate('/digests')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        {viewState === 'loading' && (
          <div className="flex flex-1 flex-col gap-4" role="status" aria-live="polite">
            <div className="flex flex-col gap-1 pt-1">
              <h2 className="m-0 text-h2 text-text-primary">
                Собираем дайджест…
              </h2>
              <p className="m-0 text-body text-text-secondary">
                Отбираем публикации из выбранных источников и готовим сводку.
              </p>
            </div>
            <RowSkeleton />
            <RowSkeleton />
            <CardSkeleton />
            <div className="mt-auto pt-2">
              <Button
                type="button"
                variant="outline"
                className="h-[52px] min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
                onClick={() => navigate('/digests')}
              >
                Вернуться к дайджестам
              </Button>
            </div>
          </div>
        )}

        {viewState === 'empty' && (
          <div className="flex flex-1 flex-col justify-center gap-3">
            <EmptyState
              variant="digests"
              title="За сегодня нового нет"
              description="За выбранный период подходящих публикаций не нашлось. Попробуйте расширить окно до недели."
              actionLabel="Собрать за неделю"
              onAction={handleRetryForWeek}
            />
            <Button
              type="button"
              variant="outline"
              className="h-12 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
              onClick={() => navigate('/digests/create')}
            >
              Изменить период или источники
            </Button>
          </div>
        )}

        {viewState === 'error' && (
          <div className="flex flex-1 flex-col justify-center gap-3">
            <EmptyState
              variant="error"
              title="Ошибка генерации"
              description={errorMessage}
              actionLabel="Попробовать снова"
              onAction={() => runGeneration(params)}
            />
            <Button
              type="button"
              variant="outline"
              className="h-12 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
              onClick={() => navigate('/digests/create')}
            >
              Изменить период или источники
            </Button>
          </div>
        )}
      </main>
    </MobileShell>
  );
}
