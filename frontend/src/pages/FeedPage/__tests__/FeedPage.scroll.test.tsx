import { render } from '@testing-library/react';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DEMO_FEED_DETAILS, DEMO_FEED_ITEMS } from '@/guest/demoData';
import { createAppStore } from '@/store';
import { enterDemoMode } from '@/store/authSlice';
import { hydrateGuestFeed, setScrollY } from '@/store/feedSlice';
import { FeedPage } from '../FeedPage';

describe('FeedPage instant scroll restoration (US6)', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('restores saved scrollY synchronously with behavior: "instant" and resets scrollY to 0', () => {
    const scrollToSpy = vi
      .spyOn(window, 'scrollTo')
      .mockImplementation(() => {});

    const store = createAppStore();
    store.dispatch(enterDemoMode());
    store.dispatch(
      hydrateGuestFeed({
        items: DEMO_FEED_ITEMS,
        detailsById: DEMO_FEED_DETAILS,
        bookmarkedKeys: {},
        reactionsByKey: {},
        hiddenIds: {},
      }),
    );
    store.dispatch(setScrollY(640));

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(scrollToSpy).toHaveBeenCalledTimes(1);
    expect(scrollToSpy).toHaveBeenCalledWith({
      top: 640,
      left: 0,
      behavior: 'instant',
    });
    expect(store.getState().feed.scrollY).toBe(0);
  });

  it('does not call window.scrollTo when saved scrollY is 0', () => {
    const scrollToSpy = vi
      .spyOn(window, 'scrollTo')
      .mockImplementation(() => {});

    const store = createAppStore();
    store.dispatch(enterDemoMode());
    store.dispatch(
      hydrateGuestFeed({
        items: DEMO_FEED_ITEMS,
        detailsById: DEMO_FEED_DETAILS,
        bookmarkedKeys: {},
        reactionsByKey: {},
        hiddenIds: {},
      }),
    );

    render(
      <Provider store={store}>
        <MemoryRouter initialEntries={['/feed']}>
          <FeedPage />
        </MemoryRouter>
      </Provider>,
    );

    expect(scrollToSpy).not.toHaveBeenCalled();
  });
});
