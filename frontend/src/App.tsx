import { useCallback, useEffect, useRef, useState, type ReactElement } from 'react';
import { Loader2, WifiOff } from 'lucide-react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { completeOAuthImport } from './api/sourceImportApi';
import { MobileShell } from './components/MobileShell/MobileShell';
import { Toast } from './components/Toast/Toast';
import { Button } from './components/ui/button';
import { Card } from './components/ui/card';
import { isDemoModeActive } from './guest/guestStorage';
import { AboutPage } from './pages/AboutPage/AboutPage';
import { AppSettingsPage } from './pages/AppSettingsPage/AppSettingsPage';
import { BreakdownPage } from './pages/BreakdownPage/BreakdownPage';
import { BrokenSourcePage } from './pages/BrokenSourcePage/BrokenSourcePage';
import { ChangePasswordPage } from './pages/ChangePasswordPage/ChangePasswordPage';
import { CreateDigestPage } from './pages/CreateDigestPage/CreateDigestPage';
import { DigestDetailPage } from './pages/DigestDetailPage/DigestDetailPage';
import { DigestGeneratingPage } from './pages/DigestGeneratingPage/DigestGeneratingPage';
import { DigestSettingsPage } from './pages/DigestSettingsPage/DigestSettingsPage';
import { DigestsPage } from './pages/DigestsPage/DigestsPage';
import { DocumentsPage } from './pages/DocumentsPage/DocumentsPage';
import { EditInterestsPage } from './pages/EditInterestsPage/EditInterestsPage';
import { FavoritesPage } from './pages/FavoritesPage/FavoritesPage';
import { FeedPage } from './pages/FeedPage/FeedPage';
import { FolderDetailPage } from './pages/FolderDetailPage/FolderDetailPage';
import { InterestsPage } from './pages/InterestsPage/InterestsPage';
import { LoginPage } from './pages/LoginPage/LoginPage';
import { OAuthCallbackPage } from './pages/OAuthCallbackPage/OAuthCallbackPage';
import { OnboardingInterestsPage } from './pages/OnboardingInterestsPage/OnboardingInterestsPage';
import { OnboardingSourcesPage } from './pages/OnboardingSourcesPage/OnboardingSourcesPage';
import { ProfilePage } from './pages/ProfilePage/ProfilePage';
import { ReaderPage } from './pages/ReaderPage/ReaderPage';
import { RegisterPage } from './pages/RegisterPage/RegisterPage';
import { SessionExpiredPage } from './pages/SessionExpiredPage/SessionExpiredPage';
import { SourcesPage } from './pages/SourcesPage/SourcesPage';
import { WelcomePage } from './pages/WelcomePage/WelcomePage';
import { useAppDispatch, useAppSelector } from './store';
import { checkSessionThunk } from './store/authSlice';
import {
  selectAuthInitError,
  selectAuthInitStatus,
  selectAuthMode,
  selectAuthSession,
  selectFontSizePx,
  selectSessionExpiredFlag,
} from './store/selectors';

function BootErrorView({
  initError,
  onRetry,
}: {
  initError: string | null;
  onRetry: () => void;
}) {
  return (
    <MobileShell>
      <main className="flex flex-1 flex-col items-center justify-center px-6">
        <Card
          role="alert"
          className="w-full items-center gap-3 rounded-card border-border-default bg-surface-card p-6 text-center shadow-none"
        >
          <WifiOff
            className="size-6 text-text-secondary"
            strokeWidth={1.8}
            aria-hidden="true"
          />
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
            onClick={onRetry}
          >
            Повторить
          </Button>
        </Card>
      </main>
    </MobileShell>
  );
}

function RequireSessionOrDemo({
  children,
  onRetrySession,
}: {
  children: ReactElement;
  onRetrySession: () => void;
}) {
  const session = useAppSelector(selectAuthSession);
  const mode = useAppSelector(selectAuthMode);
  const initStatus = useAppSelector(selectAuthInitStatus);
  const initError = useAppSelector(selectAuthInitError);
  const sessionExpiredFlag = useAppSelector(selectSessionExpiredFlag);

  if (!session && mode !== 'demo') {
    if (sessionExpiredFlag) {
      return <Navigate to="/session-expired" replace />;
    }
    if (initStatus === 'error') {
      return <BootErrorView initError={initError} onRetry={onRetrySession} />;
    }
    return <Navigate to="/" replace />;
  }
  return children;
}

function RequireRegisteredOnly({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  const sessionExpiredFlag = useAppSelector(selectSessionExpiredFlag);
  if (!session) {
    if (sessionExpiredFlag) {
      return <Navigate to="/session-expired" replace />;
    }
    return <Navigate to="/login" replace />;
  }
  if (session.isGuest) {
    return <Navigate to="/profile" replace />;
  }
  return children;
}

function WelcomeGuard({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  const mode = useAppSelector(selectAuthMode);
  if (session || mode === 'demo' || isDemoModeActive()) {
    return <Navigate to="/feed" replace />;
  }
  return children;
}

function UnauthenticatedOnly({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  if (session && !session.isGuest) {
    return <Navigate to="/feed" replace />;
  }
  return children;
}

function RegisterRouteGuard({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  const [enteredRegistered] = useState(
    () => session !== null && !session.isGuest,
  );
  if (enteredRegistered && session && !session.isGuest) {
    return <Navigate to="/feed" replace />;
  }
  return children;
}

export function App() {
  const dispatch = useAppDispatch();
  const initStatus = useAppSelector(selectAuthInitStatus);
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
          path="/oauth/callback/:platform"
          element={
            <OAuthCallbackPage
              completeOAuth={(platform, payload) =>
                completeOAuthImport(platform, payload)
              }
            />
          }
        />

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
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <FeedPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/item/:id"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <BreakdownPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/item/:id/source_reader"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <ReaderPage />
            </RequireSessionOrDemo>
          }
        />

        <Route
          path="/digests"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <DigestsPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/digests/settings"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <DigestSettingsPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/digests/create"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <CreateDigestPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/digests/generating"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <DigestGeneratingPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/digests/:id"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <DigestDetailPage />
            </RequireSessionOrDemo>
          }
        />

        <Route
          path="/favorites"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <FavoritesPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/favorites/folders/:folderId"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <FolderDetailPage />
            </RequireSessionOrDemo>
          }
        />

        <Route
          path="/sources"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <SourcesPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/sources/:sourceId/broken"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <BrokenSourcePage />
            </RequireSessionOrDemo>
          }
        />

        <Route
          path="/interests"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <InterestsPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/interests/edit"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <EditInterestsPage />
            </RequireSessionOrDemo>
          }
        />

        <Route
          path="/profile"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <ProfilePage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/settings"
          element={
            <RequireSessionOrDemo onRetrySession={runSessionCheck}>
              <AppSettingsPage />
            </RequireSessionOrDemo>
          }
        />
        <Route
          path="/settings/password"
          element={
            <RequireRegisteredOnly>
              <ChangePasswordPage />
            </RequireRegisteredOnly>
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
