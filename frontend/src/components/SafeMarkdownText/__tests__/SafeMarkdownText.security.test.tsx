import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SafeMarkdownText } from '../SafeMarkdownText';

describe('SafeMarkdownText security & formatting', () => {
  it('blocks raw <script> and <img onerror> HTML injection', () => {
    const { container } = render(
      <SafeMarkdownText
        text={
          'Текст с <script>alert("xss")</script> и <img src="x" onerror="alert(1)"> внутри абзаца.'
        }
      />,
    );

    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(container.textContent).toContain('<script>alert("xss")</script>');
    expect(container.textContent).toContain('<img src="x" onerror="alert(1)">');
  });

  it('blocks javascript: and data:text/html protocols in markdown links', () => {
    const { container } = render(
      <SafeMarkdownText
        text={
          'Попытка 1: [нажми](javascript:alert(1)).\n\nПопытка 2: [верхний регистр](JAVASCRIPT:alert(2)).\n\nПопытка 3: [data](data:text/html,<script>alert(3)</script>).'
        }
      />,
    );

    expect(container.querySelectorAll('a')).toHaveLength(0);
    expect(container.querySelector('script')).toBeNull();
    expect(container.textContent).toContain('Попытка 1: нажми.');
    expect(container.textContent).toContain('Попытка 2: верхний регистр.');
    expect(container.textContent).toContain('Попытка 3: data.');
  });

  it('renders safe https/http links with target="_blank" and rel="noopener noreferrer"', () => {
    render(
      <SafeMarkdownText
        text={
          'Ссылки: [Habr](https://habr.com/ru/articles/1/) и [Docs](http://example.org/docs).'
        }
      />,
    );

    const habrLink = screen.getByRole('link', { name: 'Habr' });
    expect(habrLink).toHaveAttribute('href', 'https://habr.com/ru/articles/1/');
    expect(habrLink).toHaveAttribute('target', '_blank');
    expect(habrLink).toHaveAttribute('rel', 'noopener noreferrer');

    const docsLink = screen.getByRole('link', { name: 'Docs' });
    expect(docsLink).toHaveAttribute('href', 'http://example.org/docs');
    expect(docsLink).toHaveAttribute('target', '_blank');
    expect(docsLink).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('splits paragraphs by double newlines into separate <p> elements', () => {
    const { container } = render(
      <SafeMarkdownText
        text={
          'Первый абзац с **жирным**.\n\nВторой абзац с `uv sync`.\n\n\nТретий абзац.'
        }
      />,
    );

    const paragraphs = container.querySelectorAll('p');
    expect(paragraphs).toHaveLength(3);
    expect(paragraphs[0].querySelector('strong')).toHaveTextContent('жирным');
    expect(paragraphs[1].querySelector('code')).toHaveTextContent('uv sync');
    expect(paragraphs[2]).toHaveTextContent('Третий абзац.');
  });

  it('handles long unclosed markdown links and delimiters in linear time without ReDoS', () => {
    const payloads = [
      `[x](${'a'.repeat(5000)}`,
      '[x]('.repeat(2000),
      `**${'a'.repeat(5000)}`,
      '**a'.repeat(2000),
      `\`${'a'.repeat(5000)}`,
    ];

    const startedAt = performance.now();
    for (const payload of payloads) {
      const { container, unmount } = render(
        <SafeMarkdownText text={payload} />,
      );
      expect(container.textContent?.length).toBeGreaterThan(0);
      unmount();
    }
    const elapsedMs = performance.now() - startedAt;

    expect(elapsedMs).toBeLessThan(1000);
  });

  it('supports safe links containing balanced parentheses in URL', () => {
    render(
      <SafeMarkdownText text="Статья [Rust](https://en.wikipedia.org/wiki/Rust_(programming_language))." />,
    );

    const link = screen.getByRole('link', { name: 'Rust' });
    expect(link).toHaveAttribute(
      'href',
      'https://en.wikipedia.org/wiki/Rust_(programming_language)',
    );
  });
});
