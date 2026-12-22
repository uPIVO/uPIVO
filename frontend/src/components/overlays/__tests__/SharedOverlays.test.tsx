import { render, screen } from '@testing-library/react';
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
