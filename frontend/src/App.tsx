import type { ReactElement } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { Toast } from './components/Toast/Toast';
import { BreakdownPage } from './pages/BreakdownPage/BreakdownPage';
import { FeedPage } from './pages/FeedPage/FeedPage';
import { LoginPage } from './pages/LoginPage/LoginPage';
import { ReaderPage } from './pages/ReaderPage/ReaderPage';
import { WelcomePage } from './pages/WelcomePage/WelcomePage';
import { useAppSelector } from './store';
import { selectAuthSession } from './store/selectors';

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
