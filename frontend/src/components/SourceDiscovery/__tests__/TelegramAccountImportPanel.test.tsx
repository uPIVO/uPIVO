import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { TelegramAccountImportPanel } from '../TelegramAccountImportPanel';

describe('TelegramAccountImportPanel', () => {
  it('shows honest privacy notice before input fields', () => {
    render(
      <TelegramAccountImportPanel
        onStart={vi.fn()}
        onVerifyCode={vi.fn()}
        onVerifyPassword={vi.fn()}
      />,
    );

    const privacyText = screen.getByText(
      /Мы временно подключаемся к Telegram только чтобы прочитать список ваших публичных каналов\./i,
    );
    const phoneInput = screen.getByLabelText('Номер телефона');

    expect(privacyText).toBeInTheDocument();
    expect(
      privacyText.compareDocumentPosition(phoneInput) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(phoneInput).toHaveAttribute('type', 'tel');
    expect(phoneInput).toHaveAttribute('autocomplete', 'tel');
  });

  it('completes phone -> code -> 2FA password -> success flow', async () => {
    const onStart = vi.fn().mockResolvedValue({ handshake_id: 'hs-123' });
    const onVerifyCode = vi.fn().mockResolvedValue({
      status: 'password_required',
      password_hint: 'Любимый кот',
    });
    const onVerifyPassword = vi.fn().mockResolvedValue({
      status: 'completed',
      import_session_id: 'sess-456',
      channels_count: 14,
      skipped_non_channel_count: 5,
    });
    const onCompleted = vi.fn();

    render(
      <TelegramAccountImportPanel
        onStart={onStart}
        onVerifyCode={onVerifyCode}
        onVerifyPassword={onVerifyPassword}
        onCompleted={onCompleted}
      />,
    );

    // Step 1: phone
    fireEvent.change(screen.getByLabelText('Номер телефона'), {
      target: { value: '+7 999 123-45-67' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Получить код' }));

    await waitFor(() => {
      expect(onStart).toHaveBeenCalledWith('+79991234567');
    });

    // Step 2: code
    const codeInput = await screen.findByLabelText('Код из Telegram');
    expect(codeInput).toHaveAttribute('inputmode', 'numeric');
    expect(codeInput).toHaveAttribute('autocomplete', 'one-time-code');
    expect(codeInput).toHaveAttribute('placeholder', '123456');

    fireEvent.change(codeInput, { target: { value: '12345' } });
    fireEvent.click(screen.getByRole('button', { name: 'Подтвердить' }));

    await waitFor(() => {
      expect(onVerifyCode).toHaveBeenCalledWith({
        handshake_id: 'hs-123',
        phone: '+79991234567',
        code: '12345',
      });
    });

    // Step 3: 2FA password
    const passwordInput = await screen.findByLabelText('Облачный пароль 2FA');
    expect(passwordInput).toHaveAttribute('type', 'password');
    expect(screen.getByText('Подсказка: Любимый кот')).toBeInTheDocument();

    fireEvent.change(passwordInput, { target: { value: 'super-secret' } });
    fireEvent.click(screen.getByRole('button', { name: 'Войти' }));

    await waitFor(() => {
      expect(onVerifyPassword).toHaveBeenCalledWith({
        handshake_id: 'hs-123',
        password: 'super-secret',
      });
    });

    expect(onCompleted).toHaveBeenCalledWith({
      status: 'completed',
      import_session_id: 'sess-456',
      channels_count: 14,
      skipped_non_channel_count: 5,
    });
    expect(
      await screen.findByText(/Найдено публичных каналов: 14/i),
    ).toBeInTheDocument();
  });

  it('shows guest prompt and calls onRequestAuth', () => {
    const onRequestAuth = vi.fn();

    render(
      <TelegramAccountImportPanel
        isGuest
        onRequestAuth={onRequestAuth}
        onStart={vi.fn()}
      />,
    );

    expect(
      screen.getByText(
        'Чтобы загрузить подписки из вашего аккаунта, сначала создайте аккаунт Upivo — это займёт 20 секунд.',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('Номер телефона')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Создать аккаунт' }));
    expect(onRequestAuth).toHaveBeenCalledTimes(1);
  });

  it('shows neutral notice when feature flag is disabled', () => {
    render(<TelegramAccountImportPanel enabled={false} />);

    expect(
      screen.getByText('Импорт через аккаунт недоступен'),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('Номер телефона')).not.toBeInTheDocument();
  });

  it('cancels active handshake and returns to phone step', async () => {
    const onStart = vi.fn().mockResolvedValue({ handshake_id: 'hs-cancel' });
    const onCancel = vi.fn();

    render(
      <TelegramAccountImportPanel
        onStart={onStart}
        onVerifyCode={vi.fn()}
        onCancel={onCancel}
      />,
    );

    fireEvent.change(screen.getByLabelText('Номер телефона'), {
      target: { value: '+79990001122' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Получить код' }));

    const cancelButton = await screen.findByRole('button', { name: 'Отменить' });
    fireEvent.click(cancelButton);

    await waitFor(() => {
      expect(onCancel).toHaveBeenCalledWith('hs-cancel');
    });
    expect(screen.getByLabelText('Номер телефона')).toBeInTheDocument();
  });

  it('shows warning banner when session_logged_out is false', async () => {
    const onStart = vi.fn().mockResolvedValue({ handshake_id: 'hs-warn' });
    const onVerifyCode = vi.fn().mockResolvedValue({
      status: 'completed',
      import_session_id: 'sess-warn',
      channels_count: 7,
      skipped_non_channel_count: 2,
      session_logged_out: false,
    });

    render(
      <TelegramAccountImportPanel
        onStart={onStart}
        onVerifyCode={onVerifyCode}
      />,
    );

    fireEvent.change(screen.getByLabelText('Номер телефона'), {
      target: { value: '+79991112233' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Получить код' }));

    const codeInput = await screen.findByLabelText('Код из Telegram');
    fireEvent.change(codeInput, { target: { value: '54321' } });
    fireEvent.click(screen.getByRole('button', { name: 'Подтвердить' }));

    expect(
      await screen.findByText('Список каналов загружен, но сессия не закрылась'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Telegram → Настройки → Устройства/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/Временная сессия Telegram закрыта/i),
    ).not.toBeInTheDocument();
  });

  it('calls onCancel with handshake_id on unmount during code step and ignores rejection', async () => {
    const onStart = vi.fn().mockResolvedValue({ handshake_id: 'hs-unmount-code' });
    const onCancel = vi.fn().mockRejectedValue(new Error('network error'));

    const { unmount } = render(
      <TelegramAccountImportPanel
        onStart={onStart}
        onVerifyCode={vi.fn()}
        onCancel={onCancel}
      />,
    );

    fireEvent.change(screen.getByLabelText('Номер телефона'), {
      target: { value: '+79992223344' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Получить код' }));
    await screen.findByLabelText('Код из Telegram');

    unmount();

    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onCancel).toHaveBeenCalledWith('hs-unmount-code');
  });

  it('calls onCancel with handshake_id on unmount during password step', async () => {
    const onStart = vi.fn().mockResolvedValue({ handshake_id: 'hs-unmount-2fa' });
    const onVerifyCode = vi.fn().mockResolvedValue({
      status: 'password_required',
      password_hint: null,
    });
    const onCancel = vi.fn();

    const { unmount } = render(
      <TelegramAccountImportPanel
        onStart={onStart}
        onVerifyCode={onVerifyCode}
        onVerifyPassword={vi.fn()}
        onCancel={onCancel}
      />,
    );

    fireEvent.change(screen.getByLabelText('Номер телефона'), {
      target: { value: '+79993334455' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Получить код' }));

    const codeInput = await screen.findByLabelText('Код из Telegram');
    fireEvent.change(codeInput, { target: { value: '12345' } });
    fireEvent.click(screen.getByRole('button', { name: 'Подтвердить' }));

    await screen.findByLabelText('Облачный пароль 2FA');
    unmount();

    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onCancel).toHaveBeenCalledWith('hs-unmount-2fa');
  });

  it('does not call onCancel on unmount after import is completed', async () => {
    const onStart = vi.fn().mockResolvedValue({ handshake_id: 'hs-done' });
    const onVerifyCode = vi.fn().mockResolvedValue({
      status: 'completed',
      import_session_id: 'sess-done',
      channels_count: 3,
      skipped_non_channel_count: 0,
      session_logged_out: true,
    });
    const onCancel = vi.fn();

    const { unmount } = render(
      <TelegramAccountImportPanel
        onStart={onStart}
        onVerifyCode={onVerifyCode}
        onCancel={onCancel}
      />,
    );

    fireEvent.change(screen.getByLabelText('Номер телефона'), {
      target: { value: '+79994445566' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Получить код' }));

    const codeInput = await screen.findByLabelText('Код из Telegram');
    fireEvent.change(codeInput, { target: { value: '12345' } });
    fireEvent.click(screen.getByRole('button', { name: 'Подтвердить' }));

    await screen.findByText(/Временная сессия Telegram закрыта/i);
    unmount();

    expect(onCancel).not.toHaveBeenCalled();
  });
});
