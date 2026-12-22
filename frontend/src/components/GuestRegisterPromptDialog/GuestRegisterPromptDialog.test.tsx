import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GuestRegisterPromptDialog } from './GuestRegisterPromptDialog';

describe('GuestRegisterPromptDialog', () => {
  it('renders nothing when closed', () => {
    render(
      <GuestRegisterPromptDialog
        open={false}
        onClose={vi.fn()}
        onRegister={vi.fn()}
      />,
    );

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('renders defaults, calls onRegister on CTA click, and calls onClose on cancel/Escape/backdrop', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onRegister = vi.fn();

    render(
      <GuestRegisterPromptDialog
        open={true}
        onClose={onClose}
        onRegister={onRegister}
        description="Ваши источники, интересы и избранное сохранятся."
      />,
    );

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(
      screen.getByText('Зарегистрируйтесь, чтобы обновить ленту'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Ваши источники, интересы и избранное сохранятся.'),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole('button', { name: 'Зарегистрироваться' }),
    );
    expect(onRegister).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole('button', { name: 'Позже' }));
    expect(onClose).toHaveBeenCalledTimes(1);

    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(2);

    const backdrop = dialog.parentElement;
    expect(backdrop).not.toBeNull();
    if (backdrop) {
      await user.click(backdrop);
    }
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it('preserves focus and body scroll lock across parent re-renders with new onClose reference and invokes latest onClose', async () => {
    const user = userEvent.setup();
    const firstOnClose = vi.fn();
    const secondOnClose = vi.fn();
    const onRegister = vi.fn();

    const { rerender } = render(
      <GuestRegisterPromptDialog
        open={true}
        onClose={firstOnClose}
        onRegister={onRegister}
      />,
    );

    await new Promise((resolve) => window.setTimeout(resolve, 10));
    expect(document.body.style.overflow).toBe('hidden');
    const registerButton = screen.getByRole('button', {
      name: 'Зарегистрироваться',
    });
    registerButton.focus();
    expect(document.activeElement).toBe(registerButton);

    rerender(
      <GuestRegisterPromptDialog
        open={true}
        onClose={secondOnClose}
        onRegister={onRegister}
      />,
    );

    await new Promise((resolve) => window.setTimeout(resolve, 10));
    expect(document.activeElement).toBe(registerButton);
    expect(document.body.style.overflow).toBe('hidden');

    await user.keyboard('{Escape}');
    expect(firstOnClose).not.toHaveBeenCalled();
    expect(secondOnClose).toHaveBeenCalledTimes(1);
  });

  it('uses unique ARIA title and description IDs per mounted instance', () => {
    render(
      <>
        <GuestRegisterPromptDialog
          open={true}
          onClose={vi.fn()}
          onRegister={vi.fn()}
          title="Диалог 1"
          description="Описание 1"
        />
        <GuestRegisterPromptDialog
          open={true}
          onClose={vi.fn()}
          onRegister={vi.fn()}
          title="Диалог 2"
          description="Описание 2"
        />
      </>,
    );

    const dialogs = screen.getAllByRole('dialog');
    expect(dialogs).toHaveLength(2);
    const [first, second] = dialogs;
    expect(first.getAttribute('aria-labelledby')).toBeTruthy();
    expect(second.getAttribute('aria-labelledby')).toBeTruthy();
    expect(first.getAttribute('aria-labelledby')).not.toBe(
      second.getAttribute('aria-labelledby'),
    );
    expect(first.getAttribute('aria-describedby')).toBeTruthy();
    expect(second.getAttribute('aria-describedby')).toBeTruthy();
    expect(first.getAttribute('aria-describedby')).not.toBe(
      second.getAttribute('aria-describedby'),
    );
  });
});
