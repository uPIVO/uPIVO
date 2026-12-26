import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { Provider } from 'react-redux';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { httpClient } from '@/api/client';
import {
  usePlatformDiscovery,
  type ActiveSourceRef,
} from '@/hooks/usePlatformDiscovery';
import { createAppStore } from '@/store';
import { axiosResponse } from '@/test/httpMock';
import type { ImportCandidate } from '@/types/api';

const YT_CANDIDATE_EXISTING: ImportCandidate = {
  platform: 'youtube',
  external_id: 'UC_EXISTING',
  canonical_url: 'https://www.youtube.com/channel/UC_EXISTING',
  title: 'Already Added Channel',
  subtitle: '@existing',
  avatar_url: null,
  subscribers_count: 50_000,
  category: null,
  already_added: true,
  existing_source_id: 10,
  candidate_token: 'tok-existing',
};

const YT_CANDIDATE_NEW: ImportCandidate = {
  platform: 'youtube',
  external_id: 'UC_NEW',
  canonical_url: 'https://www.youtube.com/channel/UC_NEW',
  title: 'Brand New Channel',
  subtitle: '@brandnew',
  avatar_url: null,
  subscribers_count: 12_000,
  category: null,
  already_added: false,
  existing_source_id: null,
  candidate_token: 'tok-new',
};

describe('usePlatformDiscovery', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('re-syncs initialActiveKeys and draftMap when activeSources load after hydrateImportSession, preserving user clicks', async () => {
    const store = createAppStore();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <Provider store={store}>{children}</Provider>
    );

    vi.spyOn(httpClient, 'request').mockImplementation((config) => {
      if (config.url === '/api/source-import/capabilities') {
        return Promise.resolve(
          axiosResponse({
            youtube_oauth: true,
            reddit_oauth: true,
            telegram_mtproto: true,
          }),
        );
      }
      if (config.url === '/api/source-import/sessions/sess-1') {
        return Promise.resolve(
          axiosResponse({
            platform: 'youtube',
            candidates: [YT_CANDIDATE_EXISTING, YT_CANDIDATE_NEW],
            skipped_count: 0,
            expires_in_seconds: 900,
            truncated: false,
          }),
        );
      }
      return Promise.resolve(axiosResponse({}));
    });

    const { result, rerender } = renderHook(
      ({ activeSources }: { activeSources: ActiveSourceRef[] }) =>
        usePlatformDiscovery({
          isGuest: false,
          isUnregisteredGuest: false,
          userId: 3,
          activeSources,
          maxActive: 20,
        }),
      {
        initialProps: { activeSources: [] as ActiveSourceRef[] },
        wrapper,
      },
    );

    // Simulate OAuth redirect: hydrateImportSession starts while activeSources is still empty
    await act(async () => {
      await result.current.hydrateImportSession('sess-1', 'youtube');
    });

    expect(result.current.importSession?.importSessionId).toBe('sess-1');
    expect(result.current.totalSelectedCount).toBe(0);
    expect(result.current.selectedIds).toEqual([]);

    // User clicks a brand new candidate before loadSourcesThunk finishes
    act(() => {
      result.current.handleToggleCandidate(YT_CANDIDATE_NEW, true);
    });
    expect(result.current.selectedIds).toEqual(['UC_NEW']);
    expect(result.current.totalSelectedCount).toBe(1);

    // Now loadSourcesThunk resolves with 2 existing active sources (one YouTube + one Telegram)
    const loadedSources: ActiveSourceRef[] = [
      {
        sourceId: 10,
        platform: 'youtube',
        canonicalUrl: 'https://www.youtube.com/channel/UC_EXISTING',
        externalId: 'UC_EXISTING',
        title: 'Already Added Channel',
      },
      {
        sourceId: 11,
        platform: 'telegram',
        canonicalUrl: 'https://t.me/some_channel',
        externalId: 'some_channel',
        title: 'Some TG Channel',
      },
    ];

    rerender({ activeSources: loadedSources });

    await waitFor(() => {
      // 2 server-active sources + 1 newly clicked candidate = 3 total selected
      expect(result.current.totalSelectedCount).toBe(3);
    });
    // Both the already-added YouTube channel and the user's clicked channel are checked
    expect(result.current.selectedIds).toEqual(
      expect.arrayContaining(['UC_EXISTING', 'UC_NEW']),
    );
    expect(result.current.selectedIds).toHaveLength(2);
  });

  it('fetches /api/source-import/capabilities for live guests (isUnregisteredGuest=true)', async () => {
    const store = createAppStore();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <Provider store={store}>{children}</Provider>
    );

    const requestSpy = vi
      .spyOn(httpClient, 'request')
      .mockImplementation((config) => {
        if (config.url === '/api/source-import/capabilities') {
          return Promise.resolve(
            axiosResponse({
              youtube_oauth: true,
              reddit_oauth: false,
              telegram_mtproto: true,
            }),
          );
        }
        return Promise.resolve(axiosResponse({}));
      });

    const { result } = renderHook(
      () =>
        usePlatformDiscovery({
          isGuest: false,
          isUnregisteredGuest: true,
          userId: 77,
          activeSources: [],
          maxActive: 20,
        }),
      { wrapper },
    );

    await waitFor(() => {
      expect(result.current.capabilities).toEqual({
        youtube_oauth: true,
        reddit_oauth: false,
        telegram_mtproto: true,
      });
    });

    const capabilitiesCalls = requestSpy.mock.calls.filter(
      ([cfg]) => cfg.url === '/api/source-import/capabilities',
    );
    expect(capabilitiesCalls).toHaveLength(1);
  });
});
