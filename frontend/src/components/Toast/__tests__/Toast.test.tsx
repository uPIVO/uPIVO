import { act, fireEvent, render, screen } from '@testing-library/react';
import { Provider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Toast } from '@/components/Toast/Toast';
import { createAppStore } from '@/store';
import { registerUndoCallback, showToast } from '@/store/uiSlice';

describe('Toast', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('auto-dismisses undo toast after 3500ms', () => {
    const store = createAppStore();
    const undoKey = registerUndoCallback(() => {});
    store.dispatch(
      showToast({
        message: 'Материал убран из избранного',
        tone: 'undo',
        undoLabel: 'Отменить',
        undoKey,
      }),
    );

    render(
      <Provider store={store}>
        <Toast />
      </Provider>,
    );

    expect(
      screen.getByText('Материал убран из избранного'),
    ).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(3499);
    });
    expect(
      screen.getByText('Материал убран из избранного'),
    ).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(
      screen.queryByText('Материал убран из избранного'),
    ).not.toBeInTheDocument();
  });

  it('dismisses on outside pointerdown but stays open on pointerdown inside card or undo button', () => {
    const undoSpy = vi.fn();
    const store = createAppStore();
    const undoKey = registerUndoCallback(undoSpy);
    store.dispatch(
      showToast({
        message: 'Удалено',
        tone: 'undo',
        undoLabel: 'Отменить',
        undoKey,
      }),
    );

    render(
      <Provider store={store}>
        <button type="button">Вне тоста</button>
        <Toast />
      </Provider>,
    );

    fireEvent.pointerDown(screen.getByText('Удалено'));
    expect(screen.getByText('Удалено')).toBeInTheDocument();

    const undoButton = screen.getByRole('button', { name: 'Отменить' });
    fireEvent.pointerDown(undoButton);
    expect(screen.getByText('Удалено')).toBeInTheDocument();

    fireEvent.click(undoButton);
    expect(undoSpy).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Удалено')).not.toBeInTheDocument();

    act(() => {
      store.dispatch(showToast({ message: 'Новый тост', tone: 'info' }));
    });
    expect(screen.getByText('Новый тост')).toBeInTheDocument();

    fireEvent.pointerDown(screen.getByRole('button', { name: 'Вне тоста' }));
    expect(screen.queryByText('Новый тост')).not.toBeInTheDocument();
  });
});
