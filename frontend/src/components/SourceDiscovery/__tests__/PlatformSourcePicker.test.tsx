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

    const folderTab = screen.getByRole('tab', { name: 'Из папки' });
    fireEvent.click(folderTab);

    expect(
      screen.getByText(
        'Войдите или зарегистрируйтесь, чтобы импортировать папку Telegram',
      ),
    ).toBeInTheDocument();
  });

  it('renders YouTube OAuth card when capability is enabled', () => {
    const onStartOAuth = vi.fn();

    render(
      <PlatformSourcePicker
        open
        platform="youtube"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={[]}
        selectedIds={[]}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={0}
        maxActive={20}
        capabilities={{
          youtube_oauth: true,
          reddit_oauth: false,
          telegram_mtproto: false,
        }}
        onStartOAuth={onStartOAuth}
      />,
    );

    const oauthButton = screen.getByRole('button', {
      name: /Загрузить мои подписки YouTube/i,
    });
    expect(oauthButton).toBeInTheDocument();

    fireEvent.click(oauthButton);
    expect(onStartOAuth).toHaveBeenCalledWith('youtube');
  });

  it('renders importSession mode with count and truncated banner', () => {
    const onClearImportSession = vi.fn();
    const ytCandidates: ImportCandidate[] = [
      {
        platform: 'youtube',
        external_id: 'UC123',
        canonical_url: 'https://www.youtube.com/channel/UC123',
        title: 'Tech Channel',
        subtitle: '@tech',
        avatar_url: null,
        subscribers_count: 15_000,
        category: null,
        already_added: false,
        existing_source_id: null,
        candidate_token: 'tok-yt-1',
      },
      {
        platform: 'youtube',
        external_id: 'UC456',
        canonical_url: 'https://www.youtube.com/channel/UC456',
        title: 'Science Hub',
        subtitle: '@science',
        avatar_url: null,
        subscribers_count: 85_000,
        category: null,
        already_added: false,
        existing_source_id: null,
        candidate_token: 'tok-yt-2',
      },
    ];

    render(
      <PlatformSourcePicker
        open
        platform="youtube"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={ytCandidates}
        selectedIds={['UC123']}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={1}
        maxActive={20}
        importSession={{
          platform: 'youtube',
          candidates: ytCandidates,
          skipped_count: 0,
          expires_in_seconds: 900,
          truncated: true,
        }}
        onClearImportSession={onClearImportSession}
      />,
    );

    expect(screen.getByText('Мои подписки (2)')).toBeInTheDocument();
    expect(screen.getByText('Показаны первые 200 подписок')).toBeInTheDocument();
    expect(screen.getByText('Tech Channel')).toBeInTheDocument();
    expect(screen.getByText('Science Hub')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'К поиску' }));
    expect(onClearImportSession).toHaveBeenCalledTimes(1);
  });

  it('renders loaded Telegram folder candidates on the "Из папки" tab and toggles selection', () => {
    const onToggleCandidate = vi.fn();
    const folderCandidates: ImportCandidate[] = [
      {
        platform: 'telegram',
        external_id: 'folder_ch_1',
        canonical_url: 'https://t.me/folder_ch_1',
        title: 'Folder Channel One',
        subtitle: '@folder_ch_1',
        avatar_url: 'https://cdn.example.com/avatar1.jpg',
        subscribers_count: 12_000,
        category: null,
        already_added: false,
        existing_source_id: null,
        candidate_token: 'tok-folder-1',
      },
      {
        platform: 'telegram',
        external_id: 'folder_ch_2',
        canonical_url: 'https://t.me/folder_ch_2',
        title: 'Folder Channel Two',
        subtitle: '@folder_ch_2',
        avatar_url: null,
        subscribers_count: 3_400,
        category: null,
        already_added: false,
        existing_source_id: null,
        candidate_token: 'tok-folder-2',
      },
    ];

    render(
      <PlatformSourcePicker
        open
        platform="telegram"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={CANDIDATES}
        selectedIds={['folder_ch_1']}
        onToggleCandidate={onToggleCandidate}
        totalSelectedCount={1}
        maxActive={20}
        telegramFolderResult={{
          folder_title: 'IT Channels',
          candidates: folderCandidates,
          skipped_non_channel_count: 2,
        }}
      />,
    );

    const folderTab = screen.getByRole('tab', { name: 'Из папки' });
    fireEvent.click(folderTab);

    expect(screen.getByText('IT Channels')).toBeInTheDocument();
    expect(screen.getByText('Folder Channel One')).toBeInTheDocument();
    expect(screen.getByText('Folder Channel Two')).toBeInTheDocument();

    const avatarImg = document.querySelector(
      'img[src="https://cdn.example.com/avatar1.jpg"]',
    );
    expect(avatarImg).not.toBeNull();
    expect(avatarImg).toHaveAttribute('referrerpolicy', 'no-referrer');

    const checkboxes = screen.getAllByRole('checkbox');
    expect(checkboxes).toHaveLength(2);
    expect(checkboxes[0]).toBeChecked();
    expect(checkboxes[1]).not.toBeChecked();

    fireEvent.click(checkboxes[1]);
    expect(onToggleCandidate).toHaveBeenCalledWith(folderCandidates[1], true);

    expect(screen.getByText('Осталось: 19 из 20')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Готово (выбрано 1)' }),
    ).toBeInTheDocument();
  });

  it('hides YouTube OAuth card for guests when capability is disabled', () => {
    render(
      <PlatformSourcePicker
        open
        platform="youtube"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={[]}
        selectedIds={[]}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={0}
        maxActive={20}
        isGuest
        onRequestAuth={vi.fn()}
        capabilities={{
          youtube_oauth: false,
          reddit_oauth: false,
          telegram_mtproto: false,
        }}
      />,
    );

    expect(
      screen.queryByRole('button', {
        name: /Загрузить мои подписки YouTube/i,
      }),
    ).not.toBeInTheDocument();
  });

  it('shows YouTube OAuth card for guests when capability is enabled and triggers auth', () => {
    const onRequestAuth = vi.fn();

    render(
      <PlatformSourcePicker
        open
        platform="youtube"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={[]}
        selectedIds={[]}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={0}
        maxActive={20}
        isGuest
        onRequestAuth={onRequestAuth}
        capabilities={{
          youtube_oauth: true,
          reddit_oauth: false,
          telegram_mtproto: false,
        }}
      />,
    );

    const oauthButton = screen.getByRole('button', {
      name: /Загрузить мои подписки YouTube/i,
    });
    fireEvent.click(oauthButton);
    expect(onRequestAuth).toHaveBeenCalledTimes(1);
  });

  it('hides Telegram account auth prompt for guests when telegram_mtproto is disabled', () => {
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
        onRequestAuth={vi.fn()}
        capabilities={{
          youtube_oauth: false,
          reddit_oauth: false,
          telegram_mtproto: false,
        }}
      />,
    );

    fireEvent.click(screen.getByRole('tab', { name: 'Из моих подписок' }));
    expect(
      screen.getByText('Импорт через аккаунт недоступен'),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Создать аккаунт' }),
    ).not.toBeInTheDocument();
  });

  it('reopens Telegram picker directly on imported channels list when importSession exists, and returns to catalog tab on "К поиску"', () => {
    const onClearImportSession = vi.fn();
    const importSession = {
      platform: 'telegram' as const,
      candidates: CANDIDATES,
      skipped_count: 1,
      expires_in_seconds: 900,
      truncated: false,
    };

    const { rerender } = render(
      <PlatformSourcePicker
        open={false}
        platform="telegram"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={CANDIDATES}
        selectedIds={[]}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={0}
        maxActive={20}
        importSession={importSession}
        onClearImportSession={onClearImportSession}
      />,
    );

    rerender(
      <PlatformSourcePicker
        open
        platform="telegram"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={CANDIDATES}
        selectedIds={[]}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={0}
        maxActive={20}
        importSession={importSession}
        onClearImportSession={onClearImportSession}
      />,
    );

    expect(screen.getByText('Мои подписки (2)')).toBeInTheDocument();
    expect(screen.getByText('Pavel Durov')).toBeInTheDocument();
    expect(screen.getByText('AI News Daily')).toBeInTheDocument();
    expect(screen.queryByLabelText('Номер телефона')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'К поиску' }));
    expect(onClearImportSession).toHaveBeenCalledTimes(1);

    rerender(
      <PlatformSourcePicker
        open
        platform="telegram"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        onSearchQueryChange={vi.fn()}
        candidates={CANDIDATES}
        selectedIds={[]}
        onToggleCandidate={vi.fn()}
        totalSelectedCount={0}
        maxActive={20}
        importSession={null}
        onClearImportSession={onClearImportSession}
      />,
    );

    expect(
      screen.getByRole('tab', { name: 'Поиск и подборки' }),
    ).toHaveAttribute('aria-selected', 'true');
    expect(screen.queryByLabelText('Номер телефона')).not.toBeInTheDocument();
  });
});
