import { useEffect, useState } from 'react';
import {
  Info,
  KeyRound,
  Library,
  LogOut,
  SlidersVertical,
  Tag,
  Trash2,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { BottomTabBar } from '@/components/BottomTabBar/BottomTabBar';
import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { MoreMenuRow, SettingsRow } from '@/components/ListRow/ListRow';
import { MobileShell } from '@/components/MobileShell/MobileShell';
import { TopBar } from '@/components/TopBar/TopBar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { loadGuestState } from '@/guest/guestStorage';
import { useAppDispatch, useAppSelector } from '@/store';
import {
  deleteAccountThunk,
  exitDemoMode,
  logout,
  logoutThunk,
} from '@/store/authSlice';
import { loadInterestsThunk } from '@/store/interestsSlice';
import {
  selectAuthSession,
  selectInterestsItems,
  selectIsDemoMode,
  selectIsLiveGuest,
  selectSourcesItems,
} from '@/store/selectors';
import { loadSourcesThunk } from '@/store/sourcesSlice';
import { showToast } from '@/store/uiSlice';

function getInitials(email: string): string {
  const local = email.split('@')[0] ?? '';
  const parts = local.split(/[._-]+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return local.slice(0, 2).toUpperCase() || 'U';
}

export function ProfilePage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const session = useAppSelector(selectAuthSession);
  const isDemo = useAppSelector(selectIsDemoMode);
  const isLiveGuest = useAppSelector(selectIsLiveGuest);
  const authSources = useAppSelector(selectSourcesItems);
  const authInterests = useAppSelector(selectInterestsItems);

  const [demoCounts] = useState(() => {
    const guest = loadGuestState();
    return {
      sources: guest.sources.length,
      interests: guest.interests.length,
    };
  });

  const [logoutOpen, setLogoutOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [actionLoading, setActionLoading] = useState(false);

  useEffect(() => {
    if (isDemo || !session) {
      return;
    }
    const sourcesPromise = dispatch(loadSourcesThunk());
    const interestsPromise = dispatch(loadInterestsThunk());
    return () => {
      sourcesPromise.abort();
      interestsPromise.abort();
    };
  }, [dispatch, isDemo, session]);

  const sourcesCount = isDemo ? demoCounts.sources : authSources.length;
  const interestsCount = isDemo ? demoCounts.interests : authInterests.length;

  const handleConfirmLogout = async () => {
    setActionLoading(true);
    try {
      const result = await dispatch(logoutThunk());
      if (logoutThunk.rejected.match(result)) {
        dispatch(logout());
      }
      setLogoutOpen(false);
      navigate('/', { replace: true });
    } finally {
      setActionLoading(false);
    }
  };

  const handleConfirmDelete = async () => {
    setActionLoading(true);
    try {
      const result = await dispatch(deleteAccountThunk());
      if (deleteAccountThunk.fulfilled.match(result)) {
        setDeleteOpen(false);
        dispatch(
          showToast({
            message: isLiveGuest ? 'Гостевые данные сброшены' : 'Аккаунт удалён',
            tone: 'info',
          }),
        );
        navigate('/', { replace: true });
      } else if (!result.meta.aborted) {
        dispatch(
          showToast({
            message:
              result.payload ??
              (isLiveGuest
                ? 'Не удалось сбросить гостевые данные'
                : 'Не удалось удалить аккаунт'),
            tone: 'error',
          }),
        );
      }
    } finally {
      setActionLoading(false);
    }
  };

  const topBarTitle = isDemo
    ? 'Профиль (демо)'
    : isLiveGuest
      ? 'Профиль (гость)'
      : 'Профиль';

  return (
    <MobileShell>
      <TopBar variant="main" title={topBarTitle} />

      <main className="flex flex-1 flex-col gap-4 p-4">
        {isDemo ? (
          <Card className="gap-3 rounded-card border-action-primary-border bg-action-primary-soft p-4 shadow-none">
            <div className="flex flex-col gap-1">
              <h2 className="m-0 text-h3 text-text-primary">Демо-режим</h2>
              <p className="m-0 text-body text-text-secondary">
                Показаны примеры публикаций и дайджестов. Настройте свои
                источники для живой ленты или создайте аккаунт.
              </p>
            </div>
            <div className="flex flex-col gap-2 pt-1">
              <Button
                type="button"
                className="h-12 min-h-11 w-full rounded-button bg-action-primary px-4 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
                onClick={() => {
                  navigate('/onboarding/sources');
                }}
              >
                Настроить свои источники
              </Button>
              <Button
                type="button"
                variant="outline"
                className="h-12 min-h-11 w-full rounded-button border-border-default bg-surface-elevated px-4 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
                onClick={() => navigate('/register')}
              >
                Создать аккаунт
              </Button>
              <Button
                type="button"
                variant="outline"
                className="h-12 min-h-11 w-full rounded-button border-border-default bg-surface-elevated px-4 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
                onClick={() => navigate('/login')}
              >
                Войти
              </Button>
            </div>
          </Card>
        ) : isLiveGuest ? (
          <Card className="gap-3 rounded-card border-action-primary-border bg-action-primary-soft p-4 shadow-none">
            <div className="flex flex-col gap-1">
              <h2 className="m-0 text-h3 text-text-primary">
                Сохраните свою ленту
              </h2>
              <p className="m-0 text-body text-text-secondary">
                Создайте аккаунт, чтобы сохранить источники, темы, закладки и
                дайджесты и открыть их на любом устройстве.
              </p>
            </div>
            <div className="flex flex-col gap-2 pt-1">
              <Button
                type="button"
                className="h-12 min-h-11 w-full rounded-button bg-action-primary px-4 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
                onClick={() => navigate('/register')}
              >
                Создать аккаунт
              </Button>
              <Button
                type="button"
                variant="outline"
                className="h-12 min-h-11 w-full rounded-button border-border-default bg-surface-elevated px-4 text-body-semibold text-text-primary shadow-none hover:bg-surface-subtle"
                onClick={() => navigate('/login')}
              >
                Войти
              </Button>
            </div>
          </Card>
        ) : (
          <Card className="flex-row items-center gap-3.5 rounded-card border-border-default bg-surface-card p-4 shadow-card">
            <span
              className="inline-flex size-12 shrink-0 items-center justify-center rounded-full bg-action-primary-soft text-h3 text-action-primary"
              aria-hidden="true"
            >
              {getInitials(session?.email ?? '')}
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className="truncate text-h3 text-text-primary">
                {session?.email ?? 'Аккаунт Upivo'}
              </span>
              <span className="text-caption text-text-muted">
                Аккаунт Upivo
              </span>
            </div>
          </Card>
        )}

        <section className="flex flex-col gap-2" aria-label="Разделы">
          <MoreMenuRow
            title="Источники"
            subtitle={
              isDemo
                ? 'Локально сохранённые каналы'
                : sourcesCount > 0
                  ? `${sourcesCount} подключено`
                  : 'Добавьте каналы и блоги'
            }
            leftIcon={<Library className="size-[18px]" strokeWidth={1.8} />}
            rightSlot={
              <span className="inline-flex min-w-6 items-center justify-center rounded-full border border-border-default bg-surface-elevated px-2 py-0.5 text-caption-medium text-text-secondary tabular-nums">
                {sourcesCount}
              </span>
            }
            showChevron
            onClick={() => navigate('/sources')}
          />
          <MoreMenuRow
            title="Интересы"
            subtitle={
              isDemo
                ? 'Локальный список тем'
                : interestsCount > 0
                  ? `${interestsCount} тем в списке`
                  : 'Укажите интересные темы'
            }
            leftIcon={<Tag className="size-[18px]" strokeWidth={1.8} />}
            rightSlot={
              <span className="inline-flex min-w-6 items-center justify-center rounded-full border border-border-default bg-surface-elevated px-2 py-0.5 text-caption-medium text-text-secondary tabular-nums">
                {interestsCount}
              </span>
            }
            showChevron
            onClick={() => navigate('/interests')}
          />
          <MoreMenuRow
            title="Настройки приложения"
            subtitle="Размер шрифта и расписание дайджеста"
            leftIcon={<SlidersVertical className="size-[18px]" strokeWidth={1.8} />}
            showChevron
            onClick={() => navigate('/settings')}
          />
          <MoreMenuRow
            title="О проекте Upivo"
            subtitle="Версия, поддержка и документы"
            leftIcon={<Info className="size-[18px]" strokeWidth={1.8} />}
            showChevron
            onClick={() => navigate('/about')}
          />
        </section>

        {isDemo ? (
          <section className="flex flex-col gap-2 pt-1" aria-label="Демо-режим">
            <SettingsRow
              title="Выйти из демо-режима"
              leftIcon={<LogOut className="size-[18px]" strokeWidth={1.8} />}
              onClick={() => {
                dispatch(exitDemoMode());
                navigate('/', { replace: true });
              }}
            />
          </section>
        ) : isLiveGuest ? (
          <section className="flex flex-col gap-2 pt-1" aria-label="Гостевой режим">
            <SettingsRow
              title="Выйти и сбросить гостевые данные"
              subtitle="Временные данные будут удалены"
              leftIcon={<Trash2 className="size-[18px]" strokeWidth={1.8} />}
              destructive
              onClick={() => setDeleteOpen(true)}
            />
          </section>
        ) : (
          <section className="flex flex-col gap-2 pt-1" aria-label="Аккаунт">
            <SettingsRow
              title="Сменить пароль"
              leftIcon={<KeyRound className="size-[18px]" strokeWidth={1.8} />}
              showChevron
              onClick={() => navigate('/settings/password')}
            />
            <SettingsRow
              title="Выйти из аккаунта"
              leftIcon={<LogOut className="size-[18px]" strokeWidth={1.8} />}
              onClick={() => setLogoutOpen(true)}
            />
            <SettingsRow
              title="Удалить аккаунт"
              subtitle="Все данные и настройки будут удалены"
              leftIcon={<Trash2 className="size-[18px]" strokeWidth={1.8} />}
              destructive
              onClick={() => setDeleteOpen(true)}
            />
          </section>
        )}
      </main>

      <BottomTabBar />

      <ConfirmDialog
        open={logoutOpen}
        title="Выйти из аккаунта?"
        description="Вы всегда сможете вернуться по адресу электронной почты и паролю."
        confirmLabel="Выйти"
        cancelLabel="Отмена"
        loading={actionLoading}
        onConfirm={() => {
          void handleConfirmLogout();
        }}
        onCancel={() => setLogoutOpen(false)}
      />

      <ConfirmDialog
        open={deleteOpen}
        title={isLiveGuest ? 'Сбросить гостевые данные?' : 'Удалить аккаунт?'}
        description={
          isLiveGuest
            ? 'Временные источники, темы, закладки, папки и дайджесты будут удалены без возможности восстановления. Чтобы сохранить их, сначала создайте аккаунт.'
            : 'Это действие нельзя отменить. Ваш аккаунт, источники, интересы, избранное и дайджесты будут удалены.'
        }
        confirmLabel={isLiveGuest ? 'Сбросить и выйти' : 'Удалить аккаунт'}
        cancelLabel="Отмена"
        variant="destructive"
        loading={actionLoading}
        onConfirm={() => {
          void handleConfirmDelete();
        }}
        onCancel={() => setDeleteOpen(false)}
      />
    </MobileShell>
  );
}
