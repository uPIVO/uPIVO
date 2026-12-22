import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { Provider } from 'react-redux';
import { BrowserRouter } from 'react-router-dom';
import { logout as logoutRequest } from './api/authApi';
import { configureApiClient } from './api/client';
import { App } from './App';
import { store } from './store';
import { sessionExpired } from './store/authSlice';
import './index.css';

configureApiClient({
  onUnauthorized: () => {
    const wasGuest = store.getState().auth.session?.isGuest === true;
    store.dispatch(sessionExpired());
    if (wasGuest) {
      void logoutRequest().catch(() => {
        // Best-effort cookie cleanup after mid-use guest expiry
      });
    }
  },
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Provider store={store}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </Provider>
  </StrictMode>,
);
