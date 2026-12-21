import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Sparkles } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';
import { FormField } from '@/components/FormField/FormField';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { SegmentedControl } from '@/components/SegmentedControl/SegmentedControl';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { useAppDispatch, useAppSelector } from '@/store';
import { loadDigestSettingsThunk } from '@/store/digestsSlice';
import {
  selectDigestSettings,
  selectIsGuestMode,
  selectSourcesItems,
} from '@/store/selectors';
import { loadSourcesThunk } from '@/store/sourcesSlice';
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

function readRoutePeriod(state: unknown): PeriodKey | null {
  if (
    typeof state !== 'object' ||
    state === null ||
    !('period_hours' in state)
  ) {
    return null;
  }
  const value = state.period_hours;
  if (value === 168) {
    return '168';
  }
  if (value === 24) {
    return '24';
  }
  return null;
}

export function CreateDigestPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsGuestMode);
  const sources = useAppSelector(selectSourcesItems);
  const storedSettings = useAppSelector(selectDigestSettings);
  const routePeriod = readRoutePeriod(location.state);

  const [digestType, setDigestType] = useState<DigestType>('general');
  const [topic, setTopic] = useState('');
  const [topicError, setTopicError] = useState<string | null>(null);
  const [periodHours, setPeriodHours] = useState<PeriodKey>(
    routePeriod ?? (storedSettings?.period_hours === 168 ? '168' : '24'),
  );
  const [selectedSourceIds, setSelectedSourceIds] = useState<number[]>([]);
  const [selectionInitialized, setSelectionInitialized] = useState(false);
  const [sourcesSettled, setSourcesSettled] = useState(false);
  const [settingsSettled, setSettingsSettled] = useState(false);

  const sourcesReqRef = useRef<{ abort: () => void } | null>(null);
  const settingsReqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (isGuest) {
      return;
    }
    setSourcesSettled(false);
    setSettingsSettled(false);
    const sourcesPromise = dispatch(loadSourcesThunk());
    const settingsPromise = dispatch(loadDigestSettingsThunk());
    sourcesReqRef.current = sourcesPromise;
    settingsReqRef.current = settingsPromise;
    void sourcesPromise.then((action) => {
      if (!loadSourcesThunk.rejected.match(action) || !action.meta.aborted) {
        setSourcesSettled(true);
      }
    });
    void settingsPromise.then((action) => {
      if (
        !loadDigestSettingsThunk.rejected.match(action) ||
        !action.meta.aborted
      ) {
        setSettingsSettled(true);
      }
    });
    return () => {
      sourcesReqRef.current?.abort();
      settingsReqRef.current?.abort();
    };
  }, [dispatch, isGuest]);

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

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedTopic = topic.trim();
    if (digestType === 'topic' && !trimmedTopic) {
      setTopicError('Введите тему дайджеста');
      return;
    }
    setTopicError(null);

    const resolvedSourceIds =
      sources.length === 0 || selectedSourceIds.length === sources.length
        ? null
        : selectedSourceIds;

    navigate('/digests/generating', {
      state: {
        type: digestType,
        topic: digestType === 'topic' ? trimmedTopic : null,
        period_hours: Number(periodHours),
        max_items: storedSettings?.max_items ?? 15,
        source_ids: resolvedSourceIds,
      },
    });
  };

  if (isGuest) {
    return (
      <MobileShell>
        <TopBar
          variant="back"
          title="Новый дайджест"
          onBack={() => navigate('/digests')}
        />
        <main className="flex flex-1 flex-col justify-center p-4">
          <Card className="items-center gap-3 rounded-card border-action-primary-border bg-action-primary-soft p-6 text-center shadow-none">
            <span
              className="inline-flex size-12 items-center justify-center rounded-input border border-action-primary-border bg-surface-elevated text-action-primary"
              aria-hidden="true"
            >
              <Sparkles className="size-5" strokeWidth={1.8} />
            </span>
            <h2 className="m-0 text-h3 text-text-primary">
              Сборка дайджестов доступна в аккаунте
            </h2>
            <p className="m-0 max-w-[280px] text-body text-text-secondary">
              Создайте аккаунт, чтобы собирать общие и тематические выпуски по
              своим источникам.
            </p>
            <div className="flex w-full flex-col gap-2 pt-2">
              <Button
                type="button"
                className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
                onClick={() => navigate('/register')}
              >
                Создать аккаунт
              </Button>
              <Button
                type="button"
                variant="outline"
                className="h-12 min-h-11 w-full rounded-button border-border-default bg-surface-elevated text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
                onClick={() => navigate('/login')}
              >
                Войти
              </Button>
            </div>
          </Card>
        </main>
      </MobileShell>
    );
  }

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Новый дайджест"
        onBack={() => navigate('/digests')}
      />

      <main className="flex flex-1 flex-col p-4">
        <form onSubmit={handleSubmit} className="flex flex-1 flex-col gap-5" noValidate>
          <section className="flex flex-col gap-2">
            <span className="text-body-semibold text-text-primary">
              Тип дайджеста
            </span>
            <SegmentedControl
              ariaLabel="Тип дайджеста"
              options={TYPE_OPTIONS}
              value={digestType}
              onChange={(nextType) => {
                setDigestType(nextType);
                if (nextType === 'general') {
                  setTopicError(null);
                }
              }}
            />
          </section>

          {digestType === 'topic' && (
            <FormField
              label="Тема дайджеста"
              value={topic}
              onChange={(event) => {
                setTopic(event.target.value);
                if (topicError) setTopicError(null);
              }}
              placeholder="Например, PostgreSQL или фронтенд"
              error={topicError}
              maxLength={200}
            />
          )}

          <section className="flex flex-col gap-2">
            <span className="text-body-semibold text-text-primary">Период</span>
            <SegmentedControl
              ariaLabel="Период"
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

          <div className="mt-auto pt-2">
            <Button
              type="submit"
              className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
            >
              {digestType === 'topic'
                ? 'Собрать тематический дайджест'
                : 'Собрать дайджест'}
            </Button>
          </div>
        </form>
      </main>
    </MobileShell>
  );
}
