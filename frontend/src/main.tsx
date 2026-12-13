import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { Provider } from 'react-redux';
import { BrowserRouter } from 'react-router-dom';
import { configureApiClient } from './api/client';
import { App } from './App';
import { store } from './store';
import { sessionExpired } from './store/authSlice';
import './index.css';
import './styles/global.scss';

configureApiClient({
  getToken: () => store.getState().auth.session?.token ?? null,
  onUnauthorized: () => {
    store.dispatch(sessionExpired());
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
