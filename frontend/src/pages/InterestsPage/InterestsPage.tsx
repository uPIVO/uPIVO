import { useEffect, useMemo, useRef, useState } from 'react';
import { Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState/EmptyState';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { SearchBar } from '@/components/SearchBar/SearchBar';
import { RowSkeleton } from '@/components/Skeleton/Skeleton';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { getGuestInterestResponses } from '@/guest/guestSandboxHelpers';
import { useAppDispatch, useAppSelector } from '@/store';
import { loadInterestsThunk, setInterests } from '@/store/interestsSlice';
import {
  selectInterestsError,
  selectInterestsItems,
  selectInterestsLoading,
  selectIsGuestMode,
} from '@/store/selectors';

export function InterestsPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();

  const isGuest = useAppSelector(selectIsGuestMode);
  const interests = useAppSelector(selectInterestsItems);
  const loading = useAppSelector(selectInterestsLoading);
  const error = useAppSelector(selectInterestsError);

  const [query, setQuery] = useState('');
  const reqRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    if (isGuest) {
      dispatch(setInterests(getGuestInterestResponses()));
      return;
    }

    reqRef.current = dispatch(loadInterestsThunk());
    return () => {
      reqRef.current?.abort();
    };
  }, [dispatch, isGuest]);

  const normalizedQuery = query.trim().toLowerCase();

  const filteredInterests = useMemo(() => {
    if (!normalizedQuery) return interests;
    return interests.filter((item) =>
      item.text.toLowerCase().includes(normalizedQuery),
    );
  }, [interests, normalizedQuery]);

  const handleRetry = () => {
    reqRef.current?.abort();
    reqRef.current = dispatch(loadInterestsThunk());
  };

  return (
    <MobileShell>
      <TopBar
        variant="back"
        title="Мои интересы"
        onBack={() => navigate('/profile')}
      />

      <main className="flex flex-1 flex-col gap-4 p-4">
        <SearchBar
          value={query}
          onChange={setQuery}
          placeholder="Поиск по интересам"
          ariaLabel="Поиск по интересам"
        />

        {loading && interests.length === 0 ? (
          <div className="flex flex-col gap-2.5">
            <RowSkeleton />
            <RowSkeleton />
            <RowSkeleton />
          </div>
        ) : error && interests.length === 0 ? (
          <EmptyState
            variant="error"
            title="Не удалось загрузить интересы"
            description={error}
            actionLabel="Повторить"
            onAction={handleRetry}
          />
        ) : interests.length === 0 ? (
          <EmptyState
            variant="empty"
            icon={<Sparkles className="size-5 text-action-primary" strokeWidth={1.8} />}
            title="Список интересов пуст"
            description="Добавьте темы, чтобы лента и дайджесты лучше учитывали ваши предпочтения."
            actionLabel="Добавить тему"
            onAction={() => navigate('/interests/edit')}
          />
        ) : (
          <>
            <h2 className="m-0 text-h3 text-text-primary">
              Мои интересы ({filteredInterests.length})
            </h2>

            {filteredInterests.length === 0 ? (
              <EmptyState
                variant="search"
                title="Ничего не найдено"
                description="Попробуйте другой запрос или очистите поиск."
                actionLabel="Сбросить поиск"
                onAction={() => setQuery('')}
              />
            ) : (
              <ul className="m-0 flex list-none flex-col gap-2 p-0">
                {filteredInterests.map((item) => (
                  <li
                    key={item.id}
                    className="flex min-h-12 items-center rounded-card border border-border-default bg-surface-card px-4 py-3 text-body-medium text-text-primary"
                  >
                    <span className="min-w-0 flex-1 break-words">
                      {item.text}
                    </span>
                  </li>
                ))}
              </ul>
            )}

            <div className="mt-auto pt-2">
              <Button
                type="button"
                className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
                onClick={() => navigate('/interests/edit')}
              >
                Изменить интересы
              </Button>
            </div>
          </>
        )}
      </main>
    </MobileShell>
  );
}
