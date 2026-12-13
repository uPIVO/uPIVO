import { useCallback, useEffect, useRef, type ReactElement } from 'react';
import { Loader2, WifiOff } from 'lucide-react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { MobileShell } from './components/MobileShell/MobileShell';
import { Toast } from './components/Toast/Toast';
import { Button } from './components/ui/button';
import { Card } from './components/ui/card';
import { BreakdownPage } from './pages/BreakdownPage/BreakdownPage';
import { FeedPage } from './pages/FeedPage/FeedPage';
import { LoginPage } from './pages/LoginPage/LoginPage';
import { ReaderPage } from './pages/ReaderPage/ReaderPage';
import { WelcomePage } from './pages/WelcomePage/WelcomePage';
import { useAppDispatch, useAppSelector } from './store';
import { checkSessionThunk } from './store/authSlice';
import {
  selectAuthInitError,
  selectAuthInitStatus,
  selectAuthSession,
} from './store/selectors';

function RequireAuth({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  if (!session) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

function GuestOnly({ children }: { children: ReactElement }) {
  const session = useAppSelector(selectAuthSession);
  if (session) {
    return <Navigate to="/feed" replace />;
  }
  return children;
}

export function App() {
  const dispatch = useAppDispatch();
  const initStatus = useAppSelector(selectAuthInitStatus);
  const initError = useAppSelector(selectAuthInitError);
  const initRequestRef = useRef<{ abort: () => void } | null>(null);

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
              className="size-6 animate-spin text-muted-foreground"
              aria-hidden="true"
            />
            <p className="m-0 text-sm leading-5 text-muted-foreground">
              Проверяем сессию…
            </p>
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
              className="w-full items-center gap-3 rounded-card border-border bg-card p-6 text-center shadow-none"
            >
              <span
                className="inline-flex size-11 items-center justify-center rounded-[10px] bg-secondary text-zinc-600"
                aria-hidden="true"
              >
                <WifiOff className="size-5" strokeWidth={1.8} />
              </span>
              <h1 className="m-0 text-base leading-6 font-semibold text-foreground">
                Не удалось подключиться к серверу
              </h1>
              <p className="m-0 max-w-[280px] text-sm leading-5 font-normal text-zinc-600">
                {initError ??
                  'Проверьте подключение к интернету и попробуйте ещё раз.'}
              </p>
              <Button
                type="button"
                className="h-[52px] min-h-11 w-full rounded-button px-6 text-sm leading-5 font-semibold"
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
            <GuestOnly>
              <WelcomePage />
            </GuestOnly>
          }
        />
        <Route
          path="/login"
          element={
            <GuestOnly>
              <LoginPage />
            </GuestOnly>
          }
        />
        <Route
          path="/feed"
          element={
            <RequireAuth>
              <FeedPage />
            </RequireAuth>
          }
        />
        <Route
          path="/item/:id"
          element={
            <RequireAuth>
              <BreakdownPage />
            </RequireAuth>
          }
        />
        <Route
          path="/item/:id/source_reader"
          element={
            <RequireAuth>
              <ReaderPage />
            </RequireAuth>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <Toast />
    </>
  );
}

export default App;
