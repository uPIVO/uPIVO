import { useCallback, useEffect, useRef, useState, type ReactElement } from 'react';
import { Loader2, WifiOff } from 'lucide-react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { MobileShell } from './components/MobileShell/MobileShell';
import { Toast } from './components/Toast/Toast';
import { Button } from './components/ui/button';
import { Card } from './components/ui/card';
import { isGuestOnboarded } from './guest/guestStorage';
import { AboutPage } from './pages/AboutPage/AboutPage';
import { AppSettingsPage } from './pages/AppSettingsPage/AppSettingsPage';
import { BreakdownPage } from './pages/BreakdownPage/BreakdownPage';
import { ChangePasswordPage } from './pages/ChangePasswordPage/ChangePasswordPage';
import { DocumentsPage } from './pages/DocumentsPage/DocumentsPage';
import { FeedPage } from './pages/FeedPage/FeedPage';
import { LoginPage } from './pages/LoginPage/LoginPage';
import { OnboardingInterestsPage } from './pages/OnboardingInterestsPage/OnboardingInterestsPage';
import { OnboardingSourcesPage } from './pages/OnboardingSourcesPage/OnboardingSourcesPage';
import { PlaceholderPage } from './pages/PlaceholderPage/PlaceholderPage';
import { ProfilePage } from './pages/ProfilePage/ProfilePage';
import { ReaderPage } from './pages/ReaderPage/ReaderPage';
import { RegisterPage } from './pages/RegisterPage/RegisterPage';
import { SessionExpiredPage } from './pages/SessionExpiredPage/SessionExpiredPage';
import { WelcomePage } from './pages/WelcomePage/WelcomePage';
import { useAppDispatch, useAppSelector } from './store';
import { checkSessionThunk } from './store/authSlice';
import {
  selectAuthInitError,
  selectAuthInitStatus,
  selectAuthMode,
  selectAuthSession,
  selectFontSizePx,
} from './store/selectors';

function RequireSessionOrGuest({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  const mode = useAppSelector(selectAuthMode);
  if (!session && mode !== 'guest') {
    return <Navigate to="/login" replace />;
  }
  return children;
}

function RequireAuthOnly({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  if (!session) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

function WelcomeGuard({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  const mode = useAppSelector(selectAuthMode);
  if (session || mode === 'guest' || isGuestOnboarded()) {
    return <Navigate to="/feed" replace />;
  }
  return children;
}

function UnauthenticatedOnly({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  if (session) {
    return <Navigate to="/feed" replace />;
  }
  return children;
}

function RegisterRouteGuard({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  const [enteredAuthenticated] = useState(() => session !== null);
  if (enteredAuthenticated && session) {
    return <Navigate to="/feed" replace />;
  }
  return children;
}

export function App() {
  const dispatch = useAppDispatch();
  const initStatus = useAppSelector(selectAuthInitStatus);
  const initError = useAppSelector(selectAuthInitError);
  const fontSizePx = useAppSelector(selectFontSizePx);
  const initRequestRef = useRef<{ abort: () => void } | null>(null);

  useEffect(() => {
    document.documentElement.style.setProperty(
      '--reading-font-size',
      `${fontSizePx}px`,
    );
  }, [fontSizePx]);

  const runSessionCheck = useCallback(() => {
    const promise = dispatch(checkSessionThunk());
    initRequestRef.current = promise;
    return promise;
  }, [dispatch]);

  useEffect(() => {
    const promise = runSessionCheck();
    return () => {
      promise.abort();
      if (initRequestRef.current === promise) {
        initRequestRef.current = null;
      }
    };
  }, [runSessionCheck]);

  useEffect(() => {
    return () => {
      initRequestRef.current?.abort();
      initRequestRef.current = null;
    };
  }, []);

  if (initStatus === 'idle' || initStatus === 'loading') {
    return (
      <>
        <MobileShell>
          <main
            className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center"
            role="status"
            aria-live="polite"
          >
            <Loader2
              className="size-6 animate-spin text-text-muted"
              aria-hidden="true"
            />
            <p className="m-0 text-body text-text-muted">Проверяем сессию…</p>
          </main>
        </MobileShell>
        <Toast />
      </>
    );
  }

  if (initStatus === 'error') {
    return (
      <>
        <MobileShell>
          <main className="flex flex-1 flex-col items-center justify-center px-6">
            <Card
              role="alert"
              className="w-full items-center gap-3 rounded-card border-border-default bg-surface-card p-6 text-center shadow-none"
            >
              <span
                className="inline-flex size-11 items-center justify-center rounded-input border border-border-default bg-surface-elevated text-text-secondary"
                aria-hidden="true"
              >
                <WifiOff className="size-5" strokeWidth={1.8} />
              </span>
              <h1 className="m-0 text-h3 text-text-primary">
                Не удалось подключиться к серверу
              </h1>
              <p className="m-0 max-w-[280px] text-body text-text-secondary">
                {initError ??
                  'Проверьте подключение к интернету и попробуйте ещё раз.'}
              </p>
              <Button
                type="button"
                className="h-[52px] min-h-11 w-full rounded-button bg-action-primary px-6 text-body-semibold text-text-on-action hover:bg-action-primary-pressed"
                onClick={() => {
                  runSessionCheck();
                }}
              >
                Повторить
              </Button>
            </Card>
          </main>
        </MobileShell>
        <Toast />
      </>
    );
  }

  return (
    <>
      <Routes>
        <Route
          path="/"
          element={
            <WelcomeGuard>
              <WelcomePage />
            </WelcomeGuard>
          }
        />
        <Route
          path="/login"
          element={
            <UnauthenticatedOnly>
              <LoginPage />
            </UnauthenticatedOnly>
          }
        />
        <Route
          path="/register"
          element={
            <RegisterRouteGuard>
              <RegisterPage />
            </RegisterRouteGuard>
          }
        />
        <Route path="/session-expired" element={<SessionExpiredPage />} />

        <Route
          path="/onboarding/sources"
          element={<OnboardingSourcesPage />}
        />
        <Route
          path="/onboarding/interests"
          element={<OnboardingInterestsPage />}
        />

        <Route
          path="/feed"
          element={
            <RequireSessionOrGuest>
              <FeedPage />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/item/:id"
          element={
            <RequireSessionOrGuest>
              <BreakdownPage />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/item/:id/source_reader"
          element={
            <RequireSessionOrGuest>
              <ReaderPage />
            </RequireSessionOrGuest>
          }
        />

        <Route
          path="/digests"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage
                title="Дайджесты"
                showBack={false}
                showTabBar
              />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/digests/settings"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage
                title="Настройки дайджеста"
                backTo="/digests"
              />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/digests/create"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage
                title="Новый дайджест"
                backTo="/digests"
              />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/digests/generating"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage
                title="Собираем дайджест"
                backTo="/digests"
              />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/digests/:id"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage title="Дайджест" backTo="/digests" />
            </RequireSessionOrGuest>
          }
        />

        <Route
          path="/favorites"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage
                title="Избранное"
                showBack={false}
                showTabBar
              />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/favorites/folders/:folderId"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage title="Папка" backTo="/favorites" />
            </RequireSessionOrGuest>
          }
        />

        <Route
          path="/sources"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage title="Мои источники" backTo="/profile" />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/sources/:sourceId/broken"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage
                title="Проблема с источником"
                backTo="/sources"
              />
            </RequireSessionOrGuest>
          }
        />

        <Route
          path="/interests"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage title="Мои интересы" backTo="/profile" />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/interests/edit"
          element={
            <RequireSessionOrGuest>
              <PlaceholderPage
                title="Редактирование интересов"
                backTo="/interests"
              />
            </RequireSessionOrGuest>
          }
        />

        <Route
          path="/profile"
          element={
            <RequireSessionOrGuest>
              <ProfilePage />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/settings"
          element={
            <RequireSessionOrGuest>
              <AppSettingsPage />
            </RequireSessionOrGuest>
          }
        />
        <Route
          path="/settings/password"
          element={
            <RequireAuthOnly>
              <ChangePasswordPage />
            </RequireAuthOnly>
          }
        />
        <Route path="/about" element={<AboutPage />} />
        <Route path="/documents" element={<DocumentsPage />} />

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <Toast />
    </>
  );
}

export default App;
