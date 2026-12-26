import { StrictMode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { store } from '@/store';
import { OAuthCallbackPage } from '../OAuthCallbackPage';
import type { OAuthCompleteResponse } from '@/types/api';

function LocationEcho({ testId }: { testId: string }) {
  const location = useLocation();
  return (
    <div data-testid={testId}>
      {location.pathname}
      {location.search}
    </div>
  );
}

function renderCallback(
  initialEntry: string,
  props: Parameters<typeof OAuthCallbackPage>[0] = {},
) {
  return render(
    <Provider store={store}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route
            path="/oauth/callback/:platform"
            element={<OAuthCallbackPage {...props} />}
          />
          <Route
            path="/sources"
            element={<LocationEcho testId="sources-page" />}
          />
          <Route
            path="/onboarding/sources"
            element={<LocationEcho testId="onboarding-sources-page" />}
          />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );
}

describe('OAuthCallbackPage', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it('redirects access_denied to /onboarding/sources?oauth_cancelled=1 when stored in sessionStorage', async () => {
    const completeOAuth = vi.fn();
    window.sessionStorage.setItem('upivo_oauth_return_to', '/onboarding/sources');

    renderCallback('/oauth/callback/youtube?error=access_denied', {
      completeOAuth,
    });

    expect(completeOAuth).not.toHaveBeenCalled();
    const target = await screen.findByTestId('onboarding-sources-page');
    expect(target).toHaveTextContent('/onboarding/sources?oauth_cancelled=1');
    expect(window.sessionStorage.getItem('upivo_oauth_return_to')).toBeNull();
  });

  it('redirects access_denied to /sources?oauth_cancelled=1 by default or when stored value is invalid', async () => {
    const completeOAuth = vi.fn();
    window.sessionStorage.setItem('upivo_oauth_return_to', 'https://evil.example');

    renderCallback('/oauth/callback/youtube?error=access_denied', {
      completeOAuth,
    });

    expect(completeOAuth).not.toHaveBeenCalled();
    const target = await screen.findByTestId('sources-page');
    expect(target).toHaveTextContent('/sources?oauth_cancelled=1');
    expect(window.sessionStorage.getItem('upivo_oauth_return_to')).toBeNull();
  });

  it('exchanges code + state and redirects to return_to with import_session and platform', async () => {
    const completeOAuth = vi.fn().mockResolvedValue({
      import_session_id: 'sess-789',
      return_to: '/onboarding/sources',
    } satisfies OAuthCompleteResponse);

    renderCallback('/oauth/callback/reddit?code=abc123&state=nonce456', {
      completeOAuth,
    });

    expect(screen.getByRole('status', { name: 'Загрузка подписок' })).toBeInTheDocument();

    await waitFor(() => {
      expect(completeOAuth).toHaveBeenCalledTimes(1);
      expect(completeOAuth).toHaveBeenCalledWith('reddit', {
        code: 'abc123',
        state: 'nonce456',
      });
    });

    expect(await screen.findByTestId('onboarding-sources-page')).toBeInTheDocument();
  });

  it('shows error state and return button when server exchange fails', async () => {
    const completeOAuth = vi
      .fn()
      .mockRejectedValue(new Error('Не удалось получить подписки с YouTube. Попробуйте позже.'));

    renderCallback('/oauth/callback/youtube?code=bad&state=st1', {
      completeOAuth,
    });

    expect(
      await screen.findByText('Не удалось получить подписки с YouTube. Попробуйте позже.'),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', { name: 'Вернуться к источникам' }),
    );
    expect(screen.getByTestId('sources-page')).toBeInTheDocument();
  });

  it('preserves /onboarding/sources return_to under React StrictMode', async () => {
    const completeOAuth = vi.fn();
    window.sessionStorage.setItem('upivo_oauth_return_to', '/onboarding/sources');

    render(
      <StrictMode>
        <Provider store={store}>
          <MemoryRouter initialEntries={['/oauth/callback/youtube?error=access_denied']}>
            <Routes>
              <Route
                path="/oauth/callback/:platform"
                element={<OAuthCallbackPage completeOAuth={completeOAuth} />}
              />
              <Route
                path="/sources"
                element={<LocationEcho testId="sources-page" />}
              />
              <Route
                path="/onboarding/sources"
                element={<LocationEcho testId="onboarding-sources-page" />}
              />
            </Routes>
          </MemoryRouter>
        </Provider>
      </StrictMode>,
    );

    const target = await screen.findByTestId('onboarding-sources-page');
    expect(target).toHaveTextContent('/onboarding/sources?oauth_cancelled=1');
    expect(window.sessionStorage.getItem('upivo_oauth_return_to')).toBeNull();
  });
});
