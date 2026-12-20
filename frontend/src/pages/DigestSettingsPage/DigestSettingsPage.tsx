import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FormField } from '@/components/FormField/FormField';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { SegmentedControl } from '@/components/SegmentedControl/SegmentedControl';
import { StepperRow } from '@/components/StepperRow/StepperRow';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import {
  getGuestDigestSettingsResponse,
  getGuestSourceLinks,
  saveGuestDigestSettings,
} from '@/guest/guestSandboxHelpers';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  loadDigestSettingsThunk,
  saveDigestSettingsThunk,
  setDigestSettings,
} from '@/store/digestsSlice';
import {
  selectDigestSettings,
  selectIsGuestMode,
  selectSourcesItems,
} from '@/store/selectors';
import { loadSourcesThunk, setSources } from '@/store/sourcesSlice';
import { showToast } from '@/store/uiSlice';
import type { DigestType } from '@/types/api';
import { SourceSelectionCard } from '../DigestsPage/SourceSelectionCard';

type PeriodKey = '24' | '168';

const TYPE_OPTIONS = [
  { value: 'general', label: 'Общий' },
  { value: 'topic', label: 'По теме' },
] as const;

const PERIOD_OPTIONS = [
  { value: '24', label: 'Сегодня' },
  { value: '168', label: 'За неделю' },
] as const;

const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$/;

export function DigestSettingsPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsGuestMode);
  const storedSettings = useAppSelector(selectDigestSettings);
  const sources = useAppSelector(selectSourcesItems);

  const [defaultType, setDefaultType] = useState<DigestType>(
    storedSettings?.default_type ?? 'general',
  );
  const [periodHours, setPeriodHours] = useState<PeriodKey>(
    storedSettings?.period_hours === 168 ? '168' : '24',
  );
  const [scheduleTime, setScheduleTime] = useState<string>(
    storedSettings?.schedule_time ?? '20:00',
  );
  const [maxItems, setMaxItems] = useState<number>(
    storedSettings?.max_items ?? 15,
  );
  const [selectedSourceIds, setSelectedSourceIds] = useState<number[]>([]);
  const [selectionInitialized, setSelectionInitialized] = useState(false);
  const [sourcesSettled, setSourcesSettled] = useState(false);
  const [settingsSettled, setSettingsSettled] = useState(false);
  const [timeError, setTimeError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const settingsReqRef = useRef<{ abort: () => void } | null>(null);
  const sourcesReqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (isGuest) {
      dispatch(setDigestSettings(getGuestDigestSettingsResponse()));
      dispatch(setSources(getGuestSourceLinks()));
      setSettingsSettled(true);
      setSourcesSettled(true);
      return;
    }

    setSettingsSettled(false);
    setSourcesSettled(false);
    const settingsPromise = dispatch(loadDigestSettingsThunk());
    const sourcesPromise = dispatch(loadSourcesThunk());
    settingsReqRef.current = settingsPromise;
    sourcesReqRef.current = sourcesPromise;
    void settingsPromise.then((action) => {
      if (
        !loadDigestSettingsThunk.rejected.match(action) ||
        !action.meta.aborted
      ) {
        setSettingsSettled(true);
      }
    });
    void sourcesPromise.then((action) => {
      if (!loadSourcesThunk.rejected.match(action) || !action.meta.aborted) {
        setSourcesSettled(true);
      }
    });
    return () => {
      settingsReqRef.current?.abort();
      sourcesReqRef.current?.abort();
    };
  }, [dispatch, isGuest]);

  useEffect(() => {
    if (!storedSettings) {
      return;
    }
    setDefaultType(storedSettings.default_type ?? 'general');
    setPeriodHours(storedSettings.period_hours === 168 ? '168' : '24');
    setScheduleTime(storedSettings.schedule_time ?? '20:00');
    setMaxItems(
      Math.min(100, Math.max(5, storedSettings.max_items || 15)),
    );
  }, [storedSettings]);

  useEffect(() => {
    if (selectionInitialized || !sourcesSettled || !settingsSettled) {
      return;
    }
    if (storedSettings?.source_ids && storedSettings.source_ids.length > 0) {
      const validIds = new Set(sources.map((src) => src.source_id));
      setSelectedSourceIds(
        storedSettings.source_ids.filter((id) => validIds.has(id)),
      );
    } else {
      setSelectedSourceIds(
        sources.filter((src) => src.enabled).map((src) => src.source_id),
      );
    }
    setSelectionInitialized(true);
  }, [sources, storedSettings, selectionInitialized, sourcesSettled, settingsSettled]);

  const handleSubmit = async () => {
    const trimmedTime = scheduleTime.trim();
    if (!TIME_PATTERN.test(trimmedTime)) {
      setTimeError('Укажите время в формате ЧЧ:ММ (от 00:00 до 23:59)');
      return;
    }
    setTimeError(null);

    const parsedPeriod = Number(periodHours);
    const resolvedSourceIds =
      sources.length === 0 || selectedSourceIds.length === sources.length
        ? null
        : selectedSourceIds;

    if (isGuest) {
      const saved = saveGuestDigestSettings({
        defaultType,
        periodHours: parsedPeriod,
        maxItems,
        scheduleTime: trimmedTime,
        sourceIds: resolvedSourceIds,
      });
      dispatch(setDigestSettings(saved));
      dispatch(
        showToast({ message: 'Настройки дайджеста сохранены', tone: 'success' }),
      );
      navigate('/digests');
      return;
    }

    setSaving(true);
    try {
      const result = await dispatch(
        saveDigestSettingsThunk({
          default_type: defaultType,
          period_hours: parsedPeriod,
          max_items: maxItems,
          schedule_time: trimmedTime,
          source_ids: resolvedSourceIds,
        }),
      );
      if (saveDigestSettingsThunk.fulfilled.match(result)) {
        navigate('/digests/generating', {
          state: {
            type: defaultType,
            period_hours: parsedPeriod,
            max_items: maxItems,
            source_ids: resolvedSourceIds,
            topic: null,
          },
        });
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message: result.payload ?? 'Не удалось сохранить настройки',
            tone: 'error',
          }),
        );
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Настройки дайджеста"
        onBack={() => navigate('/digests')}
      />

      <main className="flex flex-1 flex-col gap-5 p-4">
        <section className="flex flex-col gap-2">
          <span className="text-body-semibold text-text-primary">
            Тип публикаций
          </span>
          <SegmentedControl
            ariaLabel="Тип публикаций"
            options={TYPE_OPTIONS}
            value={defaultType}
            onChange={setDefaultType}
          />
        </section>

        <section className="flex flex-col gap-2">
          <span className="text-body-semibold text-text-primary">
            Период публикаций
          </span>
          <SegmentedControl
            ariaLabel="Период публикаций"
            options={PERIOD_OPTIONS}
            value={periodHours}
            onChange={setPeriodHours}
          />
        </section>

        <SourceSelectionCard
          sources={sources}
          selectedIds={selectedSourceIds}
          onChange={setSelectedSourceIds}
        />

        <FormField
          label="Расписание автосборки"
          type="time"
          value={scheduleTime}
          onChange={(event) => {
            setScheduleTime(event.target.value);
            if (timeError) setTimeError(null);
          }}
          error={timeError}
          hint="Время ежедневного выпуска в формате ЧЧ:ММ"
        />

        <StepperRow
          label="Максимум публикаций"
          description="От 5 до 100 материалов в одном выпуске"
          value={maxItems}
          min={5}
          max={100}
          step={5}
          onChange={setMaxItems}
        />

        <div className="mt-auto pt-2">
          <Button
            type="button"
            disabled={saving}
            className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            onClick={() => {
              void handleSubmit();
            }}
          >
            {saving ? 'Сохраняем…' : 'Сохранить и собрать'}
          </Button>
        </div>
      </main>
    </MobileShell>
  );
}
