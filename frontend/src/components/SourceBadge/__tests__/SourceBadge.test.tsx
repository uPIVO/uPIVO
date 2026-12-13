import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SourceBadge } from '../SourceBadge';

describe('SourceBadge', () => {
  it('shows both source type and channel/subreddit name when they differ', () => {
    const { rerender } = render(
      <SourceBadge sourceType="youtube" sourceName="Fireship" />,
    );
    expect(screen.getByText('YouTube · Fireship')).toBeInTheDocument();

    rerender(<SourceBadge sourceType="telegram" sourceName="AI Newz" />);
    expect(screen.getByText('Telegram · AI Newz')).toBeInTheDocument();

    rerender(<SourceBadge sourceType="reddit" sourceName="r/localllama" />);
    expect(screen.getByText('Reddit · r/localllama')).toBeInTheDocument();
  });

  it('avoids duplicating source type when sourceName matches type label case-insensitively', () => {
    const { rerender } = render(
      <SourceBadge sourceType="habr" sourceName="Habr" />,
    );
    expect(screen.getByText('Habr')).toBeInTheDocument();
    expect(screen.queryByText('Habr · Habr')).not.toBeInTheDocument();

    rerender(<SourceBadge sourceType="habr" sourceName="  habr  " />);
    expect(screen.getByText('Habr')).toBeInTheDocument();
  });

  it('falls back to type label or generic label when sourceName is missing', () => {
    const { rerender } = render(<SourceBadge sourceType="habr" />);
    expect(screen.getByText('Habr')).toBeInTheDocument();

    rerender(<SourceBadge sourceType="youtube" sourceName="   " />);
    expect(screen.getByText('YouTube')).toBeInTheDocument();

    rerender(<SourceBadge />);
    expect(screen.getByText('Источник')).toBeInTheDocument();
  });

  it('appends author when sourceName matches type label or is missing, without duplicating distinct channel names', () => {
    const { rerender } = render(
      <SourceBadge sourceType="habr" sourceName="Habr" author="okdeskadmin" />,
    );
    expect(screen.getByText('Habr · okdeskadmin')).toBeInTheDocument();

    rerender(<SourceBadge sourceType="habr" author="okdeskadmin" />);
    expect(screen.getByText('Habr · okdeskadmin')).toBeInTheDocument();

    rerender(<SourceBadge sourceType="habr" sourceName="Habr" author="   " />);
    expect(screen.getByText('Habr')).toBeInTheDocument();

    rerender(
      <SourceBadge
        sourceType="youtube"
        sourceName="Fireship"
        author="Fireship"
      />,
    );
    expect(screen.getByText('YouTube · Fireship')).toBeInTheDocument();
  });
});
