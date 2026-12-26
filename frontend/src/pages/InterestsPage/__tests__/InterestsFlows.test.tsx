import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import { Toast } from '@/components/Toast/Toast';
import { EditInterestsPage } from '@/pages/EditInterestsPage/EditInterestsPage';
import { InterestsPage } from '@/pages/InterestsPage/InterestsPage';
import { createAppStore } from '@/store';
import { loginThunk } from '@/store/authSlice';
import { axiosHttpError, axiosResponse } from '@/test/httpMock';

function createAuthedStore() {
  const store = createAppStore();
  store.dispatch({
    type: loginThunk.fulfilled.type,
    payload: { userId: 5, email: 'user@example.com' },
  });
  return store;
}

const EXISTING_INTERESTS = [
  { id: 1, user_id: 5, text: 'TypeScript', created_at: '', updated_at: null },
  { id: 2, user_id: 5, text: 'PostgreSQL', created_at: '', updated_at: null },
];

describe('Interests and EditInterests flows', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('searches interests on InterestsPage and displays count', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockResolvedValue(
      axiosResponse(EXISTING_INTERESTS),
    );

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/interests']}>
          <Routes>
            <Route path="/interests" element={<InterestsPage />} />
          </Routes>
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('Мои интересы (2)')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Поиск по интересам'), 'post');
    expect(screen.getByText('Мои интересы (1)')).toBeInTheDocument();
    expect(screen.getByText('PostgreSQL')).toBeInTheDocument();
    expect(screen.queryByText('TypeScript')).toBeNull();
  });

  it('rejects duplicate interests case-insensitively and confirms unsaved exit', async () => {
    const user = userEvent.setup();
    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.method === 'GET' && config.url === '/api/users/5/interests') {
        return Promise.resolve(axiosResponse(EXISTING_INTERESTS));
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/interests/edit']}>
          <Routes>
            <Route path="/interests/edit" element={<EditInterestsPage />} />
            <Route path="/interests" element={<div>INTERESTS_LIST</div>} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('TypeScript')).toBeInTheDocument();

    // Case-insensitive duplicate check
    await user.type(screen.getByLabelText('Новая тема'), 'typescript');
    await user.click(screen.getByRole('button', { name: 'Добавить интерес' }));
    expect(
      screen.getByText('Эта тема уже есть в вашем списке'),
    ).toBeInTheDocument();

    // Add valid topic so form becomes dirty
    const input = screen.getByLabelText('Новая тема');
    await user.clear(input);
    await user.type(input, 'Rust');
    await user.click(screen.getByRole('button', { name: 'Добавить интерес' }));
    expect(screen.getByText('Rust')).toBeInTheDocument();

    // Try navigating back -> opens Выход без сохранения dialog
    await user.click(screen.getByRole('button', { name: 'Назад' }));
    const dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText('Выход без сохранения')).toBeInTheDocument();

    // Escape dismisses dialog without leaving the page
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(screen.getByText('Rust')).toBeInTheDocument();

    // Reopen and choose Не сохранять -> navigates away
    await user.click(screen.getByRole('button', { name: 'Назад' }));
    const dialog2 = screen.getByRole('alertdialog');
    await user.click(
      within(dialog2).getByRole('button', { name: 'Не сохранять' }),
    );
    expect(await screen.findByText('INTERESTS_LIST')).toBeInTheDocument();
  });

  it('sends single PUT /api/users/{id}/interests and retries cleanly on transient 500 error', async () => {
    const user = userEvent.setup();
    const calls: Array<{ method: string; url: string; data?: unknown }> = [];
    let putFailedOnce = false;

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      const method = (config.method ?? 'GET').toUpperCase();
      const url = config.url ?? '';
      calls.push({ method, url, data: config.data });

      if (method === 'GET' && url === '/api/users/5/interests') {
        return Promise.resolve(axiosResponse(EXISTING_INTERESTS));
      }
      if (method === 'PUT' && url === '/api/users/5/interests') {
        if (!putFailedOnce) {
          putFailedOnce = true;
          return Promise.reject(
            axiosHttpError({ detail: 'Временная ошибка' }, 500),
          );
        }
        return Promise.resolve(
          axiosResponse({
            interests: [
              { id: 2, user_id: 5, text: 'PostgreSQL', created_at: '', updated_at: null },
              { id: 10, user_id: 5, text: 'Go', created_at: '', updated_at: null },
              { id: 11, user_id: 5, text: 'Rust', created_at: '', updated_at: null },
            ],
            recalculation: {
              status: 'queued',
              generation: 1,
              total_units: 10,
              processed_units: 0,
              failed_units: 0,
              retry_after_seconds: null,
              message: 'Интересы сохранены — подстраиваем ленту под новые темы…',
              updated_at: '2026-12-26T12:00:00Z',
            },
          }),
        );
      }
      return Promise.resolve(axiosResponse([]));
    });

    const store = createAuthedStore();
    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/interests/edit']}>
          <Routes>
            <Route path="/interests/edit" element={<EditInterestsPage />} />
            <Route path="/interests" element={<div>INTERESTS_LIST</div>} />
          </Routes>
          <Toast />
        </MemoryRouter>
      </Provider>,
    );

    expect(await screen.findByText('TypeScript')).toBeInTheDocument();

    // Remove TypeScript (id=1), add Go and Rust
    await user.click(
      screen.getByRole('button', { name: 'Удалить интерес TypeScript' }),
    );
    const input = screen.getByLabelText('Новая тема');
    await user.type(input, 'Go');
    await user.click(screen.getByRole('button', { name: 'Добавить интерес' }));
    await user.type(input, 'Rust');
    await user.click(screen.getByRole('button', { name: 'Добавить интерес' }));

    // First save fails with 500 -> stays on page with error toast and draft intact
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByText('Временная ошибка')).toBeInTheDocument();

    const callsBeforeRetry = calls.length;
    // Retry save: sends one PUT with full final list
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByText('INTERESTS_LIST')).toBeInTheDocument();

    const retryCalls = calls.slice(callsBeforeRetry);
    expect(retryCalls).toEqual([
      {
        method: 'PUT',
        url: '/api/users/5/interests',
        data: {
          interests: [
            { text: 'PostgreSQL' },
            { text: 'Go' },
            { text: 'Rust' },
          ],
        },
      },
    ]);
  });
});
