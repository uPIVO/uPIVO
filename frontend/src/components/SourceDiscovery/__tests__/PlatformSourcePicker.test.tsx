import { describe, expect, it, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { PlatformSourcePicker } from '../PlatformSourcePicker';
import type { ImportCandidate, SourceCatalogCategory } from '@/types/api';

const CATEGORIES: SourceCatalogCategory[] = [
  { slug: 'it_ai', title: 'IT и AI' },
  { slug: 'dev', title: 'Разработка' },
  { slug: 'news', title: 'Новости' },
];

const CANDIDATES: ImportCandidate[] = [
  {
    platform: 'telegram',
    external_id: 'durov',
    canonical_url: 'https://t.me/durov',
    title: 'Pavel Durov',
    subtitle: '@durov',
    avatar_url: null,
    subscribers_count: 1_200_000,
    category: 'it_ai',
    already_added: false,
    existing_source_id: null,
    candidate_token: 'tok-durov',
  },
  {
    platform: 'telegram',
    external_id: 'ai_news',
    canonical_url: 'https://t.me/ai_news',
    title: 'AI News Daily',
    subtitle: '@ai_news',
    avatar_url: null,
    subscribers_count: 42_500,
    category: 'it_ai',
    already_added: false,
    existing_source_id: null,
    candidate_token: 'tok-ai',
  },
];

describe('PlatformSourcePicker', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('renders categories, candidates with formatted subscribers, and CTA button', () => {
    const onSelectCategory = vi.fn();
    const onToggleCandidate = vi.fn();
    const onConfirm = vi.fn();

    render(
      <PlatformSourcePicker
        open
        platform="telegram"
        onClose={vi.fn()}
        onConfirm={onConfirm}
        categories={CATEGORIES}
        activeCategory="it_ai"
        onSelectCategory={onSelectCategory}
        onSearchQueryChange={vi.fn()}
        candidates={CANDIDATES}
        selectedIds={['durov']}
        onToggleCandidate={onToggleCandidate}
        totalSelectedCount={5}
        maxActive={20}
      />,
    );

    expect(screen.getByText('Telegram')).toBeInTheDocument();
    expect(screen.getByText('Осталось: 15 из 20')).toBeInTheDocument();

    // Categories
    const devPill = screen.getByRole('button', { name: 'Разработка' });
    expect(devPill).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('button', { name: 'IT и AI' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    fireEvent.click(devPill);
    expect(onSelectCategory).toHaveBeenCalledWith('dev');

    // Candidates and formatted counts
    expect(screen.getByText('Pavel Durov')).toBeInTheDocument();
    expect(screen.getByText('1,2 млн подп.')).toBeInTheDocument();
    expect(screen.getByText('AI News Daily')).toBeInTheDocument();
    expect(screen.getByText('43 тыс. подп.')).toBeInTheDocument();

    // Checkboxes
    const checkboxes = screen.getAllByRole('checkbox');
    expect(checkboxes).toHaveLength(2);
    expect(checkboxes[0]).toBeChecked();
    expect(checkboxes[1]).not.toBeChecked();

    fireEvent.click(checkboxes[1]);
    expect(onToggleCandidate).toHaveBeenCalledWith(CANDIDATES[1], true);

    // Sticky CTA
    const cta = screen.getByRole('button', { name: 'Готово (выбрано 5)' });
    fireEvent.click(cta);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it('disables unchecked candidates and shows limit hint when quota is reached (20/20)', () => {
    render(
      <PlatformSourcePicker
        open
        platform="telegram"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        categories={CATEGORIES}
        onSearchQueryChange={vi.fn()}
        candidates={CANDIDATES}
        selectedIds={['durov']}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={20}
        maxActive={20}
      />,
    );

    expect(screen.getByText('Осталось: 0 из 20')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Достигнут лимит 20 источников. Снимите лишние галочки, чтобы добавить новые.',
      ),
    ).toBeInTheDocument();

    const checkboxes = screen.getAllByRole('checkbox');
    expect(checkboxes[0]).toBeChecked();
    expect(checkboxes[0]).not.toBeDisabled();
    expect(checkboxes[1]).not.toBeChecked();
    expect(checkboxes[1]).toBeDisabled();

    expect(
      screen.getByRole('button', { name: 'Готово (выбрано 20)' }),
    ).toBeInTheDocument();
  });

  it('debounces search query change by 400ms', () => {
    vi.useFakeTimers();
    const onSearchQueryChange = vi.fn();

    render(
      <PlatformSourcePicker
        open
        platform="habr"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        categories={CATEGORIES}
        onSearchQueryChange={onSearchQueryChange}
        candidates={[]}
        selectedIds={[]}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={0}
        maxActive={20}
      />,
    );

    const searchInput = screen.getByRole('searchbox');
    fireEvent.change(searchInput, { target: { value: 'python' } });
    expect(onSearchQueryChange).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(399);
    });
    expect(onSearchQueryChange).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(onSearchQueryChange).toHaveBeenCalledWith('python');
  });

  it('shows Telegram folder import guest prompt when isGuest is true', () => {
    render(
      <PlatformSourcePicker
        open
        platform="telegram"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={[]}
        selectedIds={[]}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={0}
        maxActive={20}
        isGuest
      />,
    );

    const toggle = screen.getByRole('button', {
      name: 'Импорт из папки Telegram',
    });
    fireEvent.click(toggle);

    expect(
      screen.getByText(
        'Войдите или зарегистрируйтесь, чтобы импортировать папку Telegram',
      ),
    ).toBeInTheDocument();
  });
});
