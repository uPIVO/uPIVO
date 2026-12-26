import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { FilterSheet, FolderPickerSheet, ShareExportSheet } from '../index';

describe('Shared Overlays', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('FolderPickerSheet selects folder including Без папки and saves', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    const onClose = vi.fn();

    render(
      <FolderPickerSheet
        open
        onClose={onClose}
        folders={[
          { id: 1, name: 'Фронтенд', count: 3 },
          { id: 2, name: 'Почитать позже', count: 1 },
        ]}
        selectedFolderId={null}
        onSelect={onSelect}
      />,
    );

    expect(screen.getByRole('button', { name: /Без папки/i })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await user.click(screen.getByRole('button', { name: /Фронтенд/i }));
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));

    expect(onSelect).toHaveBeenCalledWith(1);
    expect(
      screen.queryByRole('button', { name: 'Убрать из избранного' }),
    ).not.toBeInTheDocument();
  });

  it('FolderPickerSheet renders remove button when onRemove is provided and preserves manual pick on async selectedFolderId update', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    const onRemove = vi.fn();
    const onClose = vi.fn();

    const folders = [
      { id: 1, name: 'Фронтенд', count: 3 },
      { id: 2, name: 'Почитать позже', count: 1 },
    ];

    const { rerender } = render(
      <FolderPickerSheet
        open
        onClose={onClose}
        folders={folders}
        selectedFolderId={null}
        loadingSelection
        onSelect={onSelect}
        onRemove={onRemove}
      />,
    );

    expect(screen.getByText('Уточняем текущую папку…')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Сохранить' })).toBeDisabled();
    expect(
      screen.getByRole('button', { name: 'Убрать из избранного' }),
    ).toBeDisabled();

    // User manually picks folder 2 before async selectedFolderId arrives
    await user.click(screen.getByRole('button', { name: /Почитать позже/i }));
    expect(
      screen.getByRole('button', { name: /Почитать позже/i }),
    ).toHaveAttribute('aria-pressed', 'true');

    // Async load finishes with selectedFolderId = 1; must NOT overwrite user's manual pick (2)
    rerender(
      <FolderPickerSheet
        open
        onClose={onClose}
        folders={folders}
        selectedFolderId={1}
        loadingSelection={false}
        onSelect={onSelect}
        onRemove={onRemove}
      />,
    );

    expect(
      screen.getByRole('button', { name: /Почитать позже/i }),
    ).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Сохранить' })).toBeEnabled();
    expect(
      screen.getByRole('button', { name: 'Убрать из избранного' }),
    ).toBeEnabled();

    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(onSelect).toHaveBeenCalledWith(2);

    await user.click(
      screen.getByRole('button', { name: 'Убрать из избранного' }),
    );
    expect(onRemove).toHaveBeenCalledTimes(1);
  });

  it('FolderPickerSheet renders Новая папка as the last list item (not in footer), opens CreateFolderSheet, handles cancel, error, and immediate save', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    const onClose = vi.fn();
    const onCreateFolder = vi
      .fn()
      .mockRejectedValueOnce(new Error('Папка с таким названием уже существует'))
      .mockResolvedValueOnce({ id: 99, name: 'Архитектура' });

    const folders = [
      { id: 1, name: 'Фронтенд', count: 3 },
      { id: 2, name: 'Почитать позже', count: 1 },
    ];

    const { rerender } = render(
      <FolderPickerSheet
        open
        onClose={onClose}
        folders={folders}
        selectedFolderId={null}
        loadingSelection
        onSelect={onSelect}
        onCreateFolder={onCreateFolder}
      />,
    );

    // "Новая папка" is inside folder list group as last item, disabled while loadingSelection, no old footer button
    const listGroup = screen.getByRole('group', { name: 'Список папок' });
    const listButtons = within(listGroup).getAllByRole('button');
    expect(listButtons[listButtons.length - 1]).toHaveTextContent('Новая папка');
    expect(listButtons[listButtons.length - 1]).toBeDisabled();
    expect(
      screen.queryByRole('button', { name: 'Создать папку' }),
    ).not.toBeInTheDocument();

    rerender(
      <FolderPickerSheet
        open
        onClose={onClose}
        folders={folders}
        selectedFolderId={1}
        loadingSelection={false}
        onSelect={onSelect}
        onCreateFolder={onCreateFolder}
      />,
    );

    const newFolderBtn = within(
      screen.getByRole('group', { name: 'Список папок' }),
    ).getByRole('button', { name: 'Новая папка' });
    expect(newFolderBtn).toBeEnabled();

    // Tap "Новая папка" -> replaces picker with CreateFolderSheet (single dialog, no double backdrop)
    await user.click(newFolderBtn);
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
    expect(
      screen.getByRole('heading', { name: 'Создание папки' }),
    ).toBeInTheDocument();

    // Cancel CreateFolderSheet -> returns to picker without closing parent FolderPickerSheet
    await user.click(screen.getByRole('button', { name: 'Закрыть' }));
    expect(onClose).not.toHaveBeenCalled();
    expect(
      screen.getByRole('heading', { name: 'Выбор папки' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Фронтенд/i }),
    ).toHaveAttribute('aria-pressed', 'true');

    // Open CreateFolderSheet again -> verify description field is removed -> submit with error -> stays open and displays error
    await user.click(screen.getByRole('button', { name: 'Новая папка' }));
    expect(screen.queryByLabelText(/Описание/i)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Название папки'), 'Фронтенд');
    await user.click(screen.getByRole('button', { name: 'Создать папку' }));

    expect(
      await screen.findByText('Папка с таким названием уже существует'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Создание папки' }),
    ).toBeInTheDocument();
    expect(onSelect).not.toHaveBeenCalled();

    // Fix name and submit -> succeeds, closes CreateFolderSheet, selects new folder and triggers onSelect(99, 'Архитектура')
    const nameInput = screen.getByLabelText('Название папки');
    await user.clear(nameInput);
    await user.type(nameInput, 'Архитектура');
    await user.click(screen.getByRole('button', { name: 'Создать папку' }));

    expect(onCreateFolder).toHaveBeenLastCalledWith({
      name: 'Архитектура',
    });
    expect(onSelect).toHaveBeenCalledWith(99, 'Архитектура');

    // Partial failure simulation: picker stayed open (open=true) and folders now contain the created folder
    rerender(
      <FolderPickerSheet
        open
        onClose={onClose}
        folders={[...folders, { id: 99, name: 'Архитектура', count: 0 }]}
        selectedFolderId={1}
        loadingSelection={false}
        onSelect={onSelect}
        onCreateFolder={onCreateFolder}
      />,
    );

    expect(
      screen.getByRole('heading', { name: 'Выбор папки' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Архитектура/i }),
    ).toHaveAttribute('aria-pressed', 'true');
  });

  it('CreateFolderSheet blocks close and double-submit while creation is in flight', async () => {
    const user = userEvent.setup();
    let resolveCreate!: (value: { id: number; name: string }) => void;
    const onCreateFolder = vi.fn(
      () =>
        new Promise<{ id: number; name: string }>((resolve) => {
          resolveCreate = resolve;
        }),
    );
    const onSelect = vi.fn();
    const onClose = vi.fn();

    render(
      <FolderPickerSheet
        open
        onClose={onClose}
        folders={[]}
        selectedFolderId={null}
        onSelect={onSelect}
        onCreateFolder={onCreateFolder}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Новая папка' }));
    await user.type(screen.getByLabelText('Название папки'), 'Дизайн');
    const submitBtn = screen.getByRole('button', { name: 'Создать папку' });
    await user.click(submitBtn);

    expect(onCreateFolder).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Создаём…' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Закрыть' })).toBeDisabled();

    // Pressing Escape while creating must not dismiss
    await user.keyboard('{Escape}');
    expect(
      screen.getByRole('heading', { name: 'Создание папки' }),
    ).toBeInTheDocument();

    resolveCreate({ id: 55, name: 'Дизайн' });
    expect(await screen.findByRole('heading', { name: 'Выбор папки' })).toBeInTheDocument();
    expect(onSelect).toHaveBeenCalledWith(55, 'Дизайн');
  });

  it('ShareExportSheet exposes ONLY copy link and markdown export (no Telegram-bot)', async () => {
    const user = userEvent.setup();
    const onCopied = vi.fn();
    const onExported = vi.fn();
    const onClose = vi.fn();

    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    const createObjectUrlMock = vi.fn(() => 'blob:mock-url');
    const revokeObjectUrlMock = vi.fn();
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createObjectUrlMock,
      revokeObjectURL: revokeObjectUrlMock,
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {});

    render(
      <ShareExportSheet
        open
        onClose={onClose}
        title="Тестовая статья"
        shareUrl="https://habr.com/ru/articles/42/"
        markdownContent="# Тестовая статья\n"
        markdownFilename="upivo-42.md"
        onCopied={onCopied}
        onExported={onExported}
      />,
    );

    expect(screen.queryByText(/Telegram/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/бот/i)).not.toBeInTheDocument();

    await user.click(screen.getByText('Скопировать ссылку'));
    expect(writeTextMock).toHaveBeenCalledWith('https://habr.com/ru/articles/42/');
    expect(onCopied).toHaveBeenCalledTimes(1);

    await user.click(screen.getByText('Экспортировать в Markdown (.md)'));
    expect(createObjectUrlMock).toHaveBeenCalledTimes(1);
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(onExported).toHaveBeenCalledTimes(1);
  });

  it('FilterSheet allows multi-platform and source selection plus reset', async () => {
    const user = userEvent.setup();
    const onApply = vi.fn();
    const onReset = vi.fn();
    const onClose = vi.fn();

    render(
      <FilterSheet
        open
        onClose={onClose}
        selectedPlatforms={[]}
        selectedSourceIds={[]}
        sources={[
          { id: 10, name: 'AI Newz', type: 'telegram' },
          { id: 20, name: 'Habr', type: 'habr' },
        ]}
        onApply={onApply}
        onReset={onReset}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Telegram' }));
    await user.click(screen.getByRole('button', { name: 'Reddit' }));
    await user.click(screen.getByRole('button', { name: 'AI Newz' }));
    await user.click(screen.getByRole('button', { name: 'Применить фильтры' }));

    expect(onApply).toHaveBeenCalledWith({
      sourceTypes: ['telegram', 'reddit'],
      sourceIds: [10],
    });

    await user.click(screen.getByRole('button', { name: 'Сбросить' }));
    expect(onReset).toHaveBeenCalledTimes(1);
  });
});
