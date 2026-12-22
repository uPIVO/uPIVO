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
});
