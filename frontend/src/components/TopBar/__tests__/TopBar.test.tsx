import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Toast } from '@/components/Toast/Toast';
import { TopBar } from '@/components/TopBar/TopBar';
import { createAppStore } from '@/store';

describe('TopBar reader URL pill', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('does not copy when externalUrl is missing or uses an unsafe scheme', async () => {
    const user = userEvent.setup();
    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    const store = createAppStore();
    const { rerender } = render(
      <Provider store={store}>
        <TopBar variant="reader" title="Загрузка…" />
        <Toast />
      </Provider>,
    );

    expect(
      screen.queryByRole('button', { name: /Скопировать ссылку/i }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByText('Загрузка…'));
    expect(writeTextMock).not.toHaveBeenCalled();
    expect(screen.queryByText('Ссылка скопирована')).not.toBeInTheDocument();

    rerender(
      <Provider store={store}>
        <TopBar
          variant="reader"
          title="Небезопасная ссылка"
          externalUrl="javascript:alert(1)"
        />
        <Toast />
      </Provider>,
    );

    expect(
      screen.queryByRole('button', { name: /Скопировать ссылку/i }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByText('Небезопасная ссылка'));
    expect(writeTextMock).not.toHaveBeenCalled();
    expect(screen.queryByText('Ссылка скопирована')).not.toBeInTheDocument();
  });

  it('centers and truncates the reader URL pill text in both branches', () => {
    const store = createAppStore();
    const { rerender } = render(
      <Provider store={store}>
        <TopBar
          variant="reader"
          title="habr.com/ru/articles/12345"
          externalUrl="https://habr.com/ru/articles/12345"
        />
      </Provider>,
    );

    const clickableLabel = screen.getByText('habr.com/ru/articles/12345');
    expect(clickableLabel).toHaveClass('text-center', 'truncate');

    rerender(
      <Provider store={store}>
        <TopBar variant="reader" title="habr.com" />
      </Provider>,
    );

    const staticLabel = screen.getByText('habr.com');
    expect(staticLabel).toHaveClass('text-center', 'truncate');
  });
});
