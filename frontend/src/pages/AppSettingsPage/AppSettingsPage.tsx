import { useEffect } from 'react';
import { Clock } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { SettingsRow } from '@/components/ListRow/ListRow';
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
          <SettingsRow
            title="Расписание дайджеста"
            subtitle={formatScheduleLabel(
              effectiveSettings.periodHours,
              effectiveSettings.scheduleTime,
            )}
            leftIcon={<Clock className="size-[18px]" strokeWidth={1.8} />}
            showChevron
            onClick={() => navigate('/digests/settings')}
          />
        </section>
      </main>
    </MobileShell>
  );
}
