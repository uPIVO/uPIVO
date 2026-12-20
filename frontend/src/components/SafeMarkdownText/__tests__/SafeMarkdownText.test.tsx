import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { SafeMarkdownText } from '../SafeMarkdownText';

describe('SafeMarkdownText', () => {
  it('renders bold, inline code, safe links and paragraph breaks without HTML injection', async () => {
    const user = userEvent.setup();
    const onParentClick = vi.fn();

    render(
      <div onClick={onParentClick}>
        <SafeMarkdownText
          text={
            'Первый **жирный** абзац с `npm test`.\n\nВторой абзац со ссылкой [Документация](https://example.com/docs) и <script>alert(1)</script>.'
          }
        />
      </div>,
    );

    const strong = screen.getByText('жирный');
    expect(strong.tagName).toBe('STRONG');

    const code = screen.getByText('npm test');
    expect(code.tagName).toBe('CODE');

    const link = screen.getByRole('link', { name: 'Документация' });
    expect(link).toHaveAttribute('href', 'https://example.com/docs');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');

    await user.click(link);
    expect(onParentClick).not.toHaveBeenCalled();

    expect(screen.getByText(/<script>alert\(1\)<\/script>/)).toBeInTheDocument();
  });

  it('renders unsafe link protocols as plain text', () => {
    render(
      <SafeMarkdownText text="Опасная [ссылка](javascript:alert(1)) внутри текста" />,
    );

    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(
      screen.getByText('Опасная ссылка внутри текста'),
    ).toBeInTheDocument();
  });

  it('supports inline mode without wrapping paragraphs', () => {
    render(
      <SafeMarkdownText
        text={'Лид с **акцентом**\n\nи `кодом`'}
        inline
      />,
    );

    const strong = screen.getByText('акцентом');
    expect(strong.tagName).toBe('STRONG');
    expect(screen.getByText('кодом').tagName).toBe('CODE');
    expect(strong.closest('p')).toBeNull();
  });

  it('renders consecutive bullet list lines as <ul><li> preserving inline code', () => {
    render(
      <SafeMarkdownText
        text={'- Первый пункт с `foo`\n* Второй **пункт**\n• Третий пункт'}
      />,
    );

    const list = screen.getByRole('list');
    expect(list).toHaveClass('list-disc');
    const items = screen.getAllByRole('listitem');
    expect(items).toHaveLength(3);
    expect(screen.getByText('foo').tagName).toBe('CODE');
    expect(screen.getByText('пункт').tagName).toBe('STRONG');
  });
});
