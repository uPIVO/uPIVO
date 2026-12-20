import { useEffect } from 'react';
import { ChevronRight, Clock } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { StepperRow } from '@/components/StepperRow/StepperRow';
import { TopBar } from '@/components/TopBar/TopBar';
import { Card } from '@/components/ui/card';
import {
  loadGuestState,
  MAX_FONT_SIZE_PX,
  MIN_FONT_SIZE_PX,
} from '@/guest/guestStorage';
import { useAppDispatch, useAppSelector } from '@/store';
import { loadDigestSettingsThunk } from '@/store/digestsSlice';
import {
  selectAuthSession,
  selectDigestSettings,
  selectFontSizePx,
} from '@/store/selectors';
import { setFontSizePx } from '@/store/uiSlice';

function formatScheduleLabel(periodHours: number, scheduleTime: string): string {
  const periodLabel = periodHours >= 168 ? 'Раз в неделю' : 'Каждый день';
  return `${periodLabel}, ${scheduleTime}`;
}

export function AppSettingsPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const session = useAppSelector(selectAuthSession);
  const fontSizePx = useAppSelector(selectFontSizePx);
  const authDigestSettings = useAppSelector(selectDigestSettings);
  const isGuest = !session;

  useEffect(() => {
    if (isGuest || authDigestSettings) {
      return;
    }
    const promise = dispatch(loadDigestSettingsThunk());
    return () => {
      promise.abort();
    };
  }, [authDigestSettings, dispatch, isGuest]);

  const effectiveSettings = isGuest
    ? loadGuestState().digestSettings
    : authDigestSettings
      ? {
          periodHours: authDigestSettings.period_hours,
          scheduleTime: authDigestSettings.schedule_time,
        }
      : {
          periodHours: 24,
          scheduleTime: '20:00',
        };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Настройки приложения"
        onBack={() => navigate('/profile')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <section className="flex flex-col gap-2" aria-label="Чтение">
          <StepperRow
            label="Размер шрифта"
            description="Применяется к тексту материалов"
            value={fontSizePx}
            min={MIN_FONT_SIZE_PX}
            max={MAX_FONT_SIZE_PX}
            step={1}
            unit="px"
            onChange={(nextSize) => {
              dispatch(setFontSizePx(nextSize));
            }}
          />

          <Card className="gap-1.5 rounded-card border-border-default bg-surface-card p-4 shadow-none">
            <span className="text-caption-medium text-text-muted">
              Пример текста
            </span>
            <p
              className="m-0 leading-relaxed text-text-primary"
              style={{ fontSize: `${fontSizePx}px` }}
            >
              Так будет выглядеть текст в полном разборе материала и
              дайджесте.
            </p>
          </Card>
        </section>

        <section className="flex flex-col gap-2" aria-label="Дайджест">
          <button
            type="button"
            onClick={() => navigate('/digests/settings')}
            className="flex min-h-14 w-full items-center gap-3 rounded-card border border-border-default bg-surface-card px-4 py-3 text-left transition-colors hover:border-border-strong active:bg-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-border-focus"
          >
            <Clock
              className="size-[18px] shrink-0 text-text-secondary"
              strokeWidth={1.8}
              aria-hidden="true"
            />
            <span className="min-w-0 flex-1 whitespace-normal leading-tight text-body-medium text-text-primary">
              Расписание дайджеста
            </span>
            <span className="shrink-0 text-ui text-text-muted tabular-nums">
              {formatScheduleLabel(
                effectiveSettings.periodHours,
                effectiveSettings.scheduleTime,
              )}
            </span>
            <ChevronRight
              className="size-4 shrink-0 text-text-muted"
              strokeWidth={1.8}
              aria-hidden="true"
            />
          </button>
        </section>
      </main>
    </MobileShell>
  );
}
